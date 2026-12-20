"""The team gateway's file and snapshot contracts for C's model-backed Coder."""

from dataclasses import replace

from evo_ma.agents.coder import CoderAgent
from evo_ma.agents.coder.agent import artifact_work_step
from evo_ma.agents.reviewer.code_review import CODE_MEDIA
from evo_ma.contracts import ToolResult, canonical_json
from .coordinator import _available_refs, _bind_payload
from .delivery_check import check_delivery, pending_check
from .shared_acceptance import confirmed_failure
from .shared_retest import retest_written_revision
from .work_orders import is_author


_INSTRUCTIONS = """You are the Coder. Return exactly one v1 AgentReply. Optional resume_state
belongs at the top level alongside kind and payload. Omit it when your state is unchanged. Use a tool action with
payload {tool_name,arguments} for file or execution work. Read assigned inputs before relying
on their contents. File paths are relative to your own workspace. files.write creates missing
parent directories; export the individual file paths you wrote, not a directory or a glob.
When applying a specific correction to an assigned file, use files.write with its exact base_ref
and edit={old,new}. Keep the source filename unless the assignment selects a different output name.
The immutable input and your editable workspace path are separate. After the first successful write,
read by path, omit base_ref and use mode=update with the current workspace sha256 for each further
literal edit. An already_applied receipt confirms the edit. Continue with the remaining requested
changes and export the actual staged filenames together. Keep every untouched commissioned product.
For a data-only or document task, follow the teacher's assigned role. Write the complete requested
reader-facing content for every commissioned product, using separate files for distinct outputs unless the
assignment specifies a combined format. Choose meaningful filenames when absent. Preserve source
limitations and distinguish publication dates from event dates. Use an immutable source brief as
evidence. In publication-ready copy, include a link only when its destination is available to the
intended reader. If the publication URL has not been supplied, make the text stand on its own or cite
a verified public source. Leave placeholders only when the user asks for a template.
Return the actual authored outputs, their exported refs and evidence IDs as result_type=answer.
When a reviewer requests edits, read the exact rejected draft and its source. Preserve unaffected text,
change only the requested content and hand off the corrected export for a fresh review.
For private questions that ask for an explanation, reply directly.
For executable code, export the source, dependencies and public test files first. Request code.test
on those immutable versions. The controller supplies its own public suite when configured.
For shared mutable records, enforce invariants across clients at the shared write boundary.
An atomic file replacement alone does not serialize a read-check-write operation. When clients
can contend, use a transaction or equivalent locking and exercise overlapping operations from
separate clients. For an extension, inspect the actual previous version and its stored records;
do not silently substitute a different schema or example data for the original data source.
If the configured suite only checks the package, use code.run on a small executable check of
the core behavior when feasible. Distinguish your own checks from the operator's tests.
When the assignment calls for an unchanged baseline candidate, read and test the supplied
version and submit its exact ref, or stage byte-identical content at the requested filename.
To stage a supplied file byte-for-byte, use artifacts.import with destination "." before exporting its original filename.
Keep the baseline and any later revision distinct. Use tool outputs and review issues to decide
what to fix. On a returned version, read the precise discrepancy, create the revised file if the
old version was a read-only input or update your existing working file with its hash, export
the changed paths and rerun the checks against the new refs. A patch must change the affected bytes.
Submit executable code only with the references tested together and their successful test event.
Use ref1, ref2, etc. from available_refs in tool or submission reference fields. These aliases
represent immutable versions. A unique visible artifact_id or an exact artifact_id@vN also works.
When several versions share an ID, choose the matching current alias or the full versioned ref.
Read an assigned file using files.read with artifact_ref. A filename alone reads your own
workspace after staging. Keep all string paths and event IDs exactly as observed.
With no verified runner, report the blocked test with kind=fail and error_code=SANDBOX_UNAVAILABLE.
Delegate missing expertise as needed. Never claim an execution, approval or publication without
an observation. Only use tools in available_tools."""

_ARGUMENTS = {
    "files.read": [{"artifact_ref": "<exact assigned reference>"}, {"path": "relative/name.json"}],
    "files.write": [
        {"path": "relative/name.json", "content": "<complete text>",
         "mode": "create or update", "expected_hash": "<current sha256 for update only>"},
        {"path": "<new output path>", "mode": "create", "base_ref": "<assigned source reference>",
         "edit": {"old": "<unique literal from the source>", "new": "<corrected text>"}},
    ],
    "files.delete": {"path": "relative/name.json", "expected_hash": "<current sha256>"},
    "artifacts.export": {"paths": ["relative/name.json"]},
    "artifacts.import": {"artifact_ref": "<exact assigned reference>", "destination": "."},
    "code.test": {"artifact_refs": ["<exact exported/assigned reference(s)>"], "suite": "public",
                  "timeout_s": 60},
    "code.run": {"artifact_refs": ["<exact exported/assigned reference(s)>"], "entry": "main.py",
                 "args": ["<one argument per element, as required by the program>"],
                 "timeout_s": 60},
}


