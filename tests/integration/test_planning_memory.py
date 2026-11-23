"""Self-authored delivery and reflection regressions using local model responses."""
import json

import pytest

from evo_ma.config import Settings
from evo_ma.contracts import ModelResult, ModelUsage
from evo_ma.integration import engine, planning_memory
from evo_ma.integration.case_options import validate_options
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.memory import JsonlBoundMemoryStore


def _session(tmp_path, monkeypatch, *, evidence="observed"):
    calls = []

    class Model:
        def generate_json(self, messages, schema, budget):
            context = json.loads(messages[-1]["content"])
            calls.append(context)
            state = {}
            if context["task"]["run_id"] == "counts":
                state["applied_memory_id"] = context["memories"][0]["memory_id"]
                action = {"kind": "submit", "payload": {"result_type": "answer", "summary": "Count sealed crates first."}}
            elif not context["observations"]:
                action = {"kind": "ask_human", "payload": {"question_type": "clarification",
                                                           "question": "Which crates count?", "options": []}}
            else:
                cited = next(o["evidence_event_ids"][0] for o in context["observations"] if o["type"] == "human")
                state["_planning_lesson"] = {"trigger": "crate manifest", "lesson": "Ask which crates count before delegation.",
                                             "evidence_event_ids": [cited if evidence == "observed" else "evt-absent"]}
                action = {"kind": "submit", "payload": {"result_type": "answer", "summary": "Count only sealed crates."}}
            if action["kind"] == "submit":
                action["payload"].update(artifact_refs=[], evidence_event_ids=[])
            return ModelResult(ok=True, content={**action, "resume_state": state}, provider="hkgai", model="synthetic",
                               usage=ModelUsage(calls=1))

    monkeypatch.setattr(engine, "TrustedModelClient", lambda *args, **kwargs: Model())
    sessions = Sessions(tmp_path, engine.TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("packing"), "live")
    return sessions, calls


def _deliver(sessions, option):
    first = sessions.post("packing", "Plan a crate manifest.", run_id="manifest", options=option)
    req, = first["pending_requests"]
    sessions.reply("packing", req["request_id"], answer="Only sealed crates.")
    return sessions.resume("packing")


def test_planning_proposal_is_bound_to_final_delivery_retrieved_and_applied_on_different_task(tmp_path, monkeypatch):
    sessions, calls = _session(tmp_path, monkeypatch)
    result = _deliver(sessions, {"learn_memory": True})
    assert result["status"] == "DONE" and len(calls) == 2
    formed, = [e for e in result["memory_events"] if e["operation"] == "formed"]
    memory_id, = formed["memory_ids"]
    assert formed["provenance"] == "coordinator-planning"
    assert all(c["scenario"]["learn_memory"] is True for c in calls)
    sessions.review_delivery("packing", "manifest", result["delivery_review"]["delivery_id"], "approve")
    next_run = sessions.post("packing", "Create a crate count workflow.", run_id="counts", options={"learn_memory": False})
    assert next_run["status"] == "DONE" and len(calls) == 3
    state = sessions.engine.snapshot("counts")
    assert state["tasks"][state["root_task_id"]]["resume_state"]["applied_memory_id"] == memory_id
    assert any(event["operation"] == "presented_to_model" and event["memory_ids"] == [memory_id]
               for event in next_run["memory_events"])
    gateway = PhaseToolGateway(tmp_path)
    assert not gateway.memory_for("coder", "group:packing").retrieve("crate")
    assert not gateway.memory_for("coordinator", "group:other").retrieve("crate")


@pytest.mark.parametrize("option,evidence,expected", [
    ({"learn_memory": True}, "absent", []),
    ({"learn_memory": False}, "observed", []),
    ({}, "observed", ["coordinator-planning"]),
])
def test_invisible_evidence_disabled_learning_and_new_group_default(tmp_path, monkeypatch, option, evidence, expected):
    sessions, _ = _session(tmp_path, monkeypatch, evidence=evidence)
    result = _deliver(sessions, option)
    assert result["status"] == "DONE"
    assert [e["provenance"] for e in result["memory_events"] if e["operation"] == "formed"] == expected


def test_failed_memory_store_does_not_undo_delivery(tmp_path, monkeypatch):
    sessions, _ = _session(tmp_path, monkeypatch)
    def unavailable(self, proposal):
        raise OSError("Synthetic disk error")
    monkeypatch.setattr(JsonlBoundMemoryStore, "add_verified", unavailable)
    result = _deliver(sessions, {"learn_memory": True})
    assert result["status"] == "DONE"
    events = sessions.engine.snapshot("manifest")["events"]
    assert sum(e["type"] == "planning_memory_skipped" for e in events) == 1
    assert not list(tmp_path.rglob("memory.jsonl"))


