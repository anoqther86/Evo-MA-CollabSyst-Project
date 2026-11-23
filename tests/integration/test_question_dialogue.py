"""Human confusion, a proposed answer and a confirmed instruction are different events."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
import shlex
import sys
from threading import Event

import httpx
import pytest

from evo_ma.config import Settings
from evo_ma.integration import question_dialogue as dialogue
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


QUESTION = {"kind":"ask_human","payload":{"question_type":"clarification",
            "question":"Use a point-in-time or rolling inventory count?","options":["point-in-time","rolling"]}}
DONE = {"kind":"submit","payload":{"result_type":"answer","summary":"Counted the available bins.",
        "artifact_refs":[], "evidence_event_ids":[]}}


def open_question(tmp_path, cap=2, *, steps=None):
    group = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    group.create(build_scenario("counting"), "offline", max_clarifications=cap)
    plan = {"kind":"delegate","payload":{"target_agent":"researcher","goal":"Record bin occupancy.",
            "acceptance":["State the counting method."],"reason":"Records specialist owns the count."}}
    status = group.post("counting","Produce an inventory count.",run_id="inventory",options={"scripts":{
            "coordinator":[plan,DONE],"researcher":steps or [QUESTION,DONE]}})
    return group, status


def reply(group, ticket, **kwargs):
    return group.reply("counting",ticket,run_id="inventory",**kwargs)


@pytest.mark.parametrize("message", [
    "What is a rolling count?", "Could you explain what a rolling count means?",
    "这里的滚动统计是指什么呢？", "我没看懂，能解释一下吗？",
])
def test_question_about_terms_is_not_applied_as_an_answer(tmp_path, message):
    group, status = open_question(tmp_path)
    ticket = status["pending_requests"][0]["request_id"]
    assert reply(group,ticket,answer=message)["status"] == "WAITING_ANSWER"
    assert group.resume("counting")["status"] == "WAITING_HUMAN"


def test_explanation_readback_correction_and_replay_preserve_original_ticket(tmp_path,monkeypatch):
    group, status = open_question(tmp_path)
    ticket = status["pending_requests"][0]["request_id"]
    calls = []
    explanation = "A snapshot counts today's bins once; a rolling count averages several days. Which do you need?"
    def asking_member(sessions, owner, actor, scope, request, order, history, text, seconds):
        calls.append(actor["actor_id"])
        assert actor["slot"] == "researcher" and scope.startswith("private:researcher:")
        assert request["request_id"] == ticket and order["goal"] == "Record bin occupancy." and seconds > 0
        return {"answer":explanation,"implementation":"test-original-role","usage":{"calls":1}}
    monkeypatch.setattr(dialogue,"_explain",asking_member)
    first = reply(group,ticket,answer="我没看懂，请解释一下")
    assert first["explanation"] == explanation and first["status"] == "WAITING_ANSWER"
    assert reply(group,ticket,explain="我没看懂，请解释一下") == first and len(calls) == 1
    assert group.resume("counting")["status"] == "WAITING_HUMAN"
    assert not any("我没看懂" in m["content"] for m in group.engine.snapshot("inventory")["messages"])
    draft = reply(group,ticket,answer="Rolling count for seven days.")
    fixed = reply(group,ticket,answer="A single snapshot at 17:00 on Monday.")
    assert draft["confirmation_id"] != fixed["confirmation_id"]
    assert group.status("counting")["pending_requests"][0]["dialogue"]["proposed_answer"] == fixed["proposed_answer"]
    with pytest.raises(ValueError,match="confirmation_id"):
        reply(group,ticket,confirm_answer=draft["confirmation_id"])
    with pytest.raises(ValueError,match="Confirm"):
        group.engine.reply("inventory",request_id=ticket,answer=fixed["proposed_answer"])
    restart = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    resumed = reply(restart,ticket,confirm_answer=fixed["confirmation_id"])
    assert resumed["status"] == "APPLIED" and resumed["current_assignment"]["status"] == "DONE"
    snap = restart.engine.snapshot("inventory")
    assert snap["requests"][ticket]["answer"]["answer"] == fixed["proposed_answer"]
    assert reply(restart,ticket,confirm_answer=fixed["confirmation_id"])["status"] == "APPLIED"
    assert "Rolling count for seven days." not in str(snap["messages"])


def test_cap_yields_work_without_adding_unconfirmed_assumptions(tmp_path):
    group, status = open_question(tmp_path,cap=1)
    ticket = status["pending_requests"][0]["request_id"]
    reply(group,ticket,explain="Explain the difference.")
    last = reply(group,ticket,explain="I still cannot choose; what are the consequences?")
    assert last["status"] == "DEFERRED"
    assert last["current_assignment"]["status"] == "DONE"
    state = group.engine.snapshot("inventory")
    assert state["requests"][ticket]["status"] == "DEFERRED" and "answer" not in state["requests"][ticket]
    assert any(e["type"]=="clarification_limit" for e in state["events"])
    assert len(dialogue.work_intervals(group.engine.store,"inventory",1e12)) == 1


def test_agent_cannot_open_another_question_after_maximum(tmp_path):
    group, status = open_question(tmp_path,cap=1,steps=[QUESTION,QUESTION,DONE])
    reply(group,status["pending_requests"][0]["request_id"],answer="Today's count.")
    assert group.resume("counting")["status"] == "DONE"
    snap = group.engine.snapshot("inventory")
    assert len([r for r in snap["requests"].values() if r["type"]=="human"]) == 1
    assert any(e["type"]=="clarification_limit" for e in snap["events"])


def test_concurrent_explain_issues_one_worker_call_and_never_consumes_answer(tmp_path, monkeypatch):
    group,status = open_question(tmp_path)
    ticket = status["pending_requests"][0]["request_id"]
    started, release = Event(), Event()
    def explain(*args):
        started.set()
        assert release.wait(5)
        return {"answer":"Which period should be counted?","implementation":"mock","usage":{"calls":1}}
    monkeypatch.setattr(dialogue,"_explain",explain)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(reply,group,ticket,explain="Plain words, please.")
        try:
            assert started.wait(5)
            assert group.status("counting")["pending_requests"][0]["dialogue"]["stage"] == "EXPLAINING"
            with pytest.raises(RuntimeError,match="retry"):
                reply(group,ticket,explain="Plain words, please.")
        finally:
            release.set()
        assert first.result()["status"] == "WAITING_ANSWER"
    assert group.engine.snapshot("inventory")["requests"][ticket]["status"] == "PENDING"


def test_real_fixed_worker_explains_with_local_model_transport(tmp_path,monkeypatch):
    import evo_ma.integration.engine as integration_engine
    from evo_ma.integration.model import TrustedModelClient
    captured = []
    def model(request):
        messages = json.loads(request.content)["messages"]
        captured.append(json.dumps(messages))
        action = ({"answer":"One count on a chosen date, or a running count over several dates. Which one?"}
                  if "original_question" in messages[-1]["content"] else QUESTION)
        return httpx.Response(200,json={"model":"test","choices":[{"finish_reason":"stop",
                              "message":{"content":json.dumps(action)}}]})
    monkeypatch.setattr(integration_engine,"TrustedModelClient",partial(TrustedModelClient,transport=httpx.MockTransport(model)))
    launcher = tmp_path/"fixed-member"
    launcher.write_text("#!/bin/sh\nexec "+shlex.quote(sys.executable)+' -I -m evo_ma.role_worker --team-role "$1"\n')
    launcher.chmod(0o700)
    settings = Settings(data_dir=tmp_path, mode="real", api_key="test-only", model="test",
                        provider="hkgai", base_url="https://api1.hkgai.net", team_role_launcher=launcher)
    engine = TeamEngine(settings)
    engine.ledger = tmp_path/"transport.json"
    sessions = Sessions(tmp_path,engine)
    sessions.create(build_scenario("counting"),"live")
    initial = sessions.post("counting","Choose a counting period.",run_id="inventory")
    ticket = initial["pending_requests"][0]["request_id"]
    response = reply(sessions,ticket,explain="What does rolling mean here?")
    assert response["actor_id"] == "desk_lead" and response["explanation"].startswith("One count")
    assert QUESTION["payload"]["question"] in captured[-1]
    assert "What does rolling mean here?" in captured[-1] and "desk_lead" in captured[-1]
    assert engine.snapshot("inventory")["requests"][ticket]["status"] == "PENDING"
    assert len(captured)==2


def test_approval_remains_bound_to_hash_even_after_explanation_limit(tmp_path):
    sessions = Sessions(tmp_path,TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("private-note"),"offline",private_agent="coordinator")
    delegate = {"kind":"delegate","payload":{"target_agent":"coder","goal":"Check the display label",
                              "input_refs":[],"reason":"Independent check","acceptance":["Return the result"]}}
    initial = sessions.post("private-note","Check the label.",run_id="labels",options={"scripts":{
        "coordinator":[delegate,DONE],"coder":[DONE]}})
    approval, = initial["pending_requests"]
    def respond(**kwargs):
        return sessions.reply("private-note",approval["request_id"],run_id="labels",**kwargs)
    for text in ("Explain this","What would happen?"):
        assert respond(explain=text)["status"] == "WAITING_ANSWER"
    assert respond(explain="Why is permission needed?")["status"] == "AWAITING_AUTHORIZATION"
    with pytest.raises(ValueError,match="decision"):
        respond(answer="Yes, go ahead.")
    with pytest.raises(ValueError,match="confirmation_id"):
        respond(confirm_answer="fake")
    with pytest.raises(ValueError,match="hash"):
        respond(decision="approve",action_hash="0"*64)
    assert sessions.status("private-note")["pending_requests"][0]["request_id"] == approval["request_id"]
    assert respond(decision="deny")["status"] == "QUEUED"
