"""The controller attributes a model failure to the exact role execution that made the call."""
import json
import shlex
import sys

import httpx
import pytest

from evo_ma.config import Settings
from evo_ma.contracts import AgentContext, RoleExecutionRequest, TaskInput
from evo_ma.integration import engine
from evo_ma.integration.model import TrustedModelClient
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def _team(tmp_path, monkeypatch, isolated, callback):
    launcher = None
    if isolated:
        launcher = tmp_path / "fixed-role"
        launcher.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable)
                            + ' -I -m evo_ma.role_worker --team-role "$1"\n')
        launcher.chmod(0o700)
    settings = Settings(tmp_path / "data", mode="real", provider="hkgai", model="synthetic",
                        base_url="https://api1.hkgai.net", api_key="fixture", team_role_launcher=launcher)

    def transport(req):
        messages = json.loads(req.content)["messages"]
        decision = callback(json.loads(messages[-1]["content"]), messages[0]["content"])
        if decision is None:
            raise httpx.ReadTimeout("Local synthetic timeout", request=req)
        return httpx.Response(200, json={"model": "synthetic", "choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps(decision)}}]})

    monkeypatch.setattr(engine, "TrustedModelClient", lambda settings, ledger: TrustedModelClient(
        settings, tmp_path / "ledger.json", transport=httpx.MockTransport(transport)))
    team = engine.TeamEngine(settings)
    scenario = build_scenario("packing")
    return team, scenario


def _delegate(goal):
    return {"kind": "delegate", "payload": {"target_agent": "coder", "goal": goal, "input_refs": [],
                                            "reason": "Verify the crate count.", "acceptance": ["Provide the count."]}}


def _answer(summary):
    return {"kind": "submit", "payload": {"result_type": "answer", "summary": summary,
                                          "artifact_refs": [], "evidence_event_ids": []}}


@pytest.mark.parametrize("isolated", [False, True], ids=["in-process", "fixed-worker"])
@pytest.mark.parametrize("second_timeout", [True, False], ids=["transport-failure", "role-reported-failure"])
def test_coder_retry_and_parent_receive_the_actual_call_outcome(tmp_path, monkeypatch, isolated, second_timeout):
    long_goal = "Prepare an itemized crate audit and its count."
    small_goal = "Return the independent count for the first crate only."
    coder_calls, leads = [], []

    def decision(context, system):
        if "candidate" in context:
            assert "three units" in context["candidate"]["summary"]
            assert any("three units" in c["result"] for c in context["outcomes"])
            return {"verdict": "complete", "reason": "The same count was returned by the recovered assignment."}
        task = context["task"]
        if task["assigned_agent"] == "coder":
            coder_calls.append(context)
            if task["goal"] == small_goal:
                return _answer("Crate A contains three units.")
            if len(coder_calls) == 1 or second_timeout:
                return None
            # This came back in a successful model response, even though the
            # text sounds like a provider error and the previous call really timed out.
            return {"kind": "fail", "payload": {"error_code": "MODEL_ERROR", "recoverable": True,
                                                "message": "The model request timed out."}}
        leads.append(context)
        if len(leads) == 1:
            return _delegate(long_goal)
        if len(leads) == 2:
            child_error = next((o["payload"] for o in context["observations"]
                                if o["type"] == "child" and o["status"] == "error"), {})
            expected_source = "model_transport" if second_timeout else "role_report"
            if child_error.get("failure_context", {}).get("source") == expected_source:
                return _delegate(small_goal)
            return {"kind": "fail", "payload": {"error_code": "MODEL_ERROR", "recoverable": False,
                                                "message": "No attributable child failure was visible."}}
        return _answer("The first crate contains three units.")

    team, scenario = _team(tmp_path, monkeypatch, isolated, decision)
    sessions = Sessions(team.settings.data_dir, team)
    sessions.create(scenario, "live")
    assert sessions.post("packing", "Verify the first crate in the packing log.", run_id="count")["status"] == "DONE"
    snapshot = team.snapshot("count")
    root = snapshot["tasks"][snapshot["root_task_id"]]
    failed, recovered = (snapshot["tasks"][key] for key in root["children"])
    assert failed["status"] == "FAILED" and recovered["status"] == "DONE"
    assert [c["task"]["goal"] for c in coder_calls] == [long_goal, long_goal, small_goal]
    retries = [e for e in snapshot["events"] if e["type"] == "model_retry_scheduled"]
    retry, = retries
    observation = coder_calls[1]["observations"][-1]["payload"]
    transport = retry["data"]["failure_context"]
    assert observation["retry_cause"] == "model_request_timeout" and observation["failure_context"] == transport
    assert transport["source"] == "model_transport" and transport["provider"] == "hkgai" and transport["cause"] == "timeout"
    assert transport["error_code"] == "TIMEOUT" and retry["data"]["error_code"] == "MODEL_ERROR"
    caller_execs = [e["data"]["execution_id"] for e in snapshot["events"]
                    if e["type"] == "role_step" and e["task_id"] == failed["input"]["task_id"]]
    assert transport["execution_id"] == caller_execs[-2]
    child = next(o["payload"] for o in leads[1]["observations"] if o["type"] == "child" and o["status"] == "error")
    assert child["failure_context"] == failed["failure_context"]
    if second_timeout:
        assert child["failure_context"] == {**transport, "execution_id": caller_execs[-1]}
    else:
        assert child["failure_context"] == {"source": "role_report", "error_code": "MODEL_ERROR"}


@pytest.mark.parametrize("isolated", [False, True], ids=["in-process", "fixed-worker"])
def test_non_model_offer_clears_the_previous_execution_receipt(tmp_path, monkeypatch, isolated):
    team, scenario = _team(tmp_path, monkeypatch, isolated, lambda context, system: None)
    runtime = team._dispatcher(scenario, "live", {})
    actor = next(row for row in scenario["actors"] if row["slot"] == "coder")
    task = TaskInput(run_id="counts", task_id="unit", assigned_agent="coder", goal="Inspect the unit.",
                     scope_id=scenario["scope_id"])
    for execution, phase in (("failed-step", "work"), ("later-offer", "offer")):
        result = runtime.sandbox.run_role(RoleExecutionRequest(execution_id=execution, mode="real", task=task,
            context=AgentContext(phase=phase, scenario={**scenario, **actor})))
        assert result.ok
        if phase == "work":
            assert result.reply.kind == "fail" and runtime.sandbox.last_model_failure["execution_id"] == execution
        else:
            assert result.reply.kind == "accept" and runtime.sandbox.last_model_failure is None


def test_elapsed_run_deadline_is_distinct_from_a_role_deadline(tmp_path, monkeypatch):
    scenario = build_scenario("interval")
    runtime = engine.TeamDispatcher(tmp_path)
    runtime.mode = "real"
    runtime.state = {"sequence": 0, "events": [], "tasks": {}}
    monkeypatch.setattr(engine.time, "time", lambda: 50.0)
    for deadline, reason, source in (
        (50, "Global deadline includes human waiting", "run_deadline"),
        (99, "TIMEOUT: Role step exceeded its deadline.", "role_step_deadline"),
        (50, "TIMEOUT: Fixed role worker exceeded its deadline.", "run_deadline"),
    ):
        runtime.state["deadline_epoch"] = deadline
        task = {"input": {"task_id": "unit", "scope_id": scenario["scope_id"]}}
        runtime._finish(task, "TIMED_OUT", reason)
        assert task["failure_context"] == {"source": source, "error_code": "TIMEOUT"}
