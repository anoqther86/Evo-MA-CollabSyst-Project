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
    next_run = sessions.post("packing", "Create a crate count workflow.", run_id="counts", options={"learn_memory": False})
    assert next_run["status"] == "DONE" and len(calls) == 3
    state = sessions.engine.snapshot("counts")
    assert state["tasks"][state["root_task_id"]]["resume_state"]["applied_memory_id"] == memory_id
    gateway = PhaseToolGateway(tmp_path)
    assert not gateway.memory_for("coder", "group:packing").retrieve("crate")
    assert not gateway.memory_for("coordinator", "group:other").retrieve("crate")


@pytest.mark.parametrize("option,evidence,expected", [
    ({"learn_memory": True}, "absent", []),
    ({"learn_memory": False}, "observed", []),
    ({}, "observed", ["human"]),
])
def test_invisible_evidence_disabled_learning_and_legacy_clarification(tmp_path, monkeypatch, option, evidence, expected):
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
