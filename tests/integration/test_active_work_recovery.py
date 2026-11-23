from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def order(label, role, goal, dependencies=()):
    return {"local_key": label, "proposed_agent": role, "goal": goal,
            "acceptance": ["Identify the recorded measurement."],
            "depends_on": [{"local_key": k} for k in dependencies]}


def plan(items, wait):
    return {"kind": "plan", "payload": {"items": items, "updates": [],
                                         "wait_for": [{"local_key": wait}]}}


ANSWER = {"kind":"submit", "payload":{"result_type":"answer", "summary":"The recorded height is 12 cm.",
                                      "artifact_refs":[], "evidence_event_ids":[]}}
OPEN = {"kind":"ask_human", "payload":{"question_type":"clarification", "question":"Which gauge record should I read?",
                                       "options":["First inspection", "Second inspection"]}}
FAILED = {"kind":"fail", "payload":{"error_code":"TOOL_ERROR","message":"The calibrated scale is unavailable.",
                                     "recoverable":False}}


def run_case(tmp_path, leader):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("instruments"), "offline")
    status = sessions.post("instruments", "Collect the instrument readings and report in this chat.",
        run_id="reading", options={"scripts":{"coordinator":leader, "researcher":[OPEN,ANSWER],
                                               "coder":[FAILED], "reviewer":[ANSWER]}})
    assert status["status"] == "WAITING_HUMAN"
    state = sessions.engine.snapshot("reading")
    return sessions, state, status["pending_requests"][0]["request_id"]


def test_wait_for_live_transitive_input_after_sibling_failure_then_resume(tmp_path):
    source = order("survey","researcher","Collect the height measurement.")
    independent = order("other","coder","Read the nearby scale.")
    conclusion = order("note","reviewer","Summarize the instrument readings.", ["survey","other"])
    sessions, state, request = run_case(tmp_path,[plan([source,independent,conclusion], "note"),ANSWER])
    root = state["tasks"][state["root_task_id"]]
    gathering, _, note = root["children"]
    assert state["tasks"][note]["status"] == "BLOCKED"
    assert root["wait_for"] == [gathering] and root["status"] == "WAITING_CHILD"
    assert state["tasks"][gathering]["status"] == "WAITING_HUMAN"
    sessions.reply("instruments",request,answer="Read the second inspection record.")
    sessions.resume("instruments")
    state = sessions.engine.snapshot("reading")
    assert state["tasks"][gathering]["status"] == "DONE"
    assert not any(e["type"]=="task_terminal" and e["data"]["status"]=="CANCELLED" for e in state["events"])


def test_repeated_source_coalesces_but_new_downstream_work_is_dispatched(tmp_path):
    source = order("sample","researcher","Collect the height measurement.")
    failing = order("other","coder","Read the nearby scale.")
    same = {**source, "local_key":"same-sample"}
    dependent = order("note","reviewer","Summarize the instrument readings.", ["same-sample"])
    sessions, state, request = run_case(tmp_path, [plan([source,failing],"other"),
                                                    plan([same,dependent],"note"),ANSWER])
    root = state["tasks"][state["root_task_id"]]
    researchers = [c for c in root["children"] if state["tasks"][c]["input"]["assigned_agent"]=="researcher"]
    reviews = [state["tasks"][c] for c in root["children"] if state["tasks"][c]["input"]["assigned_agent"]=="reviewer"]
    assert len(researchers) == len(reviews) == 1
    assert reviews[0]["dependencies"] == researchers
    assert any(e["type"]=="active_order_reused" and e["data"]["child_ids"]==researchers for e in state["events"])
    sessions.reply("instruments", request, answer="Read the second inspection record.")
    sessions.resume("instruments")
    assert sessions.engine.snapshot("reading")["tasks"][researchers[0]]["status"]=="DONE"


def test_missing_dependency_report_waits_for_live_sibling_outside_initial_wait(tmp_path):
    source = order("sample","researcher","Collect the height measurement.")
    failing = order("other","coder","Read the nearby scale.")
    early_failure = {"kind":"fail", "payload":{"error_code":"DEPENDENCY_FAILED",
                     "message":"The readings have not arrived.", "recoverable":False}}
    sessions, state, request = run_case(tmp_path,[plan([source,failing],"other"), early_failure,ANSWER])
    root = state["tasks"][state["root_task_id"]]
    gathering, _ = root["children"]
    assert root["status"]=="WAITING_CHILD" and root["wait_for"]==[gathering]
    sessions.reply("instruments",request,answer="Use the first inspection.")
    sessions.resume("instruments")
    assert sessions.engine.snapshot("reading")["tasks"][gathering]["status"]=="DONE"
