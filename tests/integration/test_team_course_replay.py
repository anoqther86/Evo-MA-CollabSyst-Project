"""Replay real teacher-model responses through the team's production Role B workers."""
import json
from pathlib import Path

import pytest

from evo_ma.contracts import AgentContext, BoundToolRequest, Observation, RoleExecutionRequest, TaskInput
from evo_ma.integration.coordinator import ModelCoordinator, ModelPersona
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.team import TeamBackend, build_team_registry
from evo_ma.providers import MockModelClient


CASE = Path(__file__).resolve().parents[2] / "docs/reports/course_final_transfer/oral-history"


@pytest.mark.parametrize("slot,stage", [("researcher", "researcher"), ("reviewer", "original-review")])
@pytest.mark.parametrize("choice", ["accept", "decline"])
def test_live_specialist_offer_is_a_bound_choice_before_work(tmp_path, slot, stage, choice):
    public = json.loads((CASE / stage / "step-01/public/input.json").read_bytes())
    task = TaskInput.model_validate(public["task"])
    if stage == "researcher":
        # A team member receives the actual assignment, without the standalone
        # evaluation harness's appended filename and implementation instructions.
        task.goal = task.goal.partition("\nWrite the research handoff")[0]
    context = AgentContext.model_validate(public["context"]).model_copy(update={"phase": "offer"})

    class OfferModel(MockModelClient):
        def generate_json(self, messages, schema, budget):
            assert schema["properties"]["kind"]["enum"] == ["accept", "decline"]
            assert messages[1]["content"]["role"] == slot
            assert "observations" not in messages[1]["content"]
            return super().generate_json(messages, schema, budget)

    registry = build_team_registry(ModelCoordinator(), ModelPersona(), source_mode="local_only")
    gateway = PhaseToolGateway(tmp_path)
    model = OfferModel([{"kind": choice, "payload": {"reason": "The assignment has been considered."}}])
    result = TeamBackend(registry, model, gateway, mode="mock").run_role(RoleExecutionRequest(
        execution_id="offer", step_seq=1, revision=0, task=task, context=context))
    assert result.ok and result.reply.kind == choice and result.reply.task_id == task.task_id
    assert model.calls == 1


@pytest.mark.parametrize("stage,expected", [
    ("researcher", "files.write"),
    ("original-review", "pass"),
    ("omission-review", "changes_requested"),
])
def test_team_local_specialists_evaluate_the_same_supplied_evidence(tmp_path, stage, expected):
    step = CASE / stage / "step-01"
    public = json.loads((step / "public/input.json").read_bytes())
    answers = [json.loads(p.read_bytes())["content"] for p in sorted(step.glob("call-*-result.json"))]
    if stage == "researcher":
        # The live course model used this spelling on a fresh task-local file.
        answers[0]["payload"]["arguments"]["mode"] = "write"
    task = TaskInput.model_validate(public["task"])
    context = AgentContext.model_validate(public["context"])
    context.scenario = {"actor_id": "assigned-class-member", "instructions": "Preserve the museum's wording.",
                        "actors": [{"slot": task.assigned_agent, "actor_id": "assigned-class-member"},
                                   {"slot": "coder", "actor_id": "foreign-class-member",
                                    "instructions": "Prepare a budget spreadsheet."}]}
    registry = build_team_registry(ModelCoordinator(), ModelPersona(), source_mode="local_only")
    prompts = []

    class Capture(MockModelClient):
        def generate_json(self, messages, schema, budget):
            prompts.append((schema["title"], json.dumps(messages)))
            return super().generate_json(messages, schema, budget)

    model = Capture(answers)
    gateway = PhaseToolGateway(tmp_path, local_policy_hash=registry.resolve("researcher").evidence_policy_hash)
    backend = TeamBackend(registry, model, gateway, mode="mock")
    result = backend.run_role(RoleExecutionRequest(execution_id="offline-replay", step_seq=1, revision=0,
                                                  task=task, context=context))
    assert result.ok and result.usage.calls == model.calls == 2, result
    for title, prompt in prompts:
        assert "foreign-class-member" not in prompt and "Operating-system code execution" not in prompt
        assert ("assigned-class-member" in prompt) == (title == "AgentReply")
    reply = result.reply
    if stage == "researcher":
        assert reply.kind == "tool" and reply.payload.tool_name == expected, reply
        assert reply.payload.arguments["mode"] == "create"
        original = (CASE / "exported/research.md").read_bytes()
        assert reply.payload.arguments["content"].encode() == original
        assert reply.resume_state["proposal_audit"]["verdict"] == "pass"
        gateway.bind_task(task, context=context.model_copy(update={"resume_state": reply.resume_state}))
        receipt = gateway.execute(BoundToolRequest(
            request_id="accepted-write", run_id=task.run_id, task_id=task.task_id,
            caller=task.assigned_agent, scope_id=task.scope_id, tool_name=reply.payload.tool_name,
            arguments=reply.payload.arguments))
        assert receipt.ok, receipt.error
        assert receipt.data["validated_proposal_audit"]["report_sha256"] == receipt.data["sha256"]
        assert receipt.data["validated_claims"]
        for index, operation in enumerate(("artifacts.export", "submit"), 2):
            context.resume_state = reply.resume_state
            context.observations.append(Observation(type="tool", status="success", request_id=receipt.request_id,
                evidence_event_ids=[f"event-{index}"], payload=receipt.model_dump(mode="json")))
            step_result = backend.run_role(RoleExecutionRequest(execution_id=f"release-{index}", step_seq=index,
                                                               revision=0, task=task, context=context))
            assert step_result.ok and step_result.usage.calls == 0, step_result
            reply = step_result.reply
            if operation == "artifacts.export":
                assert reply.kind == "tool" and reply.payload.tool_name == operation
                receipt = gateway.execute(BoundToolRequest(request_id="accepted-export", run_id=task.run_id,
                    task_id=task.task_id, caller=task.assigned_agent, scope_id=task.scope_id,
                    tool_name=operation, arguments=reply.payload.arguments))
                assert receipt.ok, receipt.error
            else:
                assert reply.kind == "submit" and reply.payload.artifact_refs == receipt.artifact_refs
    else:
        assert reply.kind == "submit" and reply.payload.verdict == expected, reply
        assert reply.payload.reviewed_artifacts == task.inputs
        assert bool(reply.payload.issues) == (expected == "changes_requested")
