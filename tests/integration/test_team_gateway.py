"""Evidence at the boundary between FENG's controller and the teammates' modules."""

import hashlib

import pytest

from evo_ma.agents.coder import CoderAgent
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.contracts import (
    AgentContext, BoundToolRequest, ExperienceProposal, Message, RoleExecutionRequest, TaskInput,
)
from evo_ma.integration.coordinator import ModelCoordinator, ModelPersona
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.team import TeamBackend, build_team_registry
from evo_ma.providers import MockModelClient


def task(role="coder", *, run="round1", scope="group:equipment", refs=()):
    return TaskInput(schema_version="1", run_id=run, task_id="task-" + role, assigned_agent=role,
                     scope_id=scope, goal="Prepare the team's equipment records.", inputs=list(refs))


def call(gateway, task_input, tool, args):
    return gateway.execute(BoundToolRequest(request_id="request", run_id=task_input.run_id,
        task_id=task_input.task_id, caller=task_input.assigned_agent, scope_id=task_input.scope_id,
        tool_name=tool, arguments=args))


def test_artifact_versions_survive_new_process_and_require_assignment(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    producer = task()
    gateway.bind_task(producer)
    name = "room/设备.txt"
    old, new = "借出\r\nreturned\n", "returned\n"
    first_write = call(gateway, producer, "files.write", {"path": name, "content": old, "mode": "create"})
    assert first_write.ok
    first = call(gateway, producer, "artifacts.export", {"paths": [name]}).artifact_refs[0]
    assert first.sha256 == hashlib.sha256(old.encode()).hexdigest()
    assert call(gateway, producer, "files.write", {"path": name, "content": new, "mode": "update",
        "expected_hash": first.sha256}).ok
    second_receipt = call(gateway, producer, "artifacts.export", {"paths": [name]})
    second = second_receipt.artifact_refs[0]
    assert second.artifact_id == first.artifact_id and second.version == first.version + 1
    assert second_receipt.data["file_sha256"][name] == second.sha256 != first.sha256

    gateway = PhaseToolGateway(tmp_path)
    consumer = task("reviewer", run="round2", refs=[first])
    gateway.bind_task(consumer)
    read = call(gateway, consumer, "files.read", {"artifact_ref": first.model_dump()})
    assert read.ok and read.data["text"] == old and read.data["sha256"] == first.sha256
    imported = call(gateway, consumer, "artifacts.import", {"ref": first.model_dump()})
    assert imported.ok and call(gateway, consumer, "files.read", {"path": imported.data["paths"][0]}).data["text"] == old
    assert call(gateway, consumer, "files.read", {"artifact_ref": second.model_dump()}).error.code == "PERMISSION_DENIED"
    assert call(gateway, consumer, "files.write", {"path": name, "content": "changed"}).error.code == "PERMISSION_DENIED"
    outsider = task("reviewer", run="round2", scope="group:newsroom", refs=[first])
    gateway.bind_task(outsider)
    assert call(gateway, outsider, "files.read", {"artifact_ref": first.model_dump()}).error.code == "PERMISSION_DENIED"
    gateway.authorize_scope(first, producer.scope_id, outsider.scope_id)
    assert call(gateway, outsider, "files.read", {"artifact_ref": first.model_dump()}).ok


def test_gateway_denies_code_and_unassigned_input_without_executing(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    t = task()
    gateway.bind_task(t)
    assert call(gateway, t, "code.test", {}).error.code == "SANDBOX_UNAVAILABLE"
    assert call(gateway, t, "files.write", {"path": ".env", "content": "data"}).ok is False
    assert call(gateway, t, "files.write", {"path": "../outside", "content": "data"}).ok is False
    assert not (tmp_path / "outside").exists()


def test_memory_retrieval_after_restart_is_bound_to_role_and_group(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    mem = gateway.memory_for("coordinator", "group:equipment", task_id="one",
                             evidence_event_ids=["event-1"], read_only=False)
    proposal = ExperienceProposal(trigger="equipment booking", lesson="Preserve cancelled rows.",
                                  evidence_event_ids=["event-1"])
    mem.add_verified(proposal)
    restarted = PhaseToolGateway(tmp_path)
    assert len(restarted.memory_for("coordinator", "group:equipment").retrieve("equipment")) == 1
    assert not restarted.memory_for("coder", "group:equipment").retrieve("equipment")
    assert not restarted.memory_for("coordinator", "group:elsewhere").retrieve("equipment")


def test_real_teammate_workers_consume_the_bound_model_in_mock_transport(tmp_path):
    registry = build_team_registry(ModelCoordinator(), ModelPersona())
    assert isinstance(registry.resolve("researcher"), ResearcherAgentV4)
    assert isinstance(registry.resolve("reviewer"), ReviewerAgentV4)
    assert isinstance(registry.resolve("coder"), CoderAgent)
    class Recorder(MockModelClient):
        def __init__(self, replies):
            super().__init__(replies)
            self.prompts = []
        def generate_json(self, messages, schema, budget):
            self.prompts.append(messages)
            return super().generate_json(messages, schema, budget)
    for slot in ("researcher", "reviewer", "coder"):
        t = task(slot)
        if slot == "reviewer":
            t.task_kind = "review"
        work = slot == "coder"
        response = ({"task_id": t.task_id, "kind": "tool", "payload":{"tool_name":"files.write", "arguments":{
            "path":"output.md","content":"a handoff","mode":"create"}}} if work else
            {"task_id": t.task_id, "kind":"accept", "payload":{}})
        model = Recorder([response])
        backend = TeamBackend(registry, model, PhaseToolGateway(tmp_path), mode="mock")
        actor_id = "member_" + slot
        ctx = AgentContext(phase="work" if work else "offer", scenario={"actor_id":actor_id,"actors":[
            {"slot":slot,"actor_id":actor_id,"instructions":"Examine the equipment evidence."}]})
        if work:
            ctx.messages = [Message(message_id="m",scope_id=t.scope_id,sender="human", content="Use HK local time.")]
        result = backend.run_role(RoleExecutionRequest(execution_id="step",step_seq=1,revision=0,task=t,context=ctx))
        assert result.ok and result.reply.kind == response["kind"], result
        assert model.calls == result.usage.calls == 1
        assert actor_id in model.prompts[0][0]["content"]
        if work:
            assert model.prompts[0][1]["content"]["group_messages"][0]["content"] == "Use HK local time."


def test_sandbox_injection_requires_verified_backend_and_exact_snapshot(tmp_path):
    from evo_ma.contracts import ToolResult
    from evo_ma.sandbox import LocalSandboxBackend

    class ReceiptFixture:
        isolation_verified = True
        verification_id = "test-snapshot-stub"
        def run_snapshot(self, request, files):
            assert dict(files) == {"sample.py": b"# fixed fixture"}
            return ToolResult(request_id=request.request_id, ok=True,
                              data={"exit_code": 0, "passed": True, "tests_run": 1})

    local = PhaseToolGateway(tmp_path, code_runner=LocalSandboxBackend(tmp_path / "local"))
    assert "code.test" not in local.catalog("coder")
    gateway = PhaseToolGateway(tmp_path, code_runner=ReceiptFixture())
    writer = task()
    gateway.bind_task(writer)
    assert call(gateway, writer, "files.write", {"path": "sample.py", "content": "# fixed fixture"}).ok
    ref = call(gateway, writer,"artifacts.export",{"paths":["sample.py"]}).artifact_refs[0]
    qa = task("reviewer", refs=[ref]); gateway.bind_task(qa)
    observed = call(gateway, qa, "code.test", {"artifact_ref": ref.model_dump(), "suite":"public"})
    assert observed.ok and observed.data["source_sha256"] == ref.sha256
    assert observed.data["sandbox_verification_id"] == "test-snapshot-stub"
    rejected = call(gateway, qa, "code.test", {"artifact_ref":ref.model_copy(update={"sha256":"0"*64}).model_dump()})
    assert rejected.error.code == "PERMISSION_DENIED"
    assert call(gateway, qa, "code.run", {"entry":"sample.py","artifact_ref":ref.model_dump()}).error.code == "PERMISSION_DENIED"
