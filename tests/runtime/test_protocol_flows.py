"""Persisted collaboration and approval invariants, using only fixed mock roles."""

import json

import pytest

from evo_ma.agents.base import ScriptedAgent
from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.registry import AgentRegistry


def submission(result_type="code", *, artifacts=None, evidence=None):
    return {"kind": "submit", "payload": {
        "result_type": result_type,
        "summary": "Mock protocol handoff; no real tool or model executed.",
        "artifact_refs": artifacts or [], "evidence_event_ids": evidence or [],
    }}


def delegation(goal="Verify this public excerpt", existing=None):
    payload = {"target_agent": "researcher", "goal": goal, "input_refs": [],
               "acceptance": ["Return a labelled mock reply"], "reason": "Need the other role's expertise"}
    if existing is not None:
        payload["existing_child_task_id"] = existing
    return {"kind": "delegate", "payload": payload}


class RecordingAgent:
    def __init__(self, agent):
        self.agent = agent
        self.calls = []

    def step(self, task, context, services):
        self.calls.append({"task": task.model_dump(mode="json"),
                           "context": context.model_dump(mode="json")})
        return self.agent.step(task, context, services)


def registry_with(**agents):
    registry = AgentRegistry()
    for role, agent in agents.items():
        registry.register(role, agent)
    return registry


def saved(dispatcher, run_id):
    # Read the durable ledger, not the dispatcher's potentially stale object graph.
    return dispatcher.store.load(run_id)


def children(state):
    return [record for record in state["tasks"].values()
            if record["input"]["parent_task_id"] is not None]


def test_worker_decline_then_reoffer_preserves_logical_child_and_invitation_history(tmp_path):
    researcher = RecordingAgent(ScriptedAgent("researcher", [submission("research")], offer_reply=[
        {"kind": "decline", "payload": {"reason": "Need a more specific goal",
                                             "counterproposal": {"goal": "Verify version 2 only"}}},
        {"kind": "accept", "payload": {"reason": "Revised goal is clear"}},
    ]))
    registry = registry_with(
        coder=ScriptedAgent("coder", [delegation("Verify an unspecified version"),
                                      delegation("Verify version 2 only", "$LAST_CHILD_TASK_ID"),
                                      submission()]),
        researcher=researcher,
    )
    dispatcher = Dispatcher(tmp_path, registry=registry)
    dispatcher.create_run({"goal": "Exercise mock negotiation", "assigned_agent": "coder"}, "reoffer")
    dispatcher.advance("reoffer")
    state = saved(dispatcher, "reoffer")
    assert state["status"] == "DONE"
    assert state["grading"] == "ungraded"
    assert len(state["tasks"]) == 2
    child, = children(state)
    child_id = child["input"]["task_id"]
    assert child["invitation_round"] == 2
    assert child["revision"] == 1
    assert child["input"]["goal"] == "Verify version 2 only"
    assert child["accepted"] and child["status"] == "DONE"
    assert {call["task"]["task_id"] for call in researcher.calls} == {child_id}
    assert [call["task"]["goal"] for call in researcher.calls if call["context"]["phase"] == "offer"] == [
        "Verify an unspecified version", "Verify version 2 only",
    ]
    invitations = [request for request in state["requests"].values() if request["type"] == "child"]
    assert len(invitations) == 2
    assert {request["child_task_id"] for request in invitations} == {child_id}
    assert invitations[0]["status"] == "DECLINED"
    assert invitations[1]["status"] == "DONE"
    parent = state["tasks"][state["root_task_id"]]
    assert any(item["status"] == "declined" for item in parent["observations"])
    assert any(event["type"] == "task_reoffered" and event["task_id"] == child_id for event in state["events"])


def private_waiting_run(tmp_path, run_id):
    private_marker = "PRIVATE-ORIGINAL-CONVERSATION-MARKER"
    researcher = RecordingAgent(ScriptedAgent("researcher", [submission("research")]))
    registry = registry_with(
        coder=ScriptedAgent("coder", [delegation(), submission()]),
        researcher=researcher,
    )
    dispatcher = Dispatcher(tmp_path, registry=registry)
    dispatcher.create_run({"goal": private_marker, "assigned_agent": "coder"}, run_id,
                          scope_id="private:coder", participants=["human", "coder"])
    view = dispatcher.advance(run_id)
    assert view["status"] == "WAITING_HUMAN"
    state = saved(dispatcher, run_id)
    assert len(state["tasks"]) == 1  # No other role is invited before sharing is approved.
    assert researcher.calls == []
    request = next(request for request in state["requests"].values() if request["type"] == "human")
    action = state["actions"][request["payload"]["action_ref"]]["action"]
    assert action["recipient"] == "researcher"
    assert action["details"]["delegate"]["goal"] == "Verify this public excerpt"
    assert private_marker not in json.dumps(action)
    return dispatcher, registry, researcher, request, action, private_marker


