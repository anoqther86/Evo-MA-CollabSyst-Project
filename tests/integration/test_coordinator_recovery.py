"""A failed child should lead to a different decision unless conditions have changed."""

import pytest

from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


GOAL = "Read the gauge and report the measurement."
ACCEPTANCE = ["Give the unit", "Identify the gauge"]
FAIL = {"kind": "fail", "payload": {"error_code": "TOOL_ERROR", "message": "Gauge link unavailable",
                                     "recoverable": False}}
SUBMIT = {"kind": "submit", "payload": {"result_type": "answer", "summary": "Recorded the available evidence.",
                                        "artifact_refs": [], "evidence_event_ids": []}}


def plan(label, *, role="coder", goal=GOAL, acceptance=ACCEPTANCE):
    return {"kind": "plan", "payload": {"items": [
        {"local_key": label, "proposed_agent": role, "goal": goal, "acceptance": acceptance}],
        "updates": [], "wait_for": [{"local_key": label}]}}


def run_gauge(tmp_path, steps):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("gauge"), "offline")
    status = sessions.post("gauge", "Verify a newly installed gauge.", run_id="measurement", options={
        "scripts": {"coordinator": steps, "coder": [FAIL], "researcher": [SUBMIT]}})
    return sessions, status


@pytest.mark.parametrize("as_delegate", [False, True], ids=["renamed-plan-item", "delegate-same-work"])
def test_coordinator_can_change_route_after_unchanged_assignment_is_rejected(tmp_path, as_delegate):
    same = plan("second", goal=GOAL + " ", acceptance=ACCEPTANCE[::-1])
    if as_delegate:
        same = {"kind": "delegate", "payload": {"target_agent": "coder", "goal": GOAL,
                "acceptance": ACCEPTANCE, "reason": "Repeating the first request"}}
    sessions, status = run_gauge(tmp_path, [plan("first"), same,
        plan("third", role="researcher", goal="Verify the last signed gauge measurement."), SUBMIT])

    state = sessions.engine.snapshot("measurement")
    first, alternate = state["tasks"][state["root_task_id"]]["children"]
    assert status["status"] == "DONE" and state["tasks"][alternate]["status"] == "DONE"
    feedback, = [e for e in state["events"] if e["type"] == "repeated_assignment_rejected"]
    assert feedback["data"]["failed_child_ids"] == [first]
    root = state["tasks"][state["root_task_id"]]
    observation, = [o for o in root["observations"] if feedback["event_id"] in o["evidence_event_ids"]]
    assert observation["payload"]["unchanged_failed_children"] == [first]
    assert not any(e["type"] == "invalid_reply" for e in state["events"])


def test_repeating_the_same_failed_recovery_ends_as_blocked(tmp_path):
    sessions, result = run_gauge(tmp_path, [plan("first"), plan("second"), plan("third")])
    state = sessions.engine.snapshot("measurement")
    assert result["status"] == "BLOCKED"
    assert len(state["tasks"][state["root_task_id"]]["children"]) == 1


def test_new_requester_evidence_allows_one_fresh_assignment_after_resume(tmp_path):
    ask = {"kind": "ask_human", "payload": {"question_type": "clarification",
                                            "question": "Has the gauge link been repaired?", "options": []}}
    sessions, result = run_gauge(tmp_path, [plan("first"), ask, plan("after-repair"), plan("again"), FAIL])
    request, = result["pending_requests"]
    sessions.reply("gauge", request["request_id"], answer="The repaired link is available.",
                   provenance="proxy-rehearsal")
    restarted = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    assert restarted.resume("gauge")["status"] == "FAILED"
    state = restarted.engine.snapshot("measurement")
    first, after_repair = state["tasks"][state["root_task_id"]]["children"]
    assert first != after_repair
    blocked, = [e for e in state["events"] if e["type"] == "repeated_assignment_rejected"]
    assert blocked["data"]["failed_child_ids"] == [after_repair]


