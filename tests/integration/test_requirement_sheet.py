from types import SimpleNamespace

import pytest

from evo_ma.config import Settings
from evo_ma.integration import requirement_sheet as requirements
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.integration.work_orders import assigned_catalog, issue


def test_confirmed_changes_reach_existing_and_new_orders_and_keep_original_goal(tmp_path):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("desk"), "offline")
    ask = {"kind": "ask_human", "payload": {"question_type": "clarification",
            "question": "Which units and sections should we use?", "options": []}}
    plan = {"kind": "plan", "payload": {"items": [{"local_key": "write", "proposed_agent": "coder",
            "goal": "Prepare the report.", "acceptance": ["Show the figures in yards."]}],
            "updates": [], "wait_for": [{"local_key": "write"}]}}
    done = {"kind": "submit", "payload": {"result_type": "answer", "summary": "Result ready.",
            "artifact_refs": [], "evidence_event_ids": []}}
    options = {"acceptance": ["Show the figures in yards."], "scripts":
               {"coordinator": [ask, plan, done], "coder": [ask, done]}}
    goal = "Deliver a report. Include a timeline."
    result = sessions.post("desk", goal, run_id="run", options=options)
    assert result["requirement_sheet"]["version"] == 1
    def answer_run(status, text):
        sessions.reply("desk", status["pending_requests"][0]["request_id"], run_id="run", answer=text)
        return sessions.resume("desk")
    result = answer_run(result, "Replace R3 with Use metres.\nRemove R2")
    assert result["requirement_sheet"]["version"] == 2
    result = answer_run(result, "Include the sample size.")
    assert result["status"] == "DONE"
    assert result["goal"] == goal and result["tasks"][0]["goal"] == "Deliver a report."
    assert [r["text"] for r in result["requirement_sheet"]["items"]] == [
        "Deliver a report.", "Use metres.", "Include the sample size."]
    for task in result["tasks"]:
        assert task["acceptance"] == ["Use metres.", "Include the sample size."]
        assert task["requirement_version"] == 3


def test_leader_cannot_remove_requirement_without_exact_current_confirmation():
    sheet = requirements.new_sheet("Deliver an audio guide.", ["Include a transcript."])
    proposal = requirements.proposal_for_question(sheet, {"version": 1, "operation": "remove", "id": "R2"})
    request = {"requirement_proposal": proposal}
    assert "Include a transcript" in proposal["summary"]
    assert requirements.confirmed_content(sheet, request, "No") is None
    assert requirements.confirmed_content(sheet, request, "Yes") == "Remove R2"
    assert requirements.edit(sheet, "message1", "Allow captions.")
    assert requirements.confirmed_content(sheet, request, "Yes") is None
    assert not requirements.edit(sheet, "message1", "Remove R2")
    assert "Include a transcript." in requirements.criteria(sheet, [], root=True)


def test_named_withdrawal_preserves_other_deliverables_and_refuses_to_guess():
    original = "Provide an appendix and a timeline. Include a summary."
    sheet = requirements.new_sheet(original, [])
    assert requirements.edit(sheet, "human1", "Actually, leave out the appendix.")
    assert requirements.active_goal(sheet) == "Provide a timeline. Include a summary."
    assert requirements.criteria(sheet, ["Provide an appendix and a timeline."]) == ["Provide a timeline."]
    sheet = requirements.new_sheet(original, ["Provide a timeline and a table."])
    assert requirements.edit(sheet, "human2", "Omit the timeline.")
    assert requirements.active_goal(sheet) == original
    bound = {"choose_requirement": sheet["pending_change"]}
    command = requirements.confirmed_content(sheet, bound, "R3")
    assert command == "Replace R3 with Provide a table."
    assert requirements.edit(sheet, "human3", command)
    assert requirements.active_goal(sheet) == original and sheet["items"][2]["text"] == "Provide a table."


@pytest.mark.parametrize("question,proposal_text,answer,display_change", [
    ("What is your investment horizon and risk tolerance?",
     "Client preferences to be confirmed: time horizon, risk tolerance, and investment objective.",
     "Five years with balanced risk.", False),
    ("Which audience and reading level should the guide serve?",
     "Requester details to be collected: audience and reading level.", "First-year readers.", False),
    ("Should we collect a signed attendance sheet? Who should receive it?",
     "Collect a signed attendance sheet before delivery.", "Yes", True),
    ("What runtime should we use?", "Run automated compatibility tests on all supported platforms.",
     "Python 3.11. Keep the current test scope.", True),
])
def test_information_gathering_preserves_real_answer_and_scope_consent(tmp_path, question, proposal_text, answer, display_change):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("desk"), "offline")
    ask = {"kind": "ask_human", "payload": {"question_type": "clarification", "question": question,
            "options": ["Yes", "No"]}, "resume_state": {"requirement_proposal": {
                "version": 1, "operation": "add", "text": proposal_text}}}
    done = {"kind": "submit", "payload": {"result_type": "answer", "summary": "Ready.",
            "artifact_refs": [], "evidence_event_ids": []}}
    public = sessions.post("desk", "Draft a project report.", run_id="run", options={
                           "scripts": {"coordinator": [ask, done]}})
    ticket = public["pending_requests"][0]
    assert ("Apply this change?" in ticket["payload"]["question"]) == display_change
    if not display_change:
        assert ticket["payload"]["question"] == question and ticket["payload"]["options"] == []
    sessions.reply("desk", ticket["request_id"], run_id="run", answer=answer)
    final = sessions.resume("desk")
    assert final["status"] == "DONE"
    expected = proposal_text if display_change and answer == "Yes" else answer
    assert [row["text"] for row in final["requirement_sheet"]["items"]] == ["Draft a project report.", expected]


def test_confirmed_tool_change_revokes_existing_grants_and_prevents_new_ones():
    scene = build_scenario("desk")
    scope = scene["scope_id"]
    sheet = requirements.new_sheet("Prepare a handout.", [])
    state = {"scenario": scene, "requirement_sheet": sheet, "team_options": {}}
    gateway = SimpleNamespace(code_runner=None, search=object(), catalog=lambda slot: ["files.read", "search.fetch"])
    task = SimpleNamespace(assigned_agent="researcher", scope_id=scope, task_kind="work", parent_task_id="lead")
    order = {"capability": "primary", "extra_tools": ["search.query"]}
    parent = {"input": {"assigned_agent": "coordinator", "scope_id": scope}}
    assert issue(gateway, state, parent, "researcher", order) == order
    requirements.edit(sheet, "human1", "Use only the supplied materials.")
    context = SimpleNamespace(scenario={"scope_id": scope, "slot": "researcher", "work_order":order,
                              "requirement_denied_tools": requirements.denied_tools(sheet)})
    assert assigned_catalog(gateway, task, context) == ["files.read"]
    with pytest.raises(ValueError, match="search.query"):
        issue(gateway, state, parent, "researcher", order)
    assert requirements.for_scope(state, "private:unrelated") is None
    requirements.edit(sheet, "human2", "Remove R2")
    assert issue(gateway, state, parent, "researcher", order) == order