def test_private_share_denial_never_registers_a_child_or_grants_another_role(tmp_path):
    dispatcher, registry, researcher, request, action, _ = private_waiting_run(tmp_path, "deny-share")
    dispatcher.enqueue_reply("deny-share", request["request_id"], decision="deny")
    # Human entry only writes the inbox. The control ledger changes on resume.
    assert saved(dispatcher, "deny-share")["requests"][request["request_id"]]["status"] == "PENDING"
    Dispatcher(tmp_path, registry=registry).advance("deny-share")
    state = saved(dispatcher, "deny-share")
    assert state["actions"][action["action_ref"]]["status"] == "DENIED"
    assert state["requests"][request["request_id"]]["status"] == "ANSWERED"
    assert len(state["tasks"]) == 1
    assert state["scopes"] == {"private:coder": ["human", "coder"]}
    assert not state["artifacts"]
    assert researcher.calls == []
    parent = state["tasks"][state["root_task_id"]]
    assert any(item["type"] == "human" and item["status"] == "denied" for item in parent["observations"])


def test_wrong_share_hash_is_rejected_without_mutating_state_or_enqueuing_reply(tmp_path):
    dispatcher, _, researcher, request, _, _ = private_waiting_run(tmp_path, "bad-hash")
    before = saved(dispatcher, "bad-hash")
    with pytest.raises(ValueError, match="hash"):
        dispatcher.enqueue_reply("bad-hash", request["request_id"], decision="approve", action_hash="0" * 64)
    assert saved(dispatcher, "bad-hash") == before
    assert not list(dispatcher.store.inbox_dir("bad-hash").glob("*.json"))
    assert researcher.calls == []


def test_approved_share_only_passes_bound_goal_and_never_original_private_context(tmp_path):
    dispatcher, registry, researcher, request, action, private_marker = private_waiting_run(tmp_path, "allow-share")
    with pytest.raises(ValueError, match="Rehearsal"):
        dispatcher.enqueue_reply("allow-share", request["request_id"], decision="approve",
                                 action_hash=action["action_hash"], provenance="proxy-rehearsal")
    assert not list(dispatcher.store.inbox_dir("allow-share").glob("*.json"))
    dispatcher.enqueue_reply("allow-share", request["request_id"], decision="approve", action_hash=action["action_hash"])
    Dispatcher(tmp_path, registry=registry).advance("allow-share")
    state = saved(dispatcher, "allow-share")
    child, = children(state)
    share_scope = child["input"]["scope_id"]
    assert share_scope.startswith("share:")
    assert state["scopes"][share_scope] == ["human", "coder", "researcher"]
    assert state["scopes"]["private:coder"] == ["human", "coder"]
    assert state["actions"][action["action_ref"]]["status"] == "APPROVED"
    assert child["input"]["goal"] == action["details"]["delegate"]["goal"]
    assert child["input"]["parent_task_id"] == state["root_task_id"]
    assert child["status"] == "DONE"
    assert researcher.calls
    assert private_marker not in json.dumps(researcher.calls)
    assert all(call["context"]["messages"] == [] for call in researcher.calls)
    assert all(call["context"]["memories"] == [] for call in researcher.calls)
    assert any(message["content"] == private_marker for message in state["messages"])
    # The parent receives the authorised child's result by the original request.
    child_request = state["requests"][child["parent_request_id"]]
    assert child_request["status"] == "DONE"
    parent = state["tasks"][state["root_task_id"]]
    assert any(observation["request_id"] == child_request["request_id"]
               and observation["payload"].get("task_id") == child["input"]["task_id"]
               for observation in parent["observations"])


