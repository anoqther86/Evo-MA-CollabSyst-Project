"""A privately addressed non-leader may consult, edit, or request the leader's decision."""
import json

import pytest

from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration import private_chat
from evo_ma.integration.member_changes import can_edit, change_snapshot, check_member_submission, enqueue_change
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def active_group(tmp_path):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("team"), "offline", source_mode="local_only")
    done = {"kind": "submit", "payload": {"result_type": "answer", "summary": "# Arrival rules\nShow your pass at the door.",
                                         "artifact_refs": [], "evidence_event_ids": []}}
    writer = {"local_key": "notes", "goal": "Prepare orientation notes inline.", "acceptance": [], "proposed_agent": "coder"}
    plan = {"kind": "plan", "payload": {"items": [writer], "wait_for": [{"local_key": "notes"}], "updates": []}}
    question = {"kind": "ask_human", "payload": {"question_type": "clarification", "question": "Which edition?",
                                                   "options": []}}
    result = sessions.post("team", "Write orientation notes.", run_id="edition", options={
        "scripts": {"coordinator": [plan, done], "coder": [question, done]}})
    req, = result["pending_requests"]
    return sessions, req


@pytest.mark.parametrize("change,classification,leader,expected", [
    ("Use sentence case for headings.", "direct", None, "direct"),
    ("Add a French edition.", "escalate", "approve", "approve"),
    ("Add a French edition.", "direct", "decline", "decline"),
])
def test_private_change_requires_scoped_order_and_reports_delivery(tmp_path, monkeypatch,
                                                                   change, classification, leader, expected):
    sessions, request = active_group(tmp_path)
    order = request["task_id"]
    seen = []
    def turn(sessions, group, actor, scope, messages, action, **kwargs):
        seen.append((actor["slot"], action, json.dumps(messages)))
        return {"answer": "Member considered the change.", "decision": leader if action == "decide" else classification,
                "operation": "sentence_case" if action == "classify" and "case" in change else "other",
                "single_local_edit": True,
                "implementation": actor["slot"], "model": "fixture", "provider": "mock", "usage": {"calls": 0}}
    monkeypatch.setattr(private_chat, "_turn", turn)
    group = sessions._load("team")
    actor = private_chat._actor(group["scenario"], "coder")
    _, _, before = change_snapshot(sessions, group, actor, "edition", order, active=True)
    def ask(who, instruction):
        return private_chat.ask_private(sessions, "team", who, "discussion", "PRIVATE personal aside",
                                        run_id="edition", work_order=order, work_change=instruction)
    with pytest.raises(ValueError, match="assigned to this member"):
        ask("reviewer", change)
    assert ask("coder", None)["status"] == "ANSWERED"
    result = ask("coder", change)["change"]
    assert result["decision"] == expected
    if leader:
        assert seen[-1][:2] == ("coordinator", "decide") and "PRIVATE" not in seen[-1][2]
    else:
        assert all(role == "coder" for role, _, _ in seen)
    # Neither a second racing DM nor a worker in another role may install a competing edit.
    with pytest.raises(ValueError, match="changed during consultation"):
        enqueue_change(sessions, group, actor, "edition", order, "Add page numbers.", before, "direct", None)
    sessions.resume("team")
    sessions.reply("team", request["request_id"], answer="Autumn.")
    final = sessions.resume("team")
    state = sessions.engine.snapshot("edition")
    events = [e for e in state["events"] if e["type"] == "member_change_decision"]
    assert len(events) == 1 and events[0]["data"]["decision"] == expected
    reports = [e for e in state["events"] if e["type"] == "member_change_reported"]
    assert (change in state["tasks"][order]["input"]["acceptance"]) == (expected != "decline")
    assert (change in state["tasks"][state["root_task_id"]]["input"]["acceptance"]) == (expected == "approve")
    assert bool(reports) == (expected != "decline")
    parent = state["tasks"][state["root_task_id"]]
    returns = [o for o in parent["observations"] if o["type"] == "child"]
    assert len(returns) == 1 and returns[0]["payload"]["task_id"] == order
    if expected == "direct":
        assert state["tasks"][order]["member_changes"][0]["verification"]["checked_outputs"] == ["inline response"]
    assert final["status"] == "DONE" and "PRIVATE" not in json.dumps(state)
    with pytest.raises(ValueError, match="closed"):
        ask("coder", "Add page numbers.")


