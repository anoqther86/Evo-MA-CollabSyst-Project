"""Evidence available to a leader can differ from an individual work order."""
from hashlib import sha256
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


@pytest.mark.parametrize(("goal", "name", "body"), [
    ("Build a tool that records assignments and allows cancellation.", "schedule.py",
     "assignments = {}\ndef assign(key, task):\n    assignments[key] = task\n"
     "def cancel(key):\n    return assignments.pop(key, None)\n"),
    ("Find the minimum of x squared minus 6x plus 12 over the reals.", "solution.txt",
     "Completing the square gives (x-3)^2 + 3, so the minimum is 3 at x=3."),
    ("Allocate seven sections over three rooms; minimize the largest number in one room.", "allocation.txt",
     "Use 3, 2, 2. The maximum cannot be below 3 since 3 rooms at 2 sections hold only 6."),
])
def test_prompt_only_tasks_can_plan_produce_and_review_without_sources(goal, name, body):
    author = {"actor_id":"maker", "instructions":"Prepare the group's solution."}
    reviewer = {"actor_id":"examiner", "instructions":"Check the proposed solution."}
    produce = {"id":"build", "actor_id":"maker", "capability":"produce", "goal":goal,
               "acceptance":[goal], "tools":["files.write","artifacts.export"], "outputs":[name], "depends_on":[]}
    inspect = {"id":"check", "actor_id":"examiner", "capability":"review", "goal":"Check the result.",
               "acceptance":[goal], "tools":["files.read"], "outputs":[], "depends_on":["build"]}
    def planning(messages, _schema):
        packet = json.loads(messages[-1]["content"])
        assert packet["supplied_files"] == [] and packet["requester_task"] == goal
        assert "A new task can start with its prompt alone" in messages[0]["content"]
        return {"orders":[produce,inspect], "deliverables":[name]}
    plan = native_work.plan(planning, actor=author, roster=[author,reviewer], goal=goal,
                            tools=["files.read","files.write","artifacts.export"])
    def act(messages, _schema):
        packet = json.loads(messages[-1]["content"])
        if packet["leader_order"]["capability"] == "review":
            assert "external reference" in packet["shared_practices"]["verification"]
            return {"kind":"review", "verdict":"pass", "items":[{**packet["review_targets"][0],
                    "verdict":"pass", "reason":"Checked the result against the stated requirements."}]}
        assert packet["opened_files"] == []
        assert "opened_files is empty" in packet["shared_practices"]["artifact production and revision"]
        return {"kind":"submit", "files":[{"name":name, "text":body}], "summary":"Completed."}
    answer = native_work.perform(act, actor=author, order=plan["orders"][0], goal=goal)
    submitted = {**answer["files"][0], "owner":"maker", "sha256":sha256(body.encode()).hexdigest()}
    reviewed = native_work.perform(act, actor=reviewer, order=plan["orders"][1], goal=goal,
                                   inputs=[submitted], review_targets=[submitted])
    assert reviewed["verdict"] == "pass" and plan["question"] == ""


def test_public_evidence_job_can_receive_both_lookup_tools_without_attachments():
    collector = {"actor_id":"curator", "instructions":"Collect the current public conditions."}
    lead = {"actor_id":"chief", "instructions":"Plan and review the work."}
    goal = "Check the public gallery's current opening hours."
    tools = ["files.read","files.write","artifacts.export","search.query","search.fetch"]
    def decide(messages, _schema):
        packet = json.loads(messages[-1]["content"])
        assert packet["source_access"] == {"can_search_public_web":True,"can_open_public_urls":True}
        if "leader_order" not in packet:
            assert "search.query and search.fetch before asking the requester" in messages[0]["content"]
            return {"deliverables":["notice.txt"],"orders":[
                {"id":"find","actor_id":"curator","goal":goal,"capability":"produce","acceptance":[goal],
                 "tools":tools,"outputs":["notice.txt"],"depends_on":[]},
                {"id":"check","actor_id":"chief","goal":"Check the attribution.","capability":"review",
                 "acceptance":[goal],"tools":["files.read"],"outputs":[],"depends_on":["find"]}]}
        assert "with a returned source_id" in messages[0]["content"]
        if not packet["tool_observations"]:
            return {"kind":"tool", "tool":"search.query", "arguments":{"query":"public gallery hours"}}
        ref = packet["tool_observations"][0]["result"]["sources"][0]["source_id"]
        return {"kind":"tool", "tool":"search.fetch", "arguments":{"source_id":ref}}
    plan = native_work.plan(decide, actor=lead, roster=[lead,collector], goal=goal, tools=tools)
    worker_args = dict(actor=collector, order=plan["orders"][0], goal=goal)
    query = native_work.perform(decide, **worker_args)
    assert query["tool"] == "search.query"
    opened = native_work.perform(decide, **worker_args, observations=[
        {"tool":query["tool"], "result":{"ok":True,"sources":[{"source_id":"gallery"}]}}])
    assert opened["tool"] == "search.fetch" and opened["arguments"] == {"source_id":"gallery"}


@pytest.mark.parametrize("need", ["requester","public_evidence","try_ungranted_tool"])
def test_member_distinguishes_team_lookup_from_its_own_grants(need):
    own_tools = ["files.write","artifacts.export"]
    order = {"id":"decide","actor_id":"chair","goal":"Choose a venue.","capability":"produce",
             "acceptance":["Identify a verified accessible entrance."],"tools":own_tools,
             "depends_on":[],"outputs":["directions.txt"]}
    def decide(messages, schema):
        packet = json.loads(messages[-1]["content"])
        assert not packet["source_access"]["can_search_public_web"]
        assert all(packet["team_source_access"].values())
        assert "need" in next(option for option in schema["oneOf"] if option["title"] == "Ask")["required"]
        if need == "try_ungranted_tool":
            return {"kind":"tool","tool":"search.query","arguments":{"query":"entrance"}}
        question = ("What is your preferred venue?" if need == "requester" else
                    "Which public entrance has step-free access?")
        return {"kind":"ask","need":need,"question":question}
    kwargs = dict(actor={"actor_id":"chair","instructions":"Coordinate the visit."}, order=order,
                  goal="Organize a visit.", team_tools=[*own_tools,"search.query","search.fetch"])
    if need == "try_ungranted_tool":
        with pytest.raises(ValueError, match="outside this order"):
            native_work.perform(decide, **kwargs)
    else:
        assert native_work.perform(decide, **kwargs)["need"] == need