def test_crash_between_memory_commit_and_audit_recovers_once_without_model_replay(tmp_path, monkeypatch):
    sessions, calls = _session(tmp_path, monkeypatch)
    original = engine.finish_lessons
    class Crash(BaseException):
        pass
    def crash_after_store(dispatcher):
        original(dispatcher)
        raise Crash
    monkeypatch.setattr(engine, "finish_lessons", crash_after_store)
    with pytest.raises(Crash):
        _deliver(sessions, {"learn_memory": True})
    snapshot = sessions.engine.snapshot("manifest")
    assert planning_memory.pending_learning(snapshot) and snapshot["status"] == "DONE"
    monkeypatch.setattr(engine, "finish_lessons", original)
    restarted = Sessions(tmp_path, engine.TeamEngine(Settings(tmp_path)))
    for _ in range(2):
        result = restarted.resume("packing")
        assert result["status"] == "DONE"
        assert len([e for e in result["memory_events"] if e["operation"] == "formed"]) == 1
    assert len(calls) == 2 and len(next(tmp_path.rglob("memory.jsonl")).read_text().splitlines()) == 1


def test_failed_review_cannot_publish_a_staged_lesson():
    state = {"team_options": {"learn_memory": True}, "tasks": {"r": {"planning_lesson_candidate": {}}}}
    for status in ("WAITING_REVIEW", "FAILED", "BLOCKED", "TIMED_OUT"):
        assert not planning_memory.pending_learning({**state, "status": status})
    with pytest.raises(ValueError, match="boolean"):
        validate_options("live", {"learn_memory": 1})
    assert planning_memory.bound_lesson({"cursor": 2, "_planning_lesson": {"unknown": True}}) == {"cursor": 2}
    too_large = {"trigger": "crates", "lesson": "x" * 9000, "evidence_event_ids": ["evt-1"]}
    assert planning_memory.bound_lesson({"_planning_lesson": too_large}) == {}


def test_all_four_roles_learn_only_from_own_observed_outcomes_and_retrieve_for_new_orders(tmp_path):
    from types import SimpleNamespace
    from evo_ma.contracts import ROLES
    scope = "group:logistics"
    state = {"status": "FAILED", "scenario": {"scope_id": scope}, "team_options": {"learn_memory": True},
             "run_id": "first", "tasks": {}, "events": [], "requests": {}, "artifacts": {}}
    for n, slot in enumerate(ROLES):
        tid, rid, eid = "order-" + slot, "req-" + slot, "evt-" + slot
        ok = n < 3
        state["tasks"][tid] = {"input": {"task_id": tid, "assigned_agent": slot, "scope_id": scope,
            "goal": "Prepare inventory instructions for " + slot}, "status": "DONE" if ok else "FAILED",
            "observations": [{"request_id": rid, "type": "tool", "payload": {}, "evidence_event_ids": [eid]}]}
        state["requests"][rid] = {"task_id": tid, "payload": {"tool_name": "files.read"}}
        state["events"].extend([{"type": "tool_receipt", "event_id": eid, "task_id": tid, "scope_id": scope,
                                 "data": {"ok": ok, "request_id": rid}},
                                {"type": "task_terminal", "event_id": "terminal-" + slot, "task_id": tid, "scope_id": scope}])
    gateway = PhaseToolGateway(tmp_path)
    events = []
    dispatcher = SimpleNamespace(state=state, tools=gateway, _event=lambda *a, **kw: events.append((a, kw)))
    assert planning_memory.pending_learning(state)
    planning_memory.finish_lessons(dispatcher)
    assert not planning_memory.pending_learning(state) and len(events) == 4
    for role in ROLES:
        memory, = gateway.memory_for(role, scope).retrieve("new inventory workflow")
        assert memory.owner_agent == role and memory.source_task_id == "order-" + role
        assert set(memory.evidence_event_ids) == {"evt-" + role, "terminal-" + role}
        assert not gateway.memory_for(role, "group:another-team").retrieve("inventory")
        assert ("failure" in memory.avoid) == (role == "reviewer")


def test_primary_models_receive_only_their_scoped_lessons_independent_checks_do_not():
    from evo_ma.contracts import AgentContext, MemoryEntry, ROLES, RoleExecutionRequest, TaskInput
    from evo_ma.integration.model_memory import include_experience, presented_ids
    for role in ROLES:
        memory = MemoryEntry(memory_id="mem", owner_agent=role, scope_id="group:desk", trigger="inventory",
                             lesson="Read the current manifest.", source_task_id="one", evidence_event_ids=["event"])
        task = TaskInput(run_id="r", task_id="t", scope_id="group:desk", assigned_agent=role, goal="Audit stock")
        request = RoleExecutionRequest(execution_id="e", task=task, context=AgentContext(memories=[memory]))
        messages = [{"role": "system", "content": "Prepare the response."}, {"role": "user", "content": '{"files":[]}' }]
        schema = {"title": "TeamDocumentDecisions" if role == "reviewer" else "AgentReply"}
        projected = include_experience(request, schema, messages)
        assert presented_ids(request, schema, projected) == {"mem"}
        assert include_experience(request, schema, projected) is projected
        for independent in [{"title": "WitnessRecheck"}, {"title": "ReviewConflictReassessment"}, {}]:
            assert include_experience(request, independent, messages) is messages
            assert not presented_ids(request, independent, projected)
        for outside in (task.model_copy(update={"scope_id": "private:" + role + ":1"}),
                        task.model_copy(update={"scope_id": "group:other"})):
            assert include_experience(request.model_copy(update={"task": outside}), schema, messages) is messages
