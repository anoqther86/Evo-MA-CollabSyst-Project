from copy import deepcopy
import json
import time

import pytest

from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.fakes import FakeToolGateway
from evo_ma.runtime.store import RunBusyError, StateStore, atomic_json


def action(kind, payload):
    return {"kind": kind, "payload": payload}


def answer():
    return action("submit", {"result_type": "answer", "summary": "MOCK complete",
                              "artifact_refs": [], "evidence_event_ids": []})


def clarification_case():
    return {"mode": "mock", "goal": "Choose a format", "scripts": {"coordinator": [
        action("ask_human", {"question_type": "clarification", "question": "Which format?", "options": ["md", "txt"]}),
        answer(),
    ]}}


def test_restart_preserves_identity_time_budget_and_one_reply(tmp_path):
    runtime = Dispatcher(tmp_path)
    initial = runtime.create_run(clarification_case(), "restart")
    waiting = runtime.advance("restart")
    assert waiting["status"] == "WAITING_HUMAN"
    request_id = waiting["pending_requests"][0]["request_id"]
    state_before_reply = runtime.store.load("restart")
    with pytest.raises(ValueError):
        runtime.enqueue_reply("restart", request_id, answer="md", scope_id="private:wrong")
    runtime.enqueue_reply("restart", request_id, answer="md")
    runtime.enqueue_reply("restart", request_id, answer="txt")  # queued twice; only one is consumed as an answer
    assert runtime.store.load("restart") == state_before_reply
    resumed = Dispatcher(tmp_path)
    status = resumed.advance("restart")
    state = resumed.store.load("restart")
    assert status["status"] == "DONE"
    assert state["started_at"] == initial["started_at"]
    assert state["deadline_epoch"] == initial["deadline_epoch"]
    assert list(state["tasks"]) == list(initial["tasks"])
    assert state["tasks"][state["root_task_id"]]["step_seq"] == 3
    assert len([e for e in state["events"] if e["type"] == "human_reply"]) == 1
    assert len([e for e in state["events"] if e["type"] == "inbox_rejected"]) == 1
    assert status["execution_time_s"] >= 0
    with pytest.raises(ValueError):
        resumed.enqueue_reply("restart", request_id, answer="again")


def test_deadline_includes_human_wait_and_cannot_be_reset(tmp_path, monkeypatch):
    runtime = Dispatcher(tmp_path)
    runtime.create_run(clarification_case(), "expiry")
    waiting = runtime.advance("expiry")
    original = runtime.store.load("expiry")
    monkeypatch.setattr("evo_ma.runtime.dispatcher.time.time", lambda: original["deadline_epoch"] + 5)
    with pytest.raises(ValueError, match="expired"):
        runtime.enqueue_reply("expiry", waiting["pending_requests"][0]["request_id"], answer="late")
    assert Dispatcher(tmp_path).advance("expiry")["status"] == "TIMED_OUT"
    state = runtime.store.load("expiry")
    assert state["execution_time_s"] == original["budget"]["timeout_s"] + 5
    assert all(t["status"] == "TIMED_OUT" for t in state["tasks"].values())
    assert all(r["status"] == "TIMED_OUT" for r in state["requests"].values())
    assert runtime.status("expiry")["pending_requests"] == []


class SimulatedProcessDeath(BaseException):
    pass


def test_unknown_tool_outcome_is_not_replayed(tmp_path):
    class CrashAfterSideEffect(FakeToolGateway):
        def execute(self, request):
            super().execute(request)
            raise SimulatedProcessDeath()
    tool = CrashAfterSideEffect()
    runtime = Dispatcher(tmp_path, tools=tool)
    runtime.create_run({"goal": "Mock echo", "scripts": {"coordinator": [
        action("tool", {"tool_name": "mock.echo", "arguments": {"text": "once"}}), answer()]}}, "uncertain")
    with pytest.raises(SimulatedProcessDeath):
        runtime.advance("uncertain")
    interrupted = runtime.store.load("uncertain")
    request_id = next(iter(interrupted["requests"]))
    assert interrupted["requests"][request_id]["status"] == "RUNNING"
    assert len(tool.calls) == 1
    fresh_tool = FakeToolGateway()
    resumed = Dispatcher(tmp_path, tools=fresh_tool)
    assert resumed.advance("uncertain")["status"] == "BLOCKED"
    assert not fresh_tool.calls
    assert resumed.store.load("uncertain")["requests"][request_id]["status"] == "UNKNOWN"


def test_recorded_tool_receipt_survives_restart(tmp_path):
    runtime = Dispatcher(tmp_path)
    runtime.create_run({"goal": "Echo then ask", "scripts": {"coordinator": [
        action("tool", {"tool_name": "mock.echo", "arguments": {}}),
        clarification_case()["scripts"]["coordinator"][0], answer()]}}, "receipt")
    waiting = runtime.advance("receipt")
    state = runtime.store.load("receipt")
    tool_id = next(k for k, v in state["requests"].items() if v["type"] == "tool")
    receipt = deepcopy(state["requests"][tool_id])
    runtime.enqueue_reply("receipt", waiting["pending_requests"][0]["request_id"], answer="md")
    tools = FakeToolGateway()
    resumed = Dispatcher(tmp_path, tools=tools)
    assert resumed.advance("receipt")["status"] == "DONE"
    assert not tools.calls
    assert resumed.store.load("receipt")["requests"][tool_id] == receipt


