"""Exercise timeout recovery through the team entry point with local HTTP fixtures."""

import json
from types import SimpleNamespace

import httpx
import pytest

from evo_ma.config import Settings
from evo_ma.integration import engine
from evo_ma.integration.model import TrustedModelClient
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.runtime import dispatcher


TIMEOUT = object()
WRITE = {"kind": "tool", "payload": {"tool_name": "files.write",
         "arguments": {"path": "reading.txt", "content": "sensor 7"}}}
ASK = {"kind": "ask_human", "payload": {"question_type": "clarification",
       "question": "Which unit should accompany this reading?", "options": []}}
SUBMIT = {"kind": "submit", "payload": {"result_type": "answer", "summary": "sensor 7: 19 C",
          "evidence_event_ids": [], "artifact_refs": []}}


def make_session(tmp_path, monkeypatch, responses):
    calls = []
    settings = Settings(data_dir=tmp_path, mode="real", provider="hkgai", model="synthetic",
                        base_url="https://api1.hkgai.net", api_key="synthetic-test-key")

    def respond(request):
        calls.append(json.loads(request.content))
        reply = responses[len(calls) - 1]
        if callable(reply):
            reply = reply()
        if reply is TIMEOUT:
            raise httpx.ReadTimeout("local injected timeout", request=request)
        return httpx.Response(200, json={"model": "synthetic", "choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps(reply)}}]})

    def make_client(settings, ledger):
        return TrustedModelClient(settings, tmp_path / "ledger.json", transport=httpx.MockTransport(respond))

    monkeypatch.setattr(engine, "TrustedModelClient", make_client)
    sessions = Sessions(tmp_path, engine.TeamEngine(settings))
    sessions.create(build_scenario("sensors"), "live")
    return sessions, calls


@pytest.mark.parametrize("last_reply,expected", [(SUBMIT, "DONE"), (TIMEOUT, "FAILED")])
def test_only_one_decision_retry_survives_resume_and_preserves_tool_receipts(tmp_path, monkeypatch, last_reply, expected):
    sessions, calls = make_session(tmp_path, monkeypatch, [WRITE, TIMEOUT, ASK, last_reply])
    waiting = sessions.post("sensors", "Record the known sensor reading.", run_id="reading")
    assert waiting["status"] == "WAITING_HUMAN"
    retry_context = json.loads(calls[2]["messages"][-1]["content"])
    assert retry_context["observations"][-1]["payload"]["retry_cause"] == "model_request_timeout"
    request, = waiting["pending_requests"]
    sessions.reply("sensors", request["request_id"], answer="Use degrees Celsius.")

    restarted = Sessions(tmp_path, engine.TeamEngine(sessions.engine.settings))
    assert restarted.resume("sensors")["status"] == expected
    snapshot = restarted.engine.snapshot("reading")
    root = snapshot["tasks"][snapshot["root_task_id"]]
    retried, = [e for e in snapshot["events"] if e["type"] == "model_retry_scheduled"]
    assert retried["task_id"] == snapshot["root_task_id"] and root["model_retry_used"]
    assert [r["payload"]["tool_name"] for r in snapshot["requests"].values() if r["type"] == "tool"] == ["files.write"]
    statuses = [row["status"] for row in json.loads((tmp_path / "ledger.json").read_bytes())["calls"]]
    assert statuses == ["ok", "timeout", "ok", "timeout" if last_reply is TIMEOUT else "ok"]


@pytest.mark.parametrize("reply,max_steps", [
    ({"kind": "fail", "payload": {"error_code": "TIMEOUT", "message": "An external action timed out.",
                                 "recoverable": True}}, 8),
    (TIMEOUT, 2),  # The initial offer and the timed-out decision consume the two available steps.
])
def test_self_reported_timeout_or_exhausted_steps_do_not_retry(tmp_path, monkeypatch, reply, max_steps):
    sessions, calls = make_session(tmp_path, monkeypatch, [reply])
    status = sessions.post("sensors", "Record a reading.", run_id="bounded",
                           options={"budget": {"max_steps": max_steps}})
    assert status["status"] == "FAILED" and len(calls) == 1
    assert not any(e["type"] == "model_retry_scheduled" for e in sessions.engine.snapshot("bounded")["events"])


def test_expired_run_deadline_cannot_buy_another_model_call(tmp_path, monkeypatch):
    now = 1000.0
    clock = SimpleNamespace(time=lambda: now)
    monkeypatch.setattr(engine, "time", clock)
    monkeypatch.setattr(dispatcher, "time", clock)

    def expire_during_request():
        nonlocal now
        now += 12
        return TIMEOUT

    sessions, calls = make_session(tmp_path, monkeypatch, [expire_during_request])
    outcome = sessions.post("sensors", "Read the sensor.", run_id="deadline",
                            options={"budget": {"timeout_s": 10}})
    assert outcome["status"] == "TIMED_OUT" and len(calls) == 1
    assert not any(e["type"] == "model_retry_scheduled" for e in sessions.engine.snapshot("deadline")["events"])


def test_specialist_timeout_does_not_use_coordinator_retry(tmp_path, monkeypatch):
    plan = {"kind": "plan", "payload": {"items": [
        {"local_key": "check", "proposed_agent": "reviewer", "goal": "Check the sensor label.",
         "acceptance": ["Identify the sensor."]}], "updates": [], "wait_for": [{"local_key": "check"}]}}
    stop = {"kind": "fail", "payload": {"error_code": "DEPENDENCY_FAILED",
                                       "message": "No checked label.", "recoverable": False}}
    sessions, calls = make_session(tmp_path, monkeypatch, [plan, TIMEOUT, stop])
    outcome = sessions.post("sensors", "Verify a sensor label.", run_id="specialist")
    state = sessions.engine.snapshot("specialist")
    root = state["tasks"][state["root_task_id"]]
    child, = root["children"]
    assert state["tasks"][child]["error"].startswith("TIMEOUT")
    assert outcome["status"] == "FAILED" and len(calls) == 3
    assert not any(e["type"] == "model_retry_scheduled" for e in state["events"])
