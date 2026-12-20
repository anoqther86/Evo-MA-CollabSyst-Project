"""One short decision on the already-budgeted retry of a truncated Coordinator turn."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from evo_ma.contracts import canonical_json, validate_reply


class ShortDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["delegate", "ask", "deliver", "stop"]
    text: str = Field(default="", max_length=500)
    target: Literal["researcher", "coder", "reviewer"] | None = None
    criterion: str = Field(default="", max_length=240)
    refs: list[str] = Field(default_factory=list, max_length=4)


def is_truncation_retry(context):
    if context.phase != "work" or not context.observations:
        return False
    last = context.observations[-1]
    return (last.type == "error" and last.status == "error" and last.payload.get("code") in {"MODEL_ERROR", "BUDGET_EXCEEDED"}
            and last.payload.get("retry_cause") == "hkgai_output_truncated"
            and last.request_id in last.evidence_event_ids)


def recover_decision(task, context, services, aliases):
    def reply(kind, payload):
        return validate_reply({"task_id":task.task_id, "kind":kind, "payload":payload,
                               "resume_state":context.resume_state}, task, context)

    aliases = dict(list(aliases.items())[-16:])
    children = [o for o in context.observations if o.type == "child"]
    delivered = {key for key, ref in aliases.items() if any(
        o.status == "success" and o.payload.get("status") == "DONE"
        and ref in o.payload.get("artifact_refs", []) for o in children)}
    visible = {"goal":task.goal[:2500], "acceptance":[s[:250] for s in task.acceptance[:5]],
               "formal_review_enabled":context.scenario.get("formal_review_enabled", False),
               "team_tool_access":context.scenario.get("team_tool_access", {}),
               "roster":{a["slot"]:{"actor":a["actor_id"], "role":a.get("name", a["slot"])}
                         for a in context.scenario.get("actors", [])},
               "previous_deliveries":[m.content[:400] for m in context.messages
                    if m.sender == "system" and m.message_id.startswith("history-outcome-")][-3:],
               "human_messages":[m.content[:500] for m in context.messages if m.sender == "human"][-2:],
               "children":[{"status":o.status, "outcome":str(o.payload.get("summary") or o.payload.get("error") or "")[:220]}
                           for o in children[-5:]],
               "available_refs":{key:ref["artifact_id"] for key, ref in aliases.items()},
               "completed_child_refs":sorted(delivered)}
    messages = [{"role":"system", "content":
        "Your previous response reached the output limit. Return one short JSON decision. "
        "Delegate one concrete subgoal using target, text, criterion and optional ref aliases. "
        "For formal QA, delegate the tested candidate submission to its author, which initiates "
        "the independent review and any return to the author. Use the team's actual tool access. "
        "Preserve the requester's participants and shared workflow. Check independent participants "
        "when the task requires shared state. Ask before narrowing it for deployment reasons. "
        "Ask one material question in text, deliver only completed_child_refs fulfilling the goal, "
        "or stop with the unmet condition in text. Never claim missing work or authorization. "
        "Omit unused fields and explanations."},
        {"role":"user","content":canonical_json(visible)}]
    result = services.model.generate_json(messages, ShortDecision.model_json_schema(), context.remaining_budget)
    if not result.ok:
        return reply("fail", {"error_code":result.error.code, "message":result.error.message, "recoverable":False})
    try:
        choice = ShortDecision.model_validate(result.content)
        if not set(choice.refs) <= aliases.keys() or len(set(choice.refs)) != len(choice.refs):
            raise ValueError("Unknown or repeated reference")
        refs = [aliases[key] for key in choice.refs]
        text = choice.text.strip()
        if choice.action == "delegate" and text and choice.target and choice.criterion.strip():
            return reply("delegate", {"target_agent":choice.target, "goal":text, "input_refs":refs,
                         "acceptance":[choice.criterion.strip()], "reason":"Assigned on coordinator retry."})
        if choice.action == "ask" and text:
            return reply("ask_human", {"question_type":"clarification", "question":text, "options":[]})
        if choice.action == "deliver" and refs and set(choice.refs) <= delivered:
            return reply("submit", {"result_type":"answer", "summary":"Attached the selected completed child deliveries.",
                         "artifact_refs":refs, "evidence_event_ids":[]})
        if choice.action == "stop" and text:
            return reply("fail", {"error_code":"DEPENDENCY_FAILED", "message":text, "recoverable":False})
    except (ValidationError, ValueError):
        pass
    return reply("fail", {"error_code":"INVALID_REPLY",
                          "message":"Invalid short decision after provider truncation.", "recoverable":False})
