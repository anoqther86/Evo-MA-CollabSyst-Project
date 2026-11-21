"""Run the real team scheduler and session store with controlled, offline role replies."""
import pytest

from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


DECLINE = {"kind": "decline", "payload": {"reason": "I cannot inspect the requested records."}}
FAIL = {"kind": "fail", "payload": {"error_code": "DEPENDENCY_FAILED", "message": "Records unavailable.",
                                     "recoverable": False}}
ASK = {"kind": "ask_human", "payload": {"question_type": "clarification",
                                       "question": "Which label should the certificate use?", "options": []}}
PREMATURE = {"kind": "submit", "payload": {"result_type": "answer", "summary": "Unverified draft",
                                          "artifact_refs": [], "evidence_event_ids": []}}
VERIFIED = {"kind": "submit", "payload": {"result_type": "answer", "summary": "Attached the completed certificate.",
                                         "artifact_refs": "$OBSERVATION_ARTIFACTS", "evidence_event_ids": []}}


def assign(*, dependent=False):
    return {"kind": "plan", "payload": {"items": [
        {"local_key": "inspect", "proposed_agent": "researcher", "goal": "Inspect the records."},
        {"local_key": "write", "proposed_agent": "coder", "goal": "Prepare the label certificate.",
         "depends_on": [{"local_key": "inspect"}] if dependent else []}],
        "updates": [], "wait_for": [{"local_key": "inspect"}, {"local_key": "write"}]}}


def start(directory, roles):
    sessions = Sessions(directory, TeamEngine(Settings(directory)))
    sessions.create(build_scenario("labels"), "offline")
    initial = sessions.post("labels", "Prepare a label certificate.", run_id="handoff", options={"scripts": roles})
    return sessions, initial


@pytest.mark.parametrize("researcher", [[FAIL], {"offer_reply": DECLINE, "replies": [FAIL]}],
                         ids=["failed-sibling", "declined-invitation"])
def test_pending_human_step_survives_premature_submit_and_restart(tmp_path, researcher):
    write = {"kind": "tool", "payload": {"tool_name": "files.write", "arguments": {
        "path": "label.txt", "content": "Label: green\n"}}}
    export = {"kind": "tool", "payload": {"tool_name": "artifacts.export", "arguments": {"paths": ["label.txt"]}}}
    sessions, view = start(tmp_path, {"coordinator": [assign(), PREMATURE, VERIFIED],
                                      "researcher": researcher, "coder": [ASK, write, export, VERIFIED]})
    assert view["status"] == "WAITING_HUMAN"
    state = sessions.engine.snapshot("handoff")
    root = state["tasks"][state["root_task_id"]]
    researcher_id, writer = root["children"]
    assert root["status"] == "WAITING_CHILD" and root["wait_for"] == [writer]
    assert state["tasks"][writer]["status"] == "WAITING_HUMAN"
    assert not root["artifact_refs"] and not root["summary"]
    deferred, = [e for e in state["events"] if e["type"] == "coordinator_submit_deferred"]
    assert writer in deferred["data"]["open_child_ids"]
    if isinstance(researcher, dict):
        assert deferred["data"]["declined_child_ids"] == [researcher_id]
    assert all("Unverified draft" not in message["content"] for message in state["messages"])
    request, = view["pending_requests"]
    sessions.reply("labels", request["request_id"], answer="Green", provenance="proxy-rehearsal")
    restarted = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    assert restarted.resume("labels")["status"] == "DONE"
    state = restarted.engine.snapshot("handoff")
    root = state["tasks"][state["root_task_id"]]
    ref, = root["artifact_refs"]
    assert state["tasks"][writer]["status"] == "DONE" and state["tasks"][writer]["artifact_refs"] == [ref]
    assert root["summary"] == "Attached the completed certificate."
    assert not any(e["type"] == "invalid_reply" for e in state["events"])


def test_declined_producer_and_blocked_consumer_close_without_false_delivery(tmp_path):
    sessions, result = start(tmp_path, {"coordinator": [assign(dependent=True), PREMATURE],
                                        "researcher": {"offer_reply": DECLINE, "replies": [FAIL]},
                                        "coder": [VERIFIED]})
    state = sessions.engine.snapshot("handoff")
    root = state["tasks"][state["root_task_id"]]
    producer, consumer = (state["tasks"][cid] for cid in root["children"])
    assert result["status"] == root["status"] == "BLOCKED"
    assert producer["status"] == consumer["status"] == "BLOCKED"
    assert not root["artifact_refs"] and not root["summary"]
    assert root["invalid_replies"] == 0 and root["step_seq"] == 3
    assert any(e["type"] == "coordinator_submit_deferred" for e in state["events"])
    assert "declined" in root["error"]


def test_declined_delegation_keeps_original_request_outcome(tmp_path):
    delegate = {"kind": "delegate", "payload": {"target_agent": "researcher", "goal": "Inspect the records.",
                                                "reason": "Independent check", "acceptance": []}}
    sessions, result = start(tmp_path, {"coordinator": [delegate, PREMATURE],
                                        "researcher": {"offer_reply": DECLINE, "replies": [FAIL]}})
    state = sessions.engine.snapshot("handoff")
    request, = [r for r in state["requests"].values() if r["type"] == "child"]
    assert result["status"] == "BLOCKED"
    assert request["status"] == "DECLINED" and request["result"]["reason"] == DECLINE["payload"]["reason"]
