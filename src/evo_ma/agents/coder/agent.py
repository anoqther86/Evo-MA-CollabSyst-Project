"""Bounded model-backed Coder that only emits contract actions."""

from __future__ import annotations

from evo_ma.contracts import AgentContext, AgentReply, AgentServices, TaskInput, validate_reply


class CoderAgent:
    role = "coder"

    def step(self, task: TaskInput, context: AgentContext, services: AgentServices) -> AgentReply:
        if task.assigned_agent != self.role:
            raise ValueError("Coder was called for a task bound to another role.")
        if context.phase == "offer":
            return validate_reply({"task_id": task.task_id, "kind": "accept", "payload": {"reason": "Coder accepted the assigned bounded task."}, "resume_state": context.resume_state}, task, context)
        visible = {
            "task": task.model_dump(mode="json"),
            "observations": [item.model_dump(mode="json") for item in context.observations],
            "memories": [item.model_dump(mode="json") for item in context.memories],
            "resume_state": context.resume_state,
            "available_tools": list(services.tool_catalog),
            "tool_argument_contracts": {
                "files.read": {"path": "workspace/relative.txt", "limit": 65536},
                "files.write": {"path": "workspace/relative.txt", "content": "complete text", "mode": "create|update", "expected_hash": "required for update"},
                "files.delete": {"path": "workspace/relative.txt", "expected_hash": "required current sha256"},
                "code.run": {"entry": "workspace-relative Python file", "args": ["string"], "timeout_s": 60},
                "code.test": {"args": ["-q"], "timeout_s": 120},
                "artifacts.export": {"paths": ["every code/test file to freeze"]},
            },
        }
        prompt = [{
            "role": "system",
            "content": (
                "You are the Coder role. Return exactly one v1 AgentReply action. "
                "Use tool actions for file or code operations. Delegate to researcher when required "
                "information is missing. After real tests pass, export immutable artifacts and submit "
                "their exact references. Never claim a command, test, or publication ran without an observation."
            ),
        }, {"role": "user", "content": visible}]
        schema = AgentReply.model_json_schema()
        result = services.model.generate_json(prompt, schema, context.remaining_budget)
        if not result.ok or result.content is None:
            return validate_reply({"task_id": task.task_id, "kind": "fail", "payload": {"error_code": "MODEL_ERROR", "message": "Coder model request failed.", "recoverable": True}, "resume_state": context.resume_state}, task, context)
        raw = dict(result.content)
        raw.setdefault("task_id", task.task_id)
        raw.setdefault("schema_version", "1")
        raw.setdefault("resume_state", context.resume_state)
        return validate_reply(AgentReply.model_validate(raw), task, context)
