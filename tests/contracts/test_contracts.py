"""Public contract checks against malformed and privilege-expanding inputs."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from evo_ma.contracts import (
    AgentContext, AgentReply, ArtifactRef, BoundToolRequest, Budget, ErrorInfo,
    ExperienceProposal, HumanReply, MemoryEntry, Message, ModelResult, PreparedAction,
    RoleExecutionRequest, RoleExecutionResult, TaskInput, ToolResult,
    action_digest, schemas, validate_reply,
)


FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "contracts"
LEGAL = json.loads((FIXTURES / "actions.json").read_text(encoding="utf-8"))
ILLEGAL = json.loads((FIXTURES / "invalid_replies.json").read_text(encoding="utf-8"))


def task(role="coder", kind="work"):
    return TaskInput(run_id="run-1", task_id="task-1", assigned_agent=role,
                     scope_id="team", task_kind=kind, goal="检查接口")


def submit(result_type="code"):
    return {"task_id": "task-1", "kind": "submit", "payload": {
        "result_type": result_type, "summary": "mock result", "artifact_refs": [],
        "evidence_event_ids": [],
    }}


@pytest.mark.parametrize("case", LEGAL["cases"], ids=lambda case: case["name"])
def test_eight_action_examples_are_valid_and_round_trip(case):
    validated = validate_reply(case["reply"], TaskInput.model_validate(case["task"]),
                               AgentContext.model_validate(case["context"]))
    assert AgentReply.model_validate_json(validated.model_dump_json()) == validated
    assert validated.payload.__class__.__name__.endswith("Payload")


@pytest.mark.parametrize("case", ILLEGAL["cases"], ids=lambda case: case["name"])
def test_malformed_or_forged_actions_are_rejected(case):
    with pytest.raises(ValidationError):
        AgentReply.model_validate(case["reply"])


def test_fixtures_cover_the_entire_action_space():
    assert {case["reply"]["kind"] for case in LEGAL["cases"]} == {
        "plan", "accept", "decline", "tool", "delegate", "ask_human", "submit", "fail",
    }
    assert LEGAL["mode"] == ILLEGAL["mode"] == "mock"


def test_reply_cannot_change_the_bound_task_or_invitation_phase():
    with pytest.raises(ValueError, match="task_id"):
        validate_reply({**submit(), "task_id": "other-task"}, task(), AgentContext())
    with pytest.raises(ValueError, match="offer phase"):
        validate_reply(submit(), task(), AgentContext(phase="offer"))
    with pytest.raises(ValueError, match="offer phase"):
        validate_reply({"task_id": "task-1", "kind": "accept", "payload": {}}, task(), AgentContext())


def test_only_coordinator_can_plan_and_role_cannot_delegate_to_itself():
    with pytest.raises(ValueError, match="coordinator"):
        validate_reply({"task_id": "task-1", "kind": "plan", "payload": {
            "items": [], "updates": [], "wait_for": []}}, task(), AgentContext())
    with pytest.raises(ValueError, match="self delegation"):
        validate_reply({"task_id": "task-1", "kind": "delegate", "payload": {
            "target_agent": "coder", "goal": "不能给自己", "reason": "测试"}}, task(), AgentContext())


def test_only_reviewer_review_tasks_can_submit_a_verdict():
    reply = submit("review")
    reply["payload"].update(verdict="blocked", reviewed_artifacts=[], issues=[])
    with pytest.raises(ValueError, match="reviewer review task"):
        validate_reply(reply, task(), AgentContext())
    validate_reply(reply, task("reviewer", "review"), AgentContext())
    with pytest.raises(ValueError, match="review tasks"):
        validate_reply(submit(), task("reviewer", "review"), AgentContext())


def test_wrong_scope_message_or_memory_is_not_a_valid_context():
    private_message = Message(message_id="private-1", scope_id="private-coder",
                              sender="human", content="private marker")
    with pytest.raises(ValueError, match="different scope"):
        validate_reply(submit(), task(), AgentContext(messages=[private_message]))
    other_memory = MemoryEntry(memory_id="memory-1", owner_agent="researcher", scope_id="team",
                               trigger="测试", lesson="私有经验", source_task_id="source-1",
                               evidence_event_ids=["event-1"])
    with pytest.raises(ValueError, match="identity/scope"):
        validate_reply(submit(), task(), AgentContext(memories=[other_memory]))


def test_resume_is_bounded_by_utf8_bytes_and_must_be_finite_json():
    AgentContext(resume_state={"stage": "waiting"})
    for unsafe in ({"text": "中" * 2800}, {"not_json": object()}, {"not_finite": float("nan")}):
        with pytest.raises((ValidationError, ValueError)):
            AgentContext(resume_state=unsafe)


@pytest.mark.parametrize("kwargs", [
    {"ok": True, "error": ErrorInfo(code="TOOL_ERROR", message="failed")},
    {"ok": False},
    {"ok": "true"},
])
def test_tool_result_cannot_claim_success_while_reporting_failure(kwargs):
    with pytest.raises(ValidationError):
        ToolResult(request_id="req-1", **kwargs)


def test_failure_envelopes_need_an_error_and_success_needs_a_reply():
    error = ErrorInfo(code="MODEL_ERROR", message="provider unavailable")
    ModelResult(ok=False, error=error)
    RoleExecutionResult(execution_id="exec-1", ok=False, error=error)
    for factory, data in (
        (ModelResult, {"ok": True}),
        (ModelResult, {"ok": False, "content": {}}),
        (RoleExecutionResult, {"execution_id": "exec-1", "ok": True}),
        (RoleExecutionResult, {"execution_id": "exec-1", "ok": False}),
    ):
        with pytest.raises(ValidationError):
            factory(**data)


def test_prepared_share_hash_binds_recipient_and_exact_contents():
    action = PreparedAction(action_ref="share-1", kind="share", run_id="run-1",
                            task_id="task-1", scope_id="private-coder", recipient="researcher",
                            purpose="核实一段公开说明", details={"goal": "核实接口"},
                            message_excerpts=[Message(message_id="msg-1", scope_id="private-coder",
                                                      sender="human", content="only this excerpt")])
    assert action.action_hash == action_digest(action)
    assert PreparedAction.model_validate_json(action.model_dump_json()) == action
    changed = action.model_dump(mode="json")
    changed["recipient"] = "reviewer"
    with pytest.raises(ValidationError, match="action_hash"):
        PreparedAction.model_validate(changed)
    changed = action.model_dump(mode="json")
    changed["message_excerpts"][0]["content"] = "extra private data"
    with pytest.raises(ValidationError, match="action_hash"):
        PreparedAction.model_validate(changed)


def test_approval_cannot_be_an_unbound_yes_or_double_response():
    fields = {"reply_id": "reply-1", "run_id": "run-1", "request_id": "req-1", "scope_id": "team"}
    with pytest.raises(ValidationError, match="action_hash"):
        HumanReply(**fields, decision="approve")
    with pytest.raises(ValidationError, match="exactly one"):
        HumanReply(**fields, answer="yes", decision="deny")
    HumanReply(**fields, decision="deny")
    HumanReply(**fields, decision="approve", action_hash="a" * 64)


def test_reoffer_is_an_explicit_reference_not_a_new_role_identity():
    data = {"task_id": "task-1", "kind": "delegate", "payload": {
        "target_agent": "researcher", "goal": "调整后的子任务", "reason": "收到反提议",
        "existing_child_task_id": "child-1",
    }}
    parsed = validate_reply(data, task(), AgentContext())
    assert parsed.payload.existing_child_task_id == "child-1"
    data["payload"]["caller"] = "coordinator"
    with pytest.raises(ValidationError):
        AgentReply.model_validate(data)


def test_artifact_identity_and_request_identifiers_are_not_host_paths():
    with pytest.raises(ValidationError):
        ArtifactRef(artifact_id="/home/other/private", version=1, sha256="a" * 64, media_type="text/plain")
    with pytest.raises(ValidationError):
        ArtifactRef(artifact_id="artifact-1", version=0, sha256="not-a-hash", media_type="text/plain")
    with pytest.raises(ValidationError):
        BoundToolRequest(request_id="../outside", run_id="run-1", task_id="task-1", caller="coder",
                         scope_id="team", tool_name="files.read")


def test_experience_cannot_assign_its_own_owner_or_scope():
    proposal = {"trigger": "失败", "lesson": "检查空输入", "avoid": "", "evidence_event_ids": ["event-1"]}
    ExperienceProposal.model_validate(proposal)
    with pytest.raises(ValidationError):
        ExperienceProposal.model_validate({**proposal, "owner_agent": "researcher"})
    with pytest.raises(ValidationError):
        ExperienceProposal.model_validate({**proposal, "evidence_event_ids": []})


def test_worker_envelope_round_trip_contains_only_json_and_bound_state():
    request = RoleExecutionRequest(execution_id="exec-1", task=task(), context=AgentContext(), step_seq=2, revision=1)
    restored = RoleExecutionRequest.model_validate_json(request.model_dump_json())
    assert restored.task == task()
    assert restored.step_seq == 2
    assert restored.mode == "mock"
    with pytest.raises(ValidationError):
        RoleExecutionRequest.model_validate({**request.model_dump(mode="json"), "services": object()})


def test_schema_export_covers_worker_human_and_agent_boundaries():
    exported = schemas()
    assert {"AgentReply", "RoleExecutionRequest", "HumanReply", "PreparedAction"} <= exported.keys()
    assert exported["AgentReply"]["additionalProperties"] is False
    assert set(exported["AgentReply"]["properties"]["kind"]["enum"]) == {
        "plan", "accept", "decline", "tool", "delegate", "ask_human", "submit", "fail",
    }
    json.dumps(exported, allow_nan=False)


def test_mutated_existing_reply_is_revalidated_at_the_boundary():
    reply = AgentReply.model_validate(submit())
    forged = reply.model_copy(update={"task_id": "other-task"})
    with pytest.raises(ValueError, match="task_id"):
        validate_reply(forged, task(), AgentContext())


@pytest.mark.parametrize("value", [-1, "20", True])
def test_budget_rejects_negative_or_coerced_steps(value):
    with pytest.raises(ValidationError):
        Budget(steps_remaining=value)
