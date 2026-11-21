"""Independent search receipts reach the parent as counts only, before a verified handoff."""
from copy import deepcopy
import json

import pytest

from evo_ma.config import Settings
from evo_ma.contracts import ToolResult
from evo_ma.integration import engine
from evo_ma.integration.child_progress import add_child_progress
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


class SearchFixture:
    def execute(self, request):
        data = {"tool_name": request.tool_name}
        if request.tool_name == "search.query":
            data.update(query="restricted search", sources=[{"url": "https://example.invalid/private-page"}],
                        body_fetched=False)
        else:
            data.update(body_fetched=True, url="https://example.invalid/private-page", text="restricted page text")
        return ToolResult(request_id=request.request_id, ok=True, data=data)


def test_interrupted_research_notifies_parent_without_releasing_search_material(tmp_path, monkeypatch):
    def gateway(directory, **kwargs):
        return PhaseToolGateway(directory, search=SearchFixture(), **{**kwargs, "network": True})
    monkeypatch.setattr(engine, "PhaseToolGateway", gateway)
    sessions = Sessions(tmp_path, engine.TeamEngine(Settings(data_dir=tmp_path)))
    sessions.create(build_scenario("signs"), "offline")
    options = {"scripts": {
        "coordinator": [
            {"kind": "delegate", "payload": {"target_agent": "researcher", "goal": "Check two sign notices.",
                "reason": "Check the dates.", "acceptance": ["Hand back a verified note."], "input_refs": []}},
            {"kind": "ask_human", "payload": {"question_type": "clarification", "question": "Can you supply the notice?",
                "options": []}}],
        "researcher": [
            {"kind": "tool", "payload": {"tool_name": "search.query", "arguments": {"query": "restricted search"}}},
            {"kind": "tool", "payload": {"tool_name": "search.fetch", "arguments": {"source_id": "fixture"}}},
            {"kind": "fail", "payload": {"error_code": "TIMEOUT", "message": "Brief unavailable.", "recoverable": False}}],
    }}
    assert sessions.post("signs", "Summarize the updated notices.", run_id="notices", options=options)["status"] == "WAITING_HUMAN"
    snapshot = sessions.engine.snapshot("notices")
    parent = snapshot["tasks"][snapshot["root_task_id"]]
    observation, = [o for o in parent["observations"] if o["type"] == "child"]
    activity = observation["payload"]["child_search_activity"]
    assert activity == {"completed_queries": 1, "reads_with_body": 1, "formal_delivery": False}
    parent_data = json.dumps(parent["observations"])
    assert all(secret not in parent_data for secret in ("private-page", "restricted search", "restricted page text"))
    data = deepcopy(snapshot)
    child_obs = {k: v for k, v in observation["payload"].items() if k != "child_search_activity"}
    data["events"] = [e for e in data["events"] if e["type"] != "tool_receipt"]
    assert add_child_progress(data, parent, "child", "error", child_obs) == child_obs


@pytest.mark.parametrize("case", ["different_scope", "different_parent", "fake_request", "no_body", "no_delivery_state"])
def test_unbound_or_incomplete_activity_does_not_become_evidence(case):
    parent = {"input": {"scope_id": "group:room", "task_id": "parent"}}
    child = {"input": {"scope_id": "group:room", "parent_task_id": "parent"}, "status": "TIMED_OUT"}
    request = {"request_id": "r", "type": "tool", "status": "DONE", "task_id": "child", "scope_id": "group:room",
               "payload": {"tool_name": "search.fetch"}, "result": {"request_id": "r", "ok": True, "data": {
                   "tool_name": "search.fetch", "body_fetched": True, "text": "restricted"}}}
    event = {"type": "tool_receipt", "task_id": "child", "scope_id": "group:room", "data": {"request_id": "r", "ok": True}}
    state = {"tasks": {"child": child}, "events": [event], "requests": {"r": request}}
    if case == "different_scope":
        child["input"]["scope_id"] = "private:coder:room"
    elif case == "different_parent":
        child["input"]["parent_task_id"] = "other"
    elif case == "fake_request":
        request["result"]["request_id"] = "other"
    elif case == "no_body":
        request["result"]["data"]["text"] = "  "
    elif case == "no_delivery_state":
        child["status"] = "DONE"
    payload = {"task_id": "child", "status": "TIMED_OUT"}
    assert add_child_progress(state, parent, "child", "error", payload) == payload
