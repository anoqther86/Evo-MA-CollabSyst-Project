"""Evidence available to a leader can differ from an individual work order."""
import json

import pytest

from evo_ma.integration import native_work


@pytest.mark.parametrize(("lookup_tools", "expected"), [
    ([], {"can_search_public_web":False, "can_open_public_urls":False}),
    (["search.fetch"], {"can_search_public_web":False, "can_open_public_urls":True}),
    (["search.query", "search.fetch"], {"can_search_public_web":True, "can_open_public_urls":True}),
])
def test_planning_receives_actual_lookup_access_and_requester_text(lookup_tools, expected):
    actor = {"actor_id":"chair", "instructions":"Coordinate the monitoring team."}
    goal = "Write the spill incident notice using the measured volume."
    reply = "Choose the format. The operator's 9am log recorded 18 litres."

    def decide(messages, schema):
        packet = json.loads(messages[-1]["content"])
        assert packet["source_access"] == expected
        assert packet["requester_task"] == goal and packet["requester_updates"] == reply
        assert packet["supplied_files"] == []
        return {"question":"Which tank identifier should accompany the log entry?"}

    plan = native_work.plan(decide, actor=actor, roster=[actor], goal=goal, tools=lookup_tools, feedback=reply)
    assert plan["orders"] == [] and plan["question"]


def test_producer_uses_its_own_grants_and_can_use_pasted_source_without_attachment():
    actor = {"actor_id":"clerk", "instructions":"Prepare notices for the spill response team."}
    goal = "Write a notice about the spill."
    order = {"id":"notice", "actor_id":"clerk", "capability":"produce", "goal":goal,
             "tools":["files.write","artifacts.export"], "depends_on":[], "outputs":["notice.txt"],
             "acceptance":["State the measured volume and identify the operator's log."]}
    reply = "Operator log Q-14, 9am: the spill measured 18 litres."

    def decide(messages, schema):
        packet = json.loads(messages[-1]["content"])
        assert packet["source_access"] == {"can_search_public_web":False, "can_open_public_urls":False}
        assert packet["opened_files"] == [] and packet["requester_task"] == goal
        if reply not in packet["current_feedback"]:
            return {"kind":"ask", "question":"Please paste the operator's measurement and log identifier."}
        return {"kind":"submit", "summary":"Notice for the response team.",
                "files":[{"name":"notice.txt","text":reply}]}

    kwargs = dict(actor=actor, order=order, goal=goal)
    assert native_work.perform(decide, **kwargs, feedback="You may decide the format.")["kind"] == "ask"
    produced = native_work.perform(decide, **kwargs, feedback=reply)
    assert produced["files"] == [{"name":"notice.txt", "text":reply}]