def test_share_resume_uses_hash_bound_contents_not_a_stale_continuation_copy(tmp_path):
    dispatcher, registry, researcher, request, action, _ = private_waiting_run(tmp_path, "bound-share")
    state = saved(dispatcher, "bound-share")
    # Simulate stale auxiliary bookkeeping while leaving the approved record intact.
    state["requests"][request["request_id"]]["continuation"] = delegation("UNAPPROVED-CONTENT")["payload"]
    dispatcher.store.save(state)
    dispatcher.enqueue_reply("bound-share", request["request_id"], decision="approve", action_hash=action["action_hash"])
    Dispatcher(tmp_path, registry=registry).advance("bound-share")
    child, = children(saved(dispatcher, "bound-share"))
    assert child["input"]["goal"] == "Verify this public excerpt"
    assert "UNAPPROVED-CONTENT" not in json.dumps(researcher.calls)


def test_cyclic_plan_is_rejected_atomically_without_registered_orphan_tasks(tmp_path):
    cycle = {"kind": "plan", "payload": {
        "items": [
            {"local_key": "a", "proposed_agent": "researcher", "goal": "a", "depends_on": [{"local_key": "b"}]},
            {"local_key": "b", "proposed_agent": "coder", "goal": "b", "depends_on": [{"local_key": "a"}]},
        ], "updates": [], "wait_for": [{"local_key": "a"}, {"local_key": "b"}],
    }}
    dispatcher = Dispatcher(tmp_path, registry=registry_with(coordinator=ScriptedAgent("coordinator", [cycle])))
    dispatcher.create_run({"goal": "Cycle fixture"}, "cycle")
    dispatcher.advance("cycle")
    state = saved(dispatcher, "cycle")
    assert state["status"] == "FAILED"
    assert len(state["tasks"]) == 1
    parent = state["tasks"][state["root_task_id"]]
    assert parent["children"] == []
    assert parent["invalid_replies"] == 2
    assert any("cycle" in event["data"].get("message", "").lower()
               for event in state["events"] if event["type"] == "invalid_reply")
    assert not state["requests"]


def test_plan_cannot_reset_a_previously_accepted_child_task(tmp_path):
    plan = {"kind": "plan", "payload": {
        "items": [{"local_key": "research", "proposed_agent": "researcher", "goal": "Original accepted goal"}],
        "updates": [], "wait_for": [{"local_key": "research"}],
    }}
    reset = {"kind": "plan", "payload": {
        "items": [], "updates": [{"task_id": "$LAST_CHILD_TASK_ID", "goal": "Illegally reset goal"}],
        "wait_for": [{"task_id": "$LAST_CHILD_TASK_ID"}],
    }}
    dispatcher = Dispatcher(tmp_path, registry=registry_with(
        coordinator=ScriptedAgent("coordinator", [plan, reset]),
        researcher=ScriptedAgent("researcher", [submission("research")]),
    ))
    dispatcher.create_run({"goal": "Accepted-task reset fixture"}, "reset-accepted")
    dispatcher.advance("reset-accepted")
    state = saved(dispatcher, "reset-accepted")
    child, = children(state)
    assert child["accepted"] and child["status"] == "DONE"
    assert child["input"]["goal"] == "Original accepted goal"
    assert child["invitation_round"] == 1 and child["revision"] == 0
    assert state["tasks"][state["root_task_id"]]["status"] == "FAILED"
    assert not any(event["type"] == "task_reoffered" for event in state["events"])


@pytest.mark.parametrize("forged", ["artifact", "evidence"])
def test_submission_cannot_invent_artifact_or_evidence_references(tmp_path, forged):
    artifacts = [{"artifact_id": "invented", "version": 1, "sha256": "a" * 64,
                  "media_type": "text/plain"}] if forged == "artifact" else []
    evidence = ["invented-event"] if forged == "evidence" else []
    dispatcher = Dispatcher(tmp_path, registry=registry_with(
        coder=ScriptedAgent("coder", [submission(artifacts=artifacts, evidence=evidence)]),
    ))
    dispatcher.create_run({"goal": "Forged reference fixture", "assigned_agent": "coder"}, forged)
    dispatcher.advance(forged)
    state = saved(dispatcher, forged)
    parent = state["tasks"][state["root_task_id"]]
    assert parent["status"] == "FAILED"
    assert parent["artifact_refs"] == [] and parent["summary"] is None
    assert parent["invalid_replies"] == 2
    assert not state["artifacts"]
    assert state["grading"] == "ungraded"