class _GatewayPrompt:
    def __init__(self, services, task, context):
        self.model = services.model
        self.tools = services.tool_catalog
        self.delegated_author = is_author(context.scenario.get("work_order"))
        self.refs = _available_refs(task, context)
        self.names = context.scenario.get("input_filenames", {})
        self.revision_files = {alias:row["path"] for row in context.scenario.get("revision_working_files",[])
                               for alias,ref in self.refs.items() if ref==row["ref"]}
        self.release = context.scenario.get("require_reviewed_code", False)
        self.criteria = context.scenario.get("code_acceptance", [])
        self.returned = any(row.type == "review" and row.payload.get("verdict") == "changes_requested"
                            for row in context.observations)
        self.reference_retry = None
        self.staging_progress = None
        self.workspace_edits = {}
        for obs in context.observations:
            data = obs.payload.get("data") or {}
            path = data.get("path")
            if not path or obs.type != "tool" or obs.status != "success" or not obs.payload.get("ok"):
                continue
            if data.get("tool_name") == "files.write" and data.get("edit_fingerprint"):
                self.workspace_edits[path] = data.get("sha256")
            elif data.get("tool_name") == "files.write" and path in self.workspace_edits:
                self.workspace_edits[path] = data.get("sha256")
            elif data.get("tool_name") == "files.delete":
                self.workspace_edits.pop(path, None)
        if context.observations:
            last = context.observations[-1]
            progress = last.payload.get("data", {}).get("staging_progress") or last.payload.get("staging_progress")
            if progress:
                from .input_staging import NEXT_STEP
                self.staging_progress = {"instruction": NEXT_STEP, **progress}
            tool = last.payload.get("data", {}).get("tool_name")
            if recovery := last.payload.get("data", {}).get("edit_recovery"):
                self.reference_retry = {"failed_tool": "files.write", **recovery}
            export = last.payload.get("data", {}).get("export_recovery") or last.payload.get("export_recovery")
            if export and last.status == "error" and (tool == "artifacts.export" or last.type == "error"):
                from .export_recovery import GUIDANCE
                self.reference_retry = {"failed_tool": "artifacts.export", "request_id": last.request_id,
                                        "guidance": GUIDANCE, **export}
            if (last.type == "tool" and last.status == "error" and tool in
                    {"artifacts.import", "files.read", "code.run", "code.test"}):
                self.reference_retry = {"failed_tool": tool, "request_id": last.request_id,
                    "guidance": "Inspect the tool error and your current available_refs. For an invalid reference, "
                    "choose the alias whose file and exact version match. Use files.read with artifact_ref to "
                    "inspect assigned bytes. If staging via import failed, write the verified bytes to the "
                    "requested workspace filename, then export and test that version. If a required version is "
                    "absent, report the missing prerequisite to your coordinator."}
            if repair := last.payload.get("data", {}).get("declaration_repair") or last.payload.get("repair"):
                if isinstance(repair, dict) and repair.get("manifest") == "shared-check.json":
                    self.reference_retry = {"failed_tool": "code.test", "reason":
                        last.payload.get("data", {}).get("shared_contention", {}).get("reason") or
                        last.payload.get("message"), **repair}
            data = last.payload.get("data") or {}
            if mode := context.scenario.get("requires_shared_contention"):
                hashes = {r.get("sha256") for r in data.get("artifact_refs", []) if isinstance(r, dict)}
                repair = last.payload.get("user_check_repair")
                if last.type == "tool" and last.status == "success" and last.payload.get("ok") and not last.payload.get("truncated"):
                    repair = confirmed_failure(data, hashes, mode)
                if repair:
                    self.reference_retry = {"failed_tool":"code.test", "request_id":last.request_id, **repair,
                        "next_action":"Edit the failing implementation before retesting. A retry on the same "
                                      "bytes cannot clear an observed failure on normal customer use."}

    def generate_json(self, messages, schema, budget):
        projected = []
        for message in messages:
            content = message["content"]
            if message["role"] == "system":
                content = _INSTRUCTIONS
                if self.delegated_author:
                    content = (_INSTRUCTIONS.partition("For executable code,")[0].replace(
                        "You are the Coder.", "Follow your assigned scenario identity.") +
                        " The leader commissioned you to author or package a document. Use the actual reader-facing "
                        "content, keep QA verdicts attributed to their independent author, and submit "
                        "your own versioned output as result_type=answer.")
                elif self.release:
                    content += (" This task requires a deliverable workspace export. For the initial candidate "
                                "read the received Python file, stage its bytes at the requested filename, export "
                                "and run/test that exported version. Use the current available_refs with "
                                "input_filenames and media types. An alias in another role's prose is local to "
                                "that role. Submit result_type=code with the tested export and real test event. "
                                "Formal verdicts and review fields belong to the Reviewer.")
                    if self.returned:
                        content += (" QA returned your earlier submission. Its initial inspection is complete. "
                                    "Apply the requested correction to your working copy, export a new version, "
                                    "run its demonstration and public tests, and resubmit for independent QA.")
            elif message["role"] == "user" and isinstance(content, dict):
                content = {**content, "available_refs": self.refs, "input_filenames": self.names, "tool_argument_contracts": {
                    name: _ARGUMENTS[name] for name in self.tools if name in _ARGUMENTS
                }}
                if self.criteria:
                    content["release_acceptance"] = self.criteria
                if self.revision_files:
                    content["latest_working_files"] = {"paths_by_reference":self.revision_files,"instruction":
                        "Continue from these previously submitted copies. Other assigned versions remain available "
                        "by exact reference for comparison. Export the current requested paths and obtain fresh approval."}
                if self.workspace_edits:
                    content["working_revisions"] = {"staged_paths_and_hashes": dict(list(self.workspace_edits.items())[-16:]),
                        "next_action": "Prior edits to these workspace files succeeded. Use a guarded update for any "
                        "remaining edit, or export these exact paths and the other requested files."}
                if self.reference_retry:
                    content["tool_recovery"] = self.reference_retry
                if self.staging_progress:
                    content["input_staging"] = self.staging_progress
            projected.append({**message, "content": content})
        result = self.model.generate_json(projected, schema, budget)
        if result.ok and isinstance(result.content.get("payload"), dict):
            raw = dict(result.content)
            raw["payload"] = _bind_payload(raw.get("kind"), raw["payload"], self.refs, {})
            return result.model_copy(update={"content": raw})
        return result


