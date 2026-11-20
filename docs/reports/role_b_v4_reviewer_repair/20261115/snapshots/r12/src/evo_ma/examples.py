"""Small trusted integration examples, not B/C's production role modules."""

from evo_ma.contracts import AgentContext, AgentReply, AgentServices, TaskInput, validate_reply


class ModelReplyExample:
    """Demonstrate how a role uses the injected model and public reply contract.

    The CLI supplies a MockModelClient via the case's ``model_responses``. This
    example does not create a provider client, execute tools, or contact APIs.
    """

    def step(self, task: TaskInput, context: AgentContext, services: AgentServices) -> AgentReply:
        if context.phase == "offer":
            return AgentReply(task_id=task.task_id, kind="accept", payload={"reason": "development example"})
        response = services.model.generate_json(
            messages=[{"role": "user", "content": task.goal}],
            schema=AgentReply.model_json_schema(),
            budget=context.remaining_budget,
        )
        if not response.ok:
            return AgentReply(task_id=task.task_id, kind="fail", payload={
                "error_code": response.error.code,
                "message": response.error.message,
                "recoverable": response.error.recoverable,
            })
        raw = dict(response.content)
        raw.setdefault("schema_version", "1")
        raw.setdefault("task_id", task.task_id)
        return validate_reply(raw, task, context)
