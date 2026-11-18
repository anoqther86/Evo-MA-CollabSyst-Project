"""Bounded model-backed Coder that only emits contract actions."""

from __future__ import annotations

from evo_ma.contracts import AgentContext, AgentReply, AgentServices, ErrorInfo, TaskInput, validate_reply


class CoderAgent:
    role = "coder"

    def step(self, task: TaskInput, context: AgentContext, services: AgentServices) -> AgentReply:
        if task.assigned_agent != self.role:
            raise ValueError("Coder was called for a task bound to another role.")
        if context.phase == "offer":
            return validate_reply({"task_id": task.task_id, "kind": "accept", "payload": {"reason": "Coder accepted the assigned bounded task."}, "resume_state": context.resume_state}, task, context)
        prompt = [{"role": "system", "content": "You are the Coder role. Return exactly one v1 AgentReply action. Do not execute code directly; request files, code execution, artifacts, or delegation through the action protocol."},
                  {"role": "user", "content": task.goal}]
        schema = AgentReply.model_json_schema()
        result = services.model.generate_json(prompt, schema, context.remaining_budget)
        if not result.ok or result.content is None:
            return validate_reply({"task_id": task.task_id, "kind": "fail", "payload": {"error_code": "MODEL_ERROR", "message": "Coder model request failed.", "recoverable": True}, "resume_state": context.resume_state}, task, context)
        raw = dict(result.content)
        raw.setdefault("task_id", task.task_id)
        raw.setdefault("schema_version", "1")
        raw.setdefault("resume_state", context.resume_state)
        return validate_reply(AgentReply.model_validate(raw), task, context)
