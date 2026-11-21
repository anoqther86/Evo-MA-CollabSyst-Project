"""The team gateway's file and snapshot contracts for C's model-backed Coder."""

from dataclasses import replace

from evo_ma.agents.coder import CoderAgent
from evo_ma.agents.reviewer.code_review import CODE_MEDIA
from evo_ma.contracts import ToolResult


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
on those immutable versions. Fix failures, export changed files again and test the revised snapshot.
Submit executable code only with the references tested together and their successful test event.
With no verified runner, report the blocked test with kind=fail and error_code=SANDBOX_UNAVAILABLE.
Delegate missing expertise as needed. Never claim an execution, approval or publication without
an observation. Only use tools in available_tools."""

_ARGUMENTS = {
    "files.read": [{"artifact_ref": "<exact assigned reference>"}, {"path": "relative/name.json"}],
    "files.write": {"path": "relative/name.json", "content": "<complete text>",
                    "mode": "create or update", "expected_hash": "<current sha256 for update only>"},
    "files.delete": {"path": "relative/name.json", "expected_hash": "<current sha256>"},
    "artifacts.export": {"paths": ["relative/name.json"]},
    "artifacts.import": {"artifact_ref": "<exact assigned reference>"},
    "code.test": {"artifact_refs": ["<exact exported/assigned reference(s)>"], "suite": "public",
                  "timeout_s": 60},
    "code.run": {"artifact_refs": ["<exact exported/assigned reference(s)>"], "entry": "main.py",
                 "timeout_s": 60},
}


class _GatewayPrompt:
    def __init__(self, services):
        self.model = services.model
        self.tools = services.tool_catalog

    def generate_json(self, messages, schema, budget):
        projected = []
        for message in messages:
            content = message["content"]
            if message["role"] == "system":
                content = _INSTRUCTIONS
            elif message["role"] == "user" and isinstance(content, dict):
                content = {**content, "tool_argument_contracts": {
                    name: _ARGUMENTS[name] for name in self.tools if name in _ARGUMENTS
                }}
            projected.append({**message, "content": content})
        return self.model.generate_json(projected, schema, budget)


CODE_EVIDENCE_ERROR = ("Executable submissions require a cited successful code.test event on the exact "
                       "submitted code versions, with a verified runner, exit_code=0 and tests_run>0.")


class TeamCoder(CoderAgent):
    """C's fixed role selects and validates each action. FENG binds its tool protocol."""

    def step(self, task, context, services):
        reply = super().step(task, context, replace(services, model=_GatewayPrompt(services)))
        if reply.kind != "submit":
            return reply
        payload = reply.payload
        executable = [ref for ref in payload.artifact_refs if ref.media_type in CODE_MEDIA]
        if not executable and payload.result_type != "code":
            return reply
        # For code that lacks a recognized MIME type, the explicit code submission
        # still requires a test covering its submitted versions. Each receipt is
        # considered separately so tests of two incompatible snapshots cannot be combined.
        required = [ref.model_dump(mode="json") for ref in executable or payload.artifact_refs]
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
                    and required and all(ref in data["artifact_refs"] for ref in required)):
                return reply
        raise ValueError(CODE_EVIDENCE_ERROR)
