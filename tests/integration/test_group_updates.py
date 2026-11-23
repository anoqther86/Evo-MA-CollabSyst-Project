"""A genuine second requester command can amend a round while the dispatcher owns its long lock."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event

import httpx
import pytest

from evo_ma.config import Settings
from evo_ma.agents.requirements import human_requirement_control
from evo_ma.contracts import ErrorInfo
from evo_ma.integration import engine
from evo_ma.integration.model import TrustedModelClient
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.integration.team import TeamBackend


@pytest.mark.parametrize("old_worker_timed_out", [False, True])
def test_concurrent_update_survives_old_inflight_reply_and_deduplicates_across_process_clients(
        tmp_path, monkeypatch, old_worker_timed_out):
    entered, release = Event(), Event()
    messages = []
    def transport(request):
        packet = json.loads(json.loads(request.content)["messages"][-1]["content"])
        messages.append(packet)
        if len(messages) == 1:
            entered.set()
            assert release.wait(8), "The concurrent requester could not reach the inbox"
        summary = "Old edition" if len(messages) == 1 else "Revised edition"
        return httpx.Response(200, json={"model": "fixture", "choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"kind": "submit", "payload": {"result_type": "answer", "summary": summary,
                                 "artifact_refs": [], "evidence_event_ids": []}})}}]})
    monkeypatch.setattr(engine, "TrustedModelClient", lambda settings, path: TrustedModelClient(
        settings, tmp_path / "allowance.json", transport=httpx.MockTransport(transport)))
    if old_worker_timed_out:
        original = TeamBackend.run_role
        def timed_out(self, request):
            result = original(self, request)
            if len(messages) == 1:
                return result.model_copy(update={"ok": False, "reply": None,
                    "error": ErrorInfo(code="TIMEOUT", message="The superseded attempt timed out.")})
            return result
        monkeypatch.setattr(TeamBackend, "run_role", timed_out)
    settings = Settings(data_dir=tmp_path, mode="real", provider="hkgai", model="fixture",
                        base_url="https://api1.hkgai.net", api_key="fixture")
    team = Sessions(tmp_path, engine.TeamEngine(settings))
    second = Sessions(tmp_path, engine.TeamEngine(settings))
    for name in ("lead-team", "unrelated"):
        team.create(build_scenario(name), "live")
    text, update_id = "Include the revised edition.", "edition"
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(team.post, "lead-team", "Prepare an edition.", run_id="publication")
        try:
            assert entered.wait(8)
            with pytest.raises(ValueError, match="current assignment"):
                second.update("unrelated", "publication", text)
            for _ in range(2):
                receipt = second.update("lead-team", "publication", text, update_id=update_id)
                assert receipt["status"] == "QUEUED"
            with pytest.raises(ValueError, match="different content"):
                second.update("lead-team", "publication", "A different change.", update_id=update_id)
        finally:
            release.set()
        report = future.result(timeout=15)
    assert report["status"] == "DONE" and report["tasks"][0]["summary"] == "Revised edition"
    assert report["applied_updates"] == [update_id]
    assert text not in messages[0]["task"]["acceptance"] and text in messages[1]["task"]["acceptance"]
    notices = [m for m in report["messages"] if m["source_message_id"] == "update-edition"]
    assert len(notices) == 1 and notices[0]["content"] == text and notices[0]["provenance"] == "human"
    audit = team.engine.snapshot("publication")["events"]
    assert sum(e["type"] == "in_flight_action_superseded" for e in audit) == 1
    metered = [e["data"] for e in audit if e["type"] == "role_step" and e["data"].get("superseded")]
    assert len(metered) == 1 and metered[0]["usage"]["calls"] == 1
    assert metered[0]["error_code"] == ("TIMEOUT" if old_worker_timed_out else None)
    assert second.update("lead-team", "publication", text, update_id=update_id)["status"] == "APPLIED"
    with pytest.raises(ValueError, match="closed"):
        second.update("lead-team", "publication", "New work.")


def test_question_answer_reaches_asking_agent_while_sibling_and_original_post_are_running(tmp_path, monkeypatch):
    busy, release = Event(), Event()
    seen = {"coder": [], "researcher": []}
    run_role = TeamBackend.run_role
    def observe(self, request):
        role, context = request.task.assigned_agent, request.context
        if role in seen and context.phase == "work":
            active = human_requirement_control(request.task, context).get("requests", [])
            seen[role].append(({m.message_id: (m.sender, m.content) for m in context.messages},
                               {r["message_id"]: r["content"] for r in active}))
            if role == "coder" and len(seen[role]) == 1:
                busy.set()
                assert release.wait(8), "The second command was blocked behind the running post"
        return run_role(self, request)
    monkeypatch.setattr(TeamBackend, "run_role", observe)
    sessions = Sessions(tmp_path, engine.TeamEngine(Settings(tmp_path)))
    writer = Sessions(tmp_path, engine.TeamEngine(Settings(tmp_path)))
    for name in ("desk", "elsewhere"):
        sessions.create(build_scenario(name), "offline", source_mode="local_only")
    item = lambda key, role: {"local_key": key, "proposed_agent": role, "goal": "Prepare your contribution.",
                               "acceptance": []}
    plan = {"kind": "plan", "payload": {"items": [item("policy", "researcher"), item("record", "coder")],
            "wait_for": [{"local_key":"policy"}, {"local_key":"record"}], "updates":[]}}
    done = {"kind": "submit", "payload": {"result_type":"answer", "summary":"Recorded the supplied units.",
                                          "artifact_refs":[], "evidence_event_ids":[]}}
    ask = {"kind": "ask_human", "payload": {"question_type":"clarification",
                                            "question":"Which display unit should we use?", "options":[]}}
    options = {"scripts":{"coordinator":[plan, done], "researcher":[ask, done], "coder":[done]}}
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(sessions.post, "desk", "Prepare the display.", run_id="display", options=options)
        try:
            assert busy.wait(8)
            pending = sessions.status("desk")["pending_requests"]
            assert len(pending) == 1 and pending[0]["actor_id"] == "records_analyst"
            request_id = pending[0]["request_id"]
            with pytest.raises(ValueError, match="assignment"):
                writer.reply("elsewhere", request_id, run_id="display", answer="mm")
            with pytest.raises(ValueError, match="assignment"):
                writer.reply("desk", request_id, run_id="older-run", answer="mm")
            with pytest.raises(ValueError, match="pending"):
                writer.reply("desk", "unknown-question", run_id="display", answer="mm")
            one = writer.reply("desk", request_id, run_id="display", answer="centimetres")
            two = writer.reply("desk", request_id, run_id="display", answer="centimetres")
            assert one == two and one["status"] == "QUEUED"
            with pytest.raises(ValueError, match="different answer"):
                writer.reply("desk", request_id, run_id="display", answer="miles")
        finally:
            release.set()
        result = future.result(timeout=15)
    assert result["status"] == "DONE" and not result["pending_requests"]
    answer_id = one["reply_id"]
    for calls in seen.values():
        assert len(calls) == 2
        (first_messages, first_requirements), (second_messages, _) = calls
        assert answer_id not in first_messages and answer_id not in first_requirements
        assert answer_id in second_messages
    asker_messages, asker_requirements = seen["researcher"][1]
    assert asker_messages[answer_id] == ("human", "centimetres")
    assert asker_requirements[answer_id] == "centimetres"
    sibling_messages, sibling_requirements = seen["coder"][1]
    sender, guidance = sibling_messages[answer_id]
    assert sender == "system" and "centimetres" in guidance and ask["payload"]["question"] not in guidance
    assert answer_id not in sibling_requirements
    state = sessions.engine.snapshot("display")
    assert state["consumed_replies"] == [one["reply_id"]]
    assert state["requests"][request_id]["answer"]["answer"] == "centimetres"
    assert any(e["type"] == "in_flight_action_superseded" and e["data"]["reply_request_ids"] == [request_id]
               for e in state["events"])
    assert writer.reply("desk", request_id, run_id="display", answer="centimetres")["status"] == "APPLIED"
