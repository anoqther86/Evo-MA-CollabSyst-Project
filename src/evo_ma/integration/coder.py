"""The team gateway's file and snapshot contracts for C's model-backed Coder."""

from dataclasses import replace

from evo_ma.agents.coder import CoderAgent
from evo_ma.agents.reviewer.code_review import CODE_MEDIA
from evo_ma.contracts import ToolResult, canonical_json
from .coordinator import _available_refs, _bind_payload


_INSTRUCTIONS = """You are the Coder. Return exactly one v1 AgentReply. Use a tool action with
payload {tool_name,arguments} for file or execution work. Read assigned inputs before relying
on their contents. File paths are relative to your own workspace. files.write creates missing
parent directories; export the individual file paths you wrote, not a directory or a glob.
For small changes to a larger assigned file, files.write can create a new workspace version from
its exact base_ref with edit={old,new}. Update an existing workspace file with mode=update, its last
expected_hash and a single literal edit. Choose a unique old fragment and export the resulting file.
For a data-only or document task, inspect the written data against the user's criteria, export
it, then submit result_type=answer with the exact exported references and actual evidence event IDs.
For executable code, export the source, dependencies and public test files first. Request code.test
on those immutable versions. The controller supplies its own public suite when configured.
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
    "files.write": {"path": "relative/name.json", "content": "<complete text>",
                    "mode": "create or update", "expected_hash": "<current sha256 for update only>"},
    "files.delete": {"path": "relative/name.json", "expected_hash": "<current sha256>"},
    "artifacts.export": {"paths": ["relative/name.json"]},
    "artifacts.import": {"artifact_ref": "<exact assigned reference>", "destination": "."},
    "code.test": {"artifact_refs": ["<exact exported/assigned reference(s)>"], "suite": "public",
                  "timeout_s": 60},
    "code.run": {"artifact_refs": ["<exact exported/assigned reference(s)>"], "entry": "main.py",
                 "timeout_s": 60},
}


class _GatewayPrompt:
    def __init__(self, services, task, context):
        self.model = services.model
        self.tools = services.tool_catalog
        self.refs = _available_refs(task, context)
        self.names = context.scenario.get("input_filenames", {})
        self.release = context.scenario.get("require_reviewed_code", False)
        self.criteria = context.scenario.get("code_acceptance", [])
        self.returned = any(row.type == "review" and row.payload.get("verdict") == "changes_requested"
                            for row in context.observations)
        self.reference_retry = None
        if context.observations:
            last = context.observations[-1]
            tool = last.payload.get("data", {}).get("tool_name")
            if (last.type == "tool" and last.status == "error" and tool in
                    {"artifacts.import", "files.read", "code.run", "code.test"}):
                self.reference_retry = {"failed_tool": tool, "request_id": last.request_id,
                    "guidance": "Inspect the tool error and your current available_refs. For an invalid reference, "
                    "choose the alias whose file and exact version match. Use files.read with artifact_ref to "
                    "inspect assigned bytes. If staging via import failed, write the verified bytes to the "
                    "requested workspace filename, then export and test that version. If a required version is "
                    "absent, report the missing prerequisite to your coordinator."}

    def generate_json(self, messages, schema, budget):
        projected = []
        for message in messages:
            content = message["content"]
            if message["role"] == "system":
                content = _INSTRUCTIONS
                if self.release:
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
                if self.reference_retry:
                    content["tool_recovery"] = self.reference_retry
            projected.append({**message, "content": content})
        result = self.model.generate_json(projected, schema, budget)
        if result.ok and isinstance(result.content.get("payload"), dict):
            raw = dict(result.content)
            raw["payload"] = _bind_payload(raw.get("kind"), raw["payload"], self.refs, {})
            return result.model_copy(update={"content": raw})
        return result


CODE_EVIDENCE_ERROR = ("Executable submissions require a cited successful code.test event on the exact "
                       "submitted code versions, with a verified runner, exit_code=0 and tests_run>0.")


class TeamCoder(CoderAgent):
    """C's fixed role selects and validates each action. FENG binds its tool protocol."""

    def step(self, task, context, services):
        reply = super().step(task, context, replace(services, model=_GatewayPrompt(services, task, context)))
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