def test_failed_tool_does_not_leave_pending_pointer(tmp_path):
    class BrokenGateway:
        def execute(self, request):
            raise OSError("mock infrastructure failure")
    runtime = Dispatcher(tmp_path, tools=BrokenGateway())
    runtime.create_run({"goal": "Tool failure feedback", "scripts": {"coordinator": [
        action("tool", {"tool_name": "mock.echo", "arguments": {}}), answer()]}}, "tool-error")
    runtime.advance("tool-error")
    state = runtime.store.load("tool-error")
    root = state["tasks"][state["root_task_id"]]
    assert root["pending_request_id"] is None
    assert next(iter(state["requests"].values()))["status"] == "FAILED"
    assert any(o["payload"].get("code") == "TOOL_ERROR" for o in root["observations"])


def test_atomic_replace_failure_leaves_previous_snapshot(tmp_path, monkeypatch):
    target = tmp_path / "state.json"
    atomic_json(target, {"revision": 1})
    def fail_replace(*args):
        raise OSError("simulated replace failure")
    monkeypatch.setattr("evo_ma.runtime.store.os.replace", fail_replace)
    with pytest.raises(OSError):
        atomic_json(target, {"revision": 2})
    assert json.loads(target.read_text()) == {"revision": 1}
    assert not list(tmp_path.glob(".snapshot-*"))


def test_exclusive_run_lock_and_no_stale_file_deletion(tmp_path):
    first, second = StateStore(tmp_path), StateStore(tmp_path)
    with first.lock("locked"):
        with pytest.raises(RunBusyError):
            with second.lock("locked"):
                pass
    with second.lock("locked"):
        assert (tmp_path / "runs/locked/dispatcher.lock").exists()


def test_audit_gap_does_not_erase_tasks(tmp_path):
    runtime = Dispatcher(tmp_path)
    runtime.create_run(clarification_case(), "audit")
    runtime.advance("audit")
    before = runtime.store.load("audit")
    (runtime.store.run_dir("audit") / "events.jsonl").write_text("{broken\n")
    result = Dispatcher(tmp_path).advance("audit")
    after = runtime.store.load("audit")
    assert result["audit_gaps"] == 1
    assert after["tasks"] == before["tasks"]
    assert after["started_at"] == before["started_at"]
    assert len(after["events"]) > len(before["events"])
    projection = [json.loads(line) for line in (runtime.store.run_dir("audit") / "events.jsonl").read_text().splitlines()]
    assert projection == after["events"]
    assert Dispatcher(tmp_path).advance("audit")["audit_gaps"] == 1


def test_terminal_audit_repair_does_not_rerun_task(tmp_path):
    runtime = Dispatcher(tmp_path)
    runtime.create_run({"goal": "Complete mock"}, "terminal-audit")
    runtime.advance("terminal-audit")
    before = runtime.store.load("terminal-audit")
    (runtime.store.run_dir("terminal-audit") / "events.jsonl").unlink()
    assert Dispatcher(tmp_path).advance("terminal-audit")["audit_gaps"] == 1
    after = runtime.store.load("terminal-audit")
    assert before["tasks"] == after["tasks"]
    assert before["finished_at"] == after["finished_at"]
    assert before["execution_time_s"] == after["execution_time_s"]


@pytest.mark.parametrize("name", ["../other", "/tmp/other", ".", "a/../../b", "x..y"])
def test_run_ids_cannot_escape_data_root(tmp_path, name):
    with pytest.raises(ValueError):
        Dispatcher(tmp_path).create_run({"goal": "x"}, name)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, True])
def test_invalid_budget_rejected(tmp_path, value):
    with pytest.raises(ValueError):
        Dispatcher(tmp_path).create_run({"goal": "x", "budget": {"timeout_s": value}}, "budget")


def test_step_budget_bounds_repeated_calls(tmp_path):
    runtime = Dispatcher(tmp_path)
    runtime.create_run({"goal": "Bounded steps", "budget": {"max_steps": 3}, "scripts": {"coordinator": [
        action("tool", {"tool_name": "mock.echo", "arguments": {}})] * 6}}, "steps")
    assert runtime.advance("steps")["status"] == "FAILED"
    state = runtime.store.load("steps")
    root = state["tasks"][state["root_task_id"]]
    assert root["step_seq"] == 3
    assert root["error"] == "BUDGET_EXCEEDED"


def test_inherited_external_tracing_is_disabled(tmp_path, monkeypatch):
    import socket
    def forbid_connection(*args, **kwargs):
        pytest.fail("Mock runtime attempted a network connection")
    monkeypatch.setattr(socket.socket, "connect", forbid_connection)
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    runtime = Dispatcher(tmp_path)
    runtime.create_run({"goal": "Offline mock"}, "offline")
    assert runtime.advance("offline")["status"] == "DONE"
