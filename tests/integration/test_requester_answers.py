from types import SimpleNamespace

import pytest

from evo_ma.config import Settings
from evo_ma.integration import requirement_sheet
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.requester_answers import contradicted_reply, response_context
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def assignment():
    return {"run_id":"tour", "scenario":{"scope_id":"group:gallery"}, "requests":{},
            "requirement_sheet":requirement_sheet.new_sheet("Plan our exhibition.", [])}


def clarify(state, text=None, question="Which room and what date?"):
    req = {"type":"human", "request_id":"q1", "scope_id":"group:gallery", "status":"PENDING",
           "payload":{"question_type":"clarification", "question":question}}
    if text:
        req.update(status="ANSWERED", answer={"reply_id":"reply1", "answer":text})
        requirement_sheet.edit(state["requirement_sheet"], "reply1", text)
    state["requests"]["q1"] = req


@pytest.mark.parametrize("answer,kind", [
    (None,"no_confirmed_reply"), ("Your call.","delegated_choice"),
    ("Up to you.","delegated_choice"), ("Please decide for me.","delegated_choice"),
    ("Go with whatever you think is best.","delegated_choice"),
    ("You decide nothing until I approve.","answered"), ("Can you decide?","answered"),
    ("Keep the opening on Monday. You decide the room, but keep the step-free entrance.","delegated_with_conditions"),
    ("Keep Monday and you choose the room.","delegated_with_conditions"),
    ("You may choose a venue within our existing budget.","delegated_with_conditions"),
    ("I prefer not to answer.","declined_details"), ("Can you decide for me?","answered"),
    ("Do not decide for me.","answered"), ("We don't have a preference yet.","answered"),
    ('The previous invitation said "You have full discretion". Keep the current room.',"answered"),
    ("If the lift is working, you can decide the room.","delegated_with_conditions"),
])
def test_status_comes_from_the_ticket_and_scoped_choice_preserves_actual_words(answer,kind):
    state = assignment()
    clarify(state, answer)
    result = response_context(state, "group:gallery")
    row, = result["clarifications"]
    assert row["kind"] == kind and row.get("answer") == answer
    assert not result["delegation_in_instructions"]
    assert not response_context(state, "private:gallery")


def test_instructions_and_pending_question_do_not_create_a_reply_or_external_approval():
    state = assignment()
    sheet = state["requirement_sheet"] = requirement_sheet.new_sheet("Prepare the menu. You decide the layout.", [])
    clarify(state)
    state["requests"]["extra"] = {**state["requests"]["q1"],"type":"human",
        "payload":{"question_type":"approval","question":"Publish externally?"},"status":"PENDING"}
    result = response_context(state,"group:gallery")
    assert result["delegation_in_instructions"] == [{"requirement_id":sheet["items"][-1]["id"]}]
    row, = result["clarifications"]
    assert row["status"] == "PENDING" and "answer" not in row
    assert not contradicted_reply("The requester never replied.", [row])


def test_detect_only_the_explicit_false_statement_in_an_authored_document():
    state = assignment()
    clarify(state,"You may decide the room. Keep Monday.")
    records = response_context(state,"group:gallery")["clarifications"]
    assert contradicted_reply("The client did not answer the follow-up questions, so we used defaults.", records)
    for text in ("The client did not specify a room. We chose Room A.",
                 "The client did not answer the question about a time.",
                 "If the client did not reply, the system would pause.",
                 "> The client did not reply.", "The client did not reply. They later replied by phone."):
        assert not contradicted_reply(text, records)
    state["requests"]["q2"] = {**state["requests"]["q1"], "request_id":"q2","answer":None,"status":"PENDING"}
    assert not contradicted_reply("The client did not reply.",response_context(state,"group:gallery")["clarifications"])


def test_specified_answer_also_contradicts_missing_reply_but_gives_no_discretion():
    state = assignment()
    clarify(state, "Use Room 4 on Monday.")
    records = response_context(state, "group:gallery")["clarifications"]
    assert records[0]["kind"] == "answered" and records[0]["answer"] == "Use Room 4 on Monday."
    assert contradicted_reply("The customer did not reply.", records)
    assert not contradicted_reply("The customer did not specify a catering budget.",records)


def test_new_question_after_explanation_is_only_confirmed_on_readback(tmp_path):
    sessions = Sessions(tmp_path,TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("gallery"), "offline")
    ask = {"kind":"ask_human","payload":{"question_type":"clarification","question":"Which room should we use?","options":[]}}
    done = {"kind":"submit","payload":{"result_type":"answer","summary":"Done.","artifact_refs":[],"evidence_event_ids":[]}}
    opened = sessions.post("gallery","Choose a venue.",run_id="tour",options={"scripts":{"coordinator":[ask,done]}})
    rid = opened["pending_requests"][0]["request_id"]
    sessions.reply("gallery",rid,run_id="tour",explain="Please explain the choices.")
    text = "Use the north wing. You choose the room."
    pending = sessions.reply("gallery",rid,run_id="tour",answer=text)
    state = sessions.engine.store.load("tour")
    assert response_context(state,state["scenario"]["scope_id"])["clarifications"][0]["status"] == "PENDING"
    sessions.reply("gallery",rid,run_id="tour",confirm_answer=pending["confirmation_id"])
    sessions.resume("gallery")
    state = sessions.engine.store.load("tour")
    scope = state["scenario"]["scope_id"]
    reply, = response_context(state,scope)["clarifications"]
    assert reply["kind"] == "delegated_with_conditions" and reply["answer"] == text
    retry = {"run_id":"tour-retry", "scenario":state["scenario"],"requests":{},"team_options":{"retry_candidate_runs":["tour"]}}
    engine = SimpleNamespace(state=retry,store=sessions.engine.store)
    requirement_sheet.initialize(engine,scope,"Choose a venue.",[])
    assert response_context(retry,scope)["clarifications"] == [reply]
    next_task = {**retry,"run_id":"independent-task","team_options":{}}
    next_task.pop("requirement_sheet")
    requirement_sheet.initialize(SimpleNamespace(state=next_task),scope,"Make a ticketing app.",[])
    assert not response_context(next_task,scope)
