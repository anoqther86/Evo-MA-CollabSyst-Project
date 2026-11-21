"""Resume an interrupted audit without trusting a stored draft as an approval."""
import json
from pathlib import Path

import pytest

from evo_ma.agents.researcher import ResearcherAgentV4, audit_retry, v4
from evo_ma.agents.researcher.proposal_audit import ProposalAuditUnavailable
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, Message, TaskInput
from evo_ma.providers import MockModelClient


STEP = (Path(__file__).resolve().parents[3] /
        "docs/reports/course_final_hkgai/final/prompt-only/researcher/step-01")


def record(name):
    return json.loads((STEP / name).read_bytes())


@pytest.fixture
def interrupted(monkeypatch):
    packet = record("public/input.json")
    task = TaskInput.model_validate(packet["task"])
    context = AgentContext.model_validate(packet["context"])
    role = ResearcherAgentV4(source_mode="local_only", proposal_audit=True,
                             temporal_policy=TemporalPolicy(packet["as_of"]))
    def timeout(*args, **kwargs):
        raise ProposalAuditUnavailable("TIMEOUT", can_retry_draft=True)
    author = MockModelClient([record("call-01-result.json")["content"]])
    with monkeypatch.context() as patch:
        patch.setattr(v4, "audit_proposal", timeout)
        failed = role.step(task, context, AgentServices(model=author, tool_catalog=["files.write"]))
    assert failed.kind == "fail" and failed.payload.recoverable
    assert audit_retry.STATE_KEY in failed.resume_state and "proposal_audit" not in failed.resume_state
    context.resume_state = failed.resume_state
    context.remaining_budget.steps_remaining -= 1
    return role, task, context


def test_fresh_critic_on_identical_draft_returns_same_bytes(interrupted):
    role, task, context = interrupted
    critic = MockModelClient([record("call-02-result.json")["content"]])
    events = []
    reply = role.step(task, context, AgentServices(model=critic, tool_catalog=["files.write"],
                      log=lambda name, data: events.append(name)))
    assert reply.kind == "tool" and reply.payload.tool_name == "files.write"
    assert reply.payload.arguments["content"] == record("final.json")["reply"]["payload"]["arguments"]["content"]
    assert critic.calls == 1 and "researcher_audit_resumed" in events and "researcher_model_call" not in events
    assert reply.resume_state["proposal_audit"]["verdict"] == "pass"
    assert audit_retry.STATE_KEY not in reply.resume_state


@pytest.mark.parametrize("change", ["human", "scope", "tamper"])
def test_invalidated_draft_returns_to_author(interrupted, change):
    role, task, context = interrupted
    if change == "human":
        context.messages.append(Message(message_id="amended", sender="human", scope_id=task.scope_id,
                                       content="The pickup site has changed. Ask for the new desk."))
    elif change == "scope":
        task = task.model_copy(update={"scope_id": "other-scope"})
    else:
        context.resume_state[audit_retry.STATE_KEY]["candidate"]["arguments"]["path"] = "other.md"
    model = MockModelClient([{"kind": "fail", "payload": {"error_code": "NOT_FOUND",
                            "message": "New input required.", "recoverable": True}}])
    events = []
    role.step(task, context, AgentServices(model=model, tool_catalog=["files.write"],
              log=lambda name, data: events.append(name)))
    assert "researcher_audit_resumed" not in events and "researcher_model_call" in events


def test_second_interruption_has_no_automatic_retry_ticket(interrupted, monkeypatch):
    role, task, context = interrupted
    def timeout(*args, **kwargs):
        raise ProposalAuditUnavailable("TIMEOUT", can_retry_draft=True)
    monkeypatch.setattr(v4, "audit_proposal", timeout)
    model = MockModelClient([])
    reply = role.step(task, context, AgentServices(model=model, tool_catalog=["files.write"]))
    assert model.calls == 0 and reply.kind == "fail" and audit_retry.STATE_KEY not in reply.resume_state