def test_local_permission_uses_output_owner_and_normalized_operation_not_exact_request_wording():
    order = {"input": {"assigned_agent": "reviewer", "task_kind": "work", "parent_task_id": "lead",
                        "goal": "Check the expedition plan.", "acceptance": []}}
    proposal = {"decision": "direct", "operation": "number_headings", "single_local_edit": True}
    natural = "手册里的小标题能不能按出现先后逐个加上序号？"
    assert not can_edit(order, natural, proposal)
    order["work_order"] = {"capability": "author", "extra_tools": ["files.write", "artifacts.export"]}
    assert can_edit(order, natural, proposal)
    assert can_edit(order, "Would you put a number in front of each subheading?", proposal)
    assert not can_edit(order, "请给标题加编号，同时去掉不确定的数据。", proposal)
    assert not can_edit(order, natural, {**proposal, "single_local_edit": False})


def test_heading_change_requires_actual_revised_body():
    from types import SimpleNamespace
    task = {"input": {"task_id": "author", "goal": "Prepare instructions inline.", "acceptance": []},
            "member_changes": [{"content": "Number the headings.", "operation": "number_headings"}]}
    engine = SimpleNamespace(state={"artifacts": {}})
    def check(body):
        return check_member_submission(engine, task, {"summary": body, "artifact_refs": []})
    assert check("All sections now have numbers.")
    assert check("# Doors\nKeep the exit clear.")
    assert not check("# 1. Doors\nKeep the exit clear.")


def test_a_newer_public_clarification_rejects_queued_superseded_member_change(tmp_path):
    sessions, req = active_group(tmp_path)
    result = private_chat.ask_private(sessions, "team", "coder", "p", "Please update this.",
        run_id="edition", work_order=req["task_id"], work_change="Number the headings.")
    assert result["change"]["status"] == "QUEUED"
    sessions.reply("team", req["request_id"], answer="Use the new edition instead.")
    sessions.resume("team")
    state = sessions.engine.snapshot("edition")
    assert [e["data"]["decision"] for e in state["events"] if e["type"] == "member_change_decision"] == ["stale"]
    assert not state["tasks"][req["task_id"]].get("member_changes")


def test_blocked_dependent_reports_the_amendment_once_and_leader_can_replan(tmp_path):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("layout"), "offline", source_mode="local_only")
    ask = {"kind": "ask_human", "payload": {"question_type": "clarification", "question": "Which edition?", "options": []}}
    fail = {"kind": "fail", "payload": {"error_code": "DEPENDENCY_FAILED", "message": "Master copy unavailable.",
                                       "recoverable": False}}
    plan = {"kind": "plan", "payload": {"items": [
        {"local_key": "original", "proposed_agent": "researcher", "goal": "Inspect the original.", "acceptance": []},
        {"local_key": "notes", "proposed_agent": "coder", "goal": "Prepare orientation notes inline.",
         "acceptance": [], "depends_on": [{"local_key": "original"}]}],
        "wait_for": [{"local_key": "notes"}], "updates": []}}
    options = {"scripts": {"coordinator": [plan, ask], "researcher": [ask, fail], "coder": [ask]}}
    first = sessions.post("layout", "Prepare visitor guidance.", run_id="visits", options=options)
    request, = first["pending_requests"]
    writer = next(t["task_id"] for t in first["tasks"] if t["slot"] == "coder")
    private_chat.ask_private(sessions, "layout", "coder", "p", "Please adjust the document if produced.",
        run_id="visits", work_order=writer, work_change="Number the headings.")
    sessions.resume("layout")
    sessions.reply("layout", request["request_id"], answer="Autumn.")
    result = sessions.resume("layout")
    state = sessions.engine.snapshot("visits")
    root = state["tasks"][state["root_task_id"]]
    returns = [o for o in root["observations"] if o["type"] == "child"]
    assert len(returns) == 2 and {o["payload"]["task_id"] for o in returns} == set(root["children"])
    report, = [json.loads(m["content"]) for m in result["messages"] if m["provenance"] == "member-change-report"]
    assert (report["work_order"], report["status"], report["submitted_files"], report["blocker"]) == (
        writer, "BLOCKED", [], "DEPENDENCY_FAILED")
    assert result["pending_requests"][0]["task_id"] == state["root_task_id"] and state["status"] != "DONE"
    runtime = sessions.engine._for_run("visits")
    runtime.state = state
    # A pre-fix durable snapshot may still contain the supplementary notice without a child ID.
    root["observations"].append({"type": "child", "status": "error", "payload": report})
    proposed = {"target_agent": "coder", "goal": "Identify which copy is missing.", "acceptance": [],
                "input_refs": [], "existing_child_task_id": None}
    assert runtime._unchanged_failed_assignments(root, "delegate", proposed) == []
