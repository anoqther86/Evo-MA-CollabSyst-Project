"""Workflow feedback is tested with fixed review replies, never real scoring."""
from copy import deepcopy

from evo_ma.agents.base import ScriptedAgent
from evo_ma.contracts import AgentReply
from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.registry import default_registry


def submit_code():
    return {"kind": "submit", "payload": {"result_type": "code", "summary": "Mock code revision",
        "artifact_refs": "$OBSERVATION_ARTIFACTS", "evidence_event_ids": []}}


def artifact(text):
    return {"kind": "tool", "payload": {"tool_name": "mock.artifact", "arguments": {"text": text}}}


def review(verdict):
    return {"kind": "submit", "payload": {"result_type": "review", "summary": "Fixed mock review",
        "artifact_refs": [], "evidence_event_ids": [], "reviewed_artifacts": "$INPUTS", "verdict": verdict,
        "issues": [] if verdict == "pass" else [{"criterion": "mock criterion", "location": "mock.py:1",
            "expected": "corrected text", "observed": "first text", "severity": "error", "evidence_event_ids": []}]}}


def case():
    return {"mode": "mock", "goal": "Exercise review revision", "assigned_agent": "coder", "review": True,
            "scripts": {"coder": [artifact("first"), submit_code(), artifact("corrected"), submit_code()],
                        "reviewer": [review("changes_requested"), review("pass")]}}


def test_review_rework_keeps_logical_tasks_and_exact_artifact_set(tmp_path):
    runtime = Dispatcher(tmp_path)
    runtime.create_run(case(), "review-rework")
    status = runtime.advance("review-rework")
    assert status["status"] == "DONE"
    assert status["grading"] == "ungraded"
    state = runtime.store.load("review-rework")
    assert len(state["tasks"]) == 2  # one work task plus one stable review task
    work = state["tasks"][state["root_task_id"]]
    checked = state["tasks"][work["review_task_id"]]
    assert work["revision"] == 1
    assert checked["input"]["inputs"] == work["artifact_refs"]
    assert len(state["artifacts"]) == 2
    hashes = {item["ref"]["sha256"] for item in state["artifacts"].values()}
    assert len(hashes) == 2
    assert work["status"] == checked["status"] == "DONE"
    assert checked["step_seq"] == 3
    assert any(o["type"] == "review" for o in work["observations"])


def test_stale_review_cannot_approve_new_artifacts(tmp_path):
    class StaleReviewer:
        first = None

        def step(self, task, context, services):
            if context.phase == "offer":
                return AgentReply(task_id=task.task_id, kind="accept", payload={})
            if self.first is None:
                self.first = [x.model_dump(mode="json") for x in task.inputs]
                raw = review("changes_requested")
            else:
                raw = review("pass")
            raw = ScriptedAgent._expand(raw, task, context)
            raw["task_id"] = task.task_id
            raw["payload"]["reviewed_artifacts"] = deepcopy(self.first)
            return AgentReply.model_validate(raw)

    registry = default_registry(case()["scripts"])
    registry.register("reviewer", StaleReviewer(), replace=True)
    runtime = Dispatcher(tmp_path, registry=registry)
    runtime.create_run(case(), "stale")
    assert runtime.advance("stale")["status"] == "BLOCKED"
    state = runtime.store.load("stale")
    work = state["tasks"][state["root_task_id"]]
    reviewer = state["tasks"][work["review_task_id"]]
    assert reviewer["status"] == "FAILED"
    assert reviewer["error"] == "INVALID_REPLY"
    assert any("VERSION_CONFLICT" in e["data"].get("message", "") for e in state["events"])


def test_revision_budget_ends_both_tasks(tmp_path):
    spec = case()
    spec["budget"] = {"max_revisions": 1}
    spec["scripts"]["reviewer"] = [review("changes_requested"), review("changes_requested")]
    runtime = Dispatcher(tmp_path)
    runtime.create_run(spec, "review-budget")
    assert runtime.advance("review-budget")["status"] == "FAILED"
    assert all(t["status"] == "FAILED" for t in runtime.store.load("review-budget")["tasks"].values())


def test_parent_failure_cancels_pending_review_and_human_request(tmp_path):
    failure = {"kind": "fail", "payload": {"error_code": "TOOL_ERROR", "message": "mock failure", "recoverable": False}}
    plan = {"kind": "plan", "payload": {"items": [
        {"local_key": "code", "proposed_agent": "coder", "goal": "mock code", "input_refs": [], "acceptance": [], "depends_on": []},
        {"local_key": "research", "proposed_agent": "researcher", "goal": "mock research", "input_refs": [], "acceptance": [], "depends_on": []}],
        "updates": [], "wait_for": [{"local_key": "code"}, {"local_key": "research"}]}}
    spec = {"goal": "Cancel dependent review", "review": True, "scripts": {
        "coordinator": [plan, failure], "coder": [artifact("code"), submit_code()],
        "researcher": [{"kind": "tool", "payload": {"tool_name": "mock.echo", "arguments": {}}}, failure],
        "reviewer": [{"kind": "ask_human", "payload": {"question_type": "clarification", "question": "More evidence?", "options": []}}, review("pass")],
    }}
    runtime = Dispatcher(tmp_path)
    runtime.create_run(spec, "cancel-review")
    assert runtime.advance("cancel-review")["status"] == "FAILED"
    state = runtime.store.load("cancel-review")
    reviewed, = [t for t in state["tasks"].values() if t["input"]["assigned_agent"] == "coder"]
    checker = state["tasks"][reviewed["review_task_id"]]
    assert reviewed["status"] == checker["status"] == "CANCELLED"
    assert all(r["status"] != "PENDING" for r in state["requests"].values())