def test_new_artifact_version_allows_materially_different_recovery(tmp_path):
    revised = plan("with-reading")
    revised["payload"]["items"][0]["input_refs"] = "$OBSERVATION_ARTIFACTS"
    write = {"kind": "tool", "payload": {"tool_name": "files.write", "arguments": {
        "path": "reading.txt", "content": "Signed reading: 11 kPa."}}}
    export = {"kind": "tool", "payload": {"tool_name": "artifacts.export",
                                          "arguments": {"paths": ["reading.txt"]}}}
    sessions, status = run_gauge(tmp_path, [plan("first"), write, export, revised, FAIL])
    state = sessions.engine.snapshot("measurement")
    first, second = state["tasks"][state["root_task_id"]]["children"]
    assert status["status"] == "FAILED" and not state["tasks"][first]["input"]["inputs"]
    ref, = state["tasks"][second]["input"]["inputs"]
    assert ref["version"] == 1 and len(ref["sha256"]) == 64
    assert not any(e["type"] == "repeated_assignment_rejected" for e in state["events"])


@pytest.mark.parametrize("followup", ["repeat", "independent-draft", "new-requirements", "final-audit"])
def test_limit_on_unanswered_preparatory_review_across_new_sources_and_task_ids(tmp_path, followup):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("training"), "offline")
    criteria = ["Name a supporting passage", "List unresolved matters"]
    def advice(key):
        proposed = plan(key, role="reviewer", goal="Assess the training records. Return your findings.",
                        acceptance=criteria)
        if key == "training-2":
            proposed["payload"]["items"][0]["goal"] = "Please evaluate training records and provide your findings."
        proposed["payload"]["items"][0].update(input_refs="$LAST_EXPORT_ARTIFACTS",
                                               work_order={"capability":"assess", "extra_tools":[]})
        return proposed
    actions = []
    for n in range(3):
        name = f"support-{n}.txt"
        actions.extend([
            {"kind": "tool", "payload": {"tool_name": "files.write", "arguments":
                                        {"path": name, "content": f"Training observation {n}."}}},
            {"kind": "tool", "payload": {"tool_name": "artifacts.export", "arguments": {"paths":[name]}}},
            advice(f"training-{n}")])
    if followup == "repeat":
        actions.append(advice("renamed-again"))
    elif followup == "new-requirements":
        actions.extend([{"kind":"ask_human","payload":{"question_type":"clarification","options":[],
                        "question":"What additional evidence should the assessment address?"}}, advice("new-basis"), FAIL])
    elif followup == "independent-draft":
        actions.extend([plan("draft", role="coder", goal="Write a provisional summary of the training records. "
                    "Disclose that the independent assessment was unavailable.", acceptance=["State the limitation."]), SUBMIT])
    else:
        audit = plan("audit", role="reviewer", goal="Inspect the finished report and return a release verdict.",
                     acceptance=criteria)
        audit["payload"]["items"][0]["input_refs"] = "$LAST_EXPORT_ARTIFACTS"
        actions.extend([audit, FAIL])
    result = sessions.post("training", "Prepare a training summary.", run_id="training-session", options={
        "scripts": {"coordinator": actions, "reviewer":[FAIL], "coder":[SUBMIT]},
        "budget":{"max_steps":30}})
    if followup == "new-requirements":
        sessions.reply("training", result["pending_requests"][0]["request_id"], answer="Check the course attendance figures.")
        result = sessions.resume("training")
    state = sessions.engine.snapshot("training-session")
    parent = state["tasks"][state["root_task_id"]]
    created = [state["tasks"][key] for key in parent["children"]]
    assert created[0]["input"]["inputs"] != created[1]["input"]["inputs"]
    alarms = [e["data"] for e in state["events"] if e["type"] == "advisory_retry_limit"]
    assert alarms[0]["attempts"] == [t["input"]["task_id"] for t in created[:2]]
    if followup == "repeat":
        assert result["status"] == "BLOCKED" and len(created) == len(alarms) == 2
        assert not any(task.get("formal_review") for task in created)
    else:
        assert len(created) == 3 and len(alarms) == 1
        if followup == "independent-draft":
            assert result["status"] == "DONE" and created[-1]["input"]["assigned_agent"] == "coder"
            runtime = sessions.engine._for_run("training-session")
            runtime.state = state
            limits = runtime._context(created[-1]).scenario["unavailable_assessments"]
            assert len(limits) == 1 and not limits[0]["clearance"] and limits[0]["attempts"] == alarms[0]["attempts"]
        elif followup == "new-requirements":
            assert created[-1]["requirement_version"] == 2
        else:
            assert "finished report" in created[-1]["input"]["goal"]
