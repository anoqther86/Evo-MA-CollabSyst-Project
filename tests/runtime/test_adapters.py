"""Behavioral checks for identity, recovery, safe doubles and the worker boundary."""

from __future__ import annotations

import subprocess
import sys
import time

import pytest

from evo_ma.agents.base import ScriptedAgent
from evo_ma.contracts import (
    AgentContext,
    AgentReply,
    AgentServices,
    ArtifactRef,
    BoundToolRequest,
    Budget,
    ExperienceProposal,
    MemoryEntry,
    Message,
    RoleExecutionRequest,
    RoleExecutionResult,
    TaskInput,
)
from evo_ma.providers import MockModelClient, UnconfiguredModelClient
from evo_ma.runtime.fakes import (
    FakeArtifactStore,
    FakeBoundMemoryStore,
    FakeSandboxBackend,
    FakeToolGateway,
    InMemoryStateStore,
)
from evo_ma.runtime.registry import AgentRegistry, default_registry


def task(role="coder", task_id="task-one"):
    return TaskInput(
        schema_version="1", run_id="run-one", task_id=task_id,
        parent_task_id=None, assigned_agent=role, scope_id="private-coder",
        task_kind="work", goal="Inspect the mock protocol.", inputs=[], acceptance=["Return structured output."],
    )


def context(phase="work", resume_state=None):
    return AgentContext(
        phase=phase, messages=[], observations=[], memories=[], resume_state=resume_state or {},
        remaining_budget=Budget(steps_remaining=10, remaining_seconds=60),
    )


def submission(summary="mock"):
    return {"kind": "submit", "payload": {
        "result_type": "code", "summary": summary, "artifact_refs": [], "evidence_event_ids": [],
    }}


def request(tool="mock.echo", request_id="req-one", arguments=None):
    return BoundToolRequest(
        request_id=request_id, run_id="run-one", task_id="task-one", caller="coder",
        scope_id="private-coder", tool_name=tool, arguments=arguments or {},
    )


