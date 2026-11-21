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