CODE_EVIDENCE_ERROR = ("Executable submissions require a cited successful code.test event on the exact "
                       "submitted code versions, with a verified runner, exit_code=0 and tests_run>0.")


def commissioned_author_step(task, context, services):
    check = pending_check(context)
    if context.phase == "work" and check and check["code"] == "CHECK_PROPOSED_DELIVERY":
        return check_delivery(task, context, services, check)
    if context.scenario.get("html_edit_order"):
        from .html_revision import step
        edit = step(task, context, services)
        if edit is not None:
            return edit
    reply = artifact_work_step(task, context, replace(services, model=_GatewayPrompt(services, task, context)))
    if reply.kind == "submit" and (reply.payload.result_type != "answer" or
            any(ref.media_type in CODE_MEDIA for ref in reply.payload.artifact_refs)):
        raise ValueError("Document authoring requires a document answer; commission executable delivery separately")
    return reply


from .member_dialogue import MemberDialogue


class TeamCoder(MemberDialogue, CoderAgent):
    """C's fixed role selects and validates each action. FENG binds its tool protocol."""

    def step(self, task, context, services):
        if task.assigned_agent == "coder" and task.task_kind == "work" and context.scenario.get("material_assessment"):
            from .document_review import review_documents
            return review_documents(self, task, context, services)
        if task.assigned_agent == "coder" and task.task_kind == "work" and is_author(context.scenario.get("work_order")):
            return commissioned_author_step(task, context, services)
        check = pending_check(context)
        if context.phase == "work" and check and check["code"] == "CHECK_PROPOSED_DELIVERY":
            return check_delivery(task, context, services, check)
        if retest := retest_written_revision(task,context,services):
            return retest
        reply = super().step(task, context, replace(services, model=_GatewayPrompt(services, task, context)))
        if recovery := retest_written_revision(task,context,services,reply):
            return recovery
        if reply.kind != "submit":
            return reply
        payload = reply.payload
        executable = [ref for ref in payload.artifact_refs if ref.media_type in CODE_MEDIA]
        if not executable and payload.result_type != "code":
            return reply
        # For code that lacks a recognized MIME type, the explicit code submission
        # still requires a test covering its submitted versions. Each receipt is
        # considered separately so tests of two incompatible snapshots cannot be combined.
        required = {canonical_json(ref.model_dump(mode="json")) for ref in payload.artifact_refs}
        cited = set(payload.evidence_event_ids)
        for observation in context.observations:
            if (observation.type != "tool" or observation.status not in {"ok", "success"}
                    or not cited.intersection(observation.evidence_event_ids)):
                continue
            receipt = ToolResult.model_validate(observation.payload)
            data = receipt.data
            if (receipt.request_id == observation.request_id and receipt.ok and not receipt.truncated
                    and data.get("tool_name") == "code.test" and data.get("sandbox_verification_id")
                    and data.get("passed") is True and type(data.get("exit_code")) is int
                    and data["exit_code"] == 0 and type(data.get("tests_run")) is int
                    and data["tests_run"] > 0 and isinstance(data.get("artifact_refs"), list)
                    and required and len(required) == len(payload.artifact_refs) == len(data["artifact_refs"])
                    and required == {canonical_json(ref) for ref in data["artifact_refs"]}):
                return reply
        raise ValueError(CODE_EVIDENCE_ERROR)