def test_mock_model_has_bounded_explicit_outputs(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("Mock model attempted network access.")
    monkeypatch.setattr("socket.create_connection", no_network)
    client = MockModelClient([{"answer": "first"}, {"answer": "second"}])
    budget = Budget(steps_remaining=2, remaining_seconds=5)
    assert client.generate_json([], {}, budget).content == {"answer": "first"}
    assert client.generate_json([], {}, budget).content == {"answer": "second"}
    exhausted = client.generate_json([], {}, budget)
    assert not exhausted.ok and exhausted.error.code == "MODEL_ERROR"
    assert client.usage.calls == 3
    assert not client.generate_json([], {}, Budget(steps_remaining=0, remaining_seconds=5)).ok
    assert client.usage.calls == 3


def test_real_provider_placeholder_never_falls_back():
    with pytest.raises(ValueError):
        UnconfiguredModelClient("openai")
    for provider in ("deepseek", "hkgai"):
        result = UnconfiguredModelClient(provider).generate_json([], {}, Budget(steps_remaining=1, remaining_seconds=5))
        assert not result.ok and result.provider == provider and result.usage.calls == 0


def test_script_cursor_is_task_state_and_offer_does_not_consume():
    scripts = [{"kind": "tool", "payload": {"tool_name": "mock.echo", "arguments": {}}}, submission()]
    agent = ScriptedAgent("coder", scripts)
    services = AgentServices(model=MockModelClient())
    assert agent.step(task(), context("offer"), services).kind == "accept"
    first = agent.step(task(), context(), services)
    resumed = ScriptedAgent("coder", scripts).step(task(), context(resume_state=first.resume_state), services)
    assert resumed.kind == "submit"
    assert resumed.resume_state["_cursor"] == 2
    assert agent.step(task(task_id="different-task"), context(), services).kind == "tool"
    assert agent.step(task(), context(resume_state=resumed.resume_state), services).kind == "fail"
    with pytest.raises(ValueError):
        agent.step(task("researcher"), context(), services)


def test_four_role_registry_can_replace_one_implementation():
    registry = default_registry()
    assert registry.roles() == ("coordinator", "researcher", "coder", "reviewer")
    assert len({id(registry.resolve(role)) for role in registry.roles()}) == 4
    replacement = ScriptedAgent("coder", [submission("replacement")])
    with pytest.raises(ValueError):
        registry.register("coder", replacement)
    registry.register("coder", replacement, replace=True)
    assert registry.resolve("coder") is replacement


def test_reinvitation_can_resume_after_decline_without_consuming_work():
    offers = [{"kind": "decline", "payload": {"reason": "Need a narrower task."}}, {"kind": "accept", "payload": {}}]
    services = AgentServices(model=MockModelClient())
    first = ScriptedAgent("coder", [submission()], offer_reply=offers).step(task(), context("offer"), services)
    assert first.kind == "decline" and first.resume_state["_offer_cursor"] == 1
    fresh = ScriptedAgent("coder", [submission()], offer_reply=offers)
    accepted = fresh.step(task(), context("offer", first.resume_state), services)
    assert accepted.kind == "accept" and accepted.task_id == first.task_id
    assert fresh.step(task(), context(resume_state=accepted.resume_state), services).kind == "submit"
    registry = default_registry({"coder": {"replies": [submission()], "offer_reply": offers}})
    assert registry.resolve("coder").step(task(), context("offer"), services).kind == "decline"


def test_fake_tool_receipts_are_bound_and_code_is_never_executed(tmp_path):
    gateway = FakeToolGateway()
    first = gateway.execute(request(arguments={"value": 1}))
    second = gateway.execute(request(arguments={"value": 1}))
    assert first == second and len(gateway.calls) == 1
    changed = gateway.execute(request(arguments={"value": 2}))
    assert not changed.ok and changed.error.code == "VERSION_CONFLICT"
    sentinel = tmp_path / "must-not-exist"
    denied = gateway.execute(request("code.run", "req-code", {"code": f"open({str(sentinel)!r}, 'w').write('bad')"}))
    assert denied.error.code == "SANDBOX_UNAVAILABLE"
    assert not sentinel.exists()
    assert gateway.execute(request("not.registered", "req-unknown")).error.code == "NOT_FOUND"


def test_role_execution_returns_model_usage_and_safe_errors():
    class ModelAgent:
        def step(self, assigned, view, services):
            result = services.model.generate_json([], {}, view.remaining_budget)
            return AgentReply.model_validate(result.content)
    registry = AgentRegistry()
    registry.register("coder", ModelAgent())
    reply = {"schema_version": "1", "task_id": "task-one", **submission(), "resume_state": {}}
    sandbox = FakeSandboxBackend(registry, lambda _: AgentServices(model=MockModelClient([reply])))
    execution = RoleExecutionRequest(execution_id="exec-one", task=task(), context=context())
    result = sandbox.run_role(execution)
    assert result.ok and result.mode == "mock" and result.usage.calls == 1
    assert result.reply.task_id == "task-one"
    sandbox.cancel("exec-one")
    assert sandbox.run_role(execution).error.code == "TIMEOUT"
    assert sandbox.run_code(request("code.run")).error.code == "SANDBOX_UNAVAILABLE"


def test_foreign_context_is_rejected_before_invoking_role():
    class Spy:
        invoked = False
        def step(self, assigned, view, services):
            self.invoked = True
            raise AssertionError("Foreign private context reached a role.")
    spy = Spy()
    registry = AgentRegistry()
    registry.register("coder", spy)
    view = context()
    view.messages = [Message(message_id="msg-private", scope_id="other-scope", sender="human", content="private marker")]
    result = FakeSandboxBackend(registry).run_role(RoleExecutionRequest(execution_id="exec-scope", task=task(), context=view))
    assert not result.ok and result.error.code == "PERMISSION_DENIED" and not spy.invoked


def test_fixed_role_step_times_out_and_next_step_still_works():
    class SlowAgent:
        def step(self, assigned, view, services):
            time.sleep(1)
            raise AssertionError("The step should have been interrupted.")
    registry = AgentRegistry()
    registry.register("coder", SlowAgent())
    view = context()
    view.remaining_budget = Budget(steps_remaining=2, remaining_seconds=0.02)
    execution = RoleExecutionRequest(execution_id="exec-slow", task=task(), context=view)
    result = FakeSandboxBackend(registry).run_role(execution)
    assert not result.ok and result.error.code == "TIMEOUT"
    next_step = FakeSandboxBackend().run_role(RoleExecutionRequest(execution_id="exec-next", task=task(), context=context()))
    assert next_step.ok


def test_memory_filters_owner_scope_and_evidence():
    def memory(owner, scope, memory_id):
        return MemoryEntry(memory_id=memory_id, owner_agent=owner, scope_id=scope,
                           trigger="boundary", lesson="test empty input", avoid="missing cases",
                           source_task_id="prior-task", evidence_event_ids=["event-one"], status="verified")
    entries = [memory("coder", "scope-a", "a"), memory("researcher", "scope-a", "b"), memory("coder", "scope-b", "c")]
    store = FakeBoundMemoryStore("coder", "scope-a", entries, evidence_event_ids=["event-one"])
    assert [entry.memory_id for entry in store.retrieve("empty")] == ["a"]
    bad = ExperienceProposal(trigger="x", lesson="y", avoid="z", evidence_event_ids=["hidden-event"])
    with pytest.raises(PermissionError):
        store.add_verified(bad)
    valid = ExperienceProposal(trigger="x", lesson="y", avoid="z", evidence_event_ids=["event-one"])
    assert store.add_verified(valid).memory_id == store.add_verified(valid).memory_id
    assert FakeBoundMemoryStore("coder", "new-scope").retrieve("anything") == []


def test_artifact_handoff_requires_grant_and_is_a_copy():
    owner = FakeArtifactStore("coder", "scope-a", {"answer.md": "version one"})
    ref = owner.export(["answer.md"])
    reviewer = owner.bound_view("reviewer")
    with pytest.raises(PermissionError):
        reviewer.materialize(ref)
    owner.grant(ref, "reviewer")
    copy = reviewer.materialize(ref)
    copy["answer.md"] = "tampered"
    owner.files["answer.md"] = "version two"
    assert reviewer.materialize(ref)["answer.md"] == "version one"
    with pytest.raises(PermissionError):
        reviewer.grant(ref, "researcher")
    with pytest.raises(ValueError):
        owner.export(["../answer.md"])
    changed = ArtifactRef(**{**ref.model_dump(), "sha256": "0" * 64})
    with pytest.raises(ValueError):
        reviewer.materialize(changed)


def test_in_memory_state_does_not_share_mutable_objects():
    state = {"tasks": ["first"]}
    store = InMemoryStateStore(state)
    state["tasks"].append("second")
    read = store.load()
    read["tasks"].append("third")
    assert store.load() == {"tasks": ["first"]}


def test_fixed_worker_roundtrip_and_invalid_request(tmp_path):
    marker = tmp_path / "workspace-imported"
    poison = f"from pathlib import Path\nPath({str(marker)!r}).write_text('unexpected import')\n"
    (tmp_path / "sitecustomize.py").write_text(poison)
    (tmp_path / "evo_ma.py").write_text(poison)
    execution = RoleExecutionRequest(execution_id="exec-one", task=task(), context=context())
    worker = subprocess.run([sys.executable, "-I", "-m", "evo_ma.role_worker"],
                            input=execution.model_dump_json(), text=True, capture_output=True, timeout=20, cwd=tmp_path)
    assert worker.returncode == 0, worker.stderr
    result = RoleExecutionResult.model_validate_json(worker.stdout)
    assert result.ok and result.mode == "mock" and result.reply.task_id == "task-one"
    assert not marker.exists()
    malformed = subprocess.run([sys.executable, "-I", "-m", "evo_ma.role_worker"],
                               input='{"execution_id":"one","execution_id":"two"}',
                               text=True, capture_output=True, timeout=20, cwd=tmp_path)
    assert malformed.returncode == 2
    assert not RoleExecutionResult.model_validate_json(malformed.stdout).ok
