"""A scene leader can own one product between two other members' orders."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from evo_ma.agents.base import ScriptedAgent
from evo_ma.agents.coordinator import CoordinatorAgent
from evo_ma.config import Settings
from evo_ma.contracts import AgentContext, RoleExecutionRequest
from evo_ma.integration.coordinator import ModelCoordinator
from evo_ma.integration.engine import TeamDispatcher, TeamEngine
from evo_ma.integration import engine, requirement_sheet
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.integration.team import TeamBackend, build_team_registry
from evo_ma.providers import MockModelClient
from test_coordinator_recovery import SUBMIT, plan
from test_team_gateway import task as assigned_task


def tool(name, **arguments):
    return {"kind": "tool", "payload": {"tool_name": name, "arguments": arguments}}


def product(filename, text):
    submit = deepcopy(SUBMIT)
    submit["payload"]["artifact_refs"] = "$LAST_EXPORT_ARTIFACTS"
    return [tool("files.write", path=filename, content=text), tool("artifacts.export", paths=[filename]), submit]


def test_owner_document_is_authored_by_the_same_scene_leader(tmp_path):
    scene = build_scenario("exhibition")
    actor = next(row for row in scene["actors"] if row["slot"] == "coordinator")
    task = assigned_task("coordinator", scope=scene["scope_id"]).model_copy(update={"parent_task_id": "group-goal"})
    context = AgentContext(scenario={**scene, **actor, "work_order":{"capability":"author", "extra_tools":[]}})

    class Decide(MockModelClient):
        def generate_json(self, messages, schema, budget):
            assert actor["instructions"] in messages[0]["content"] and actor["actor_id"] in messages[0]["content"]
            assert messages[1]["content"]["task"]["assigned_agent"] == "coordinator"
            return super().generate_json(messages, schema, budget)

    registry = build_team_registry(ModelCoordinator(), actors=scene["actors"], source_mode="local_only")
    worker = TeamBackend(registry, Decide([product("decision.md", "Use Hall B.")[0]]),
                         PhaseToolGateway(tmp_path), mode="mock")
    result = worker.run_role(RoleExecutionRequest(execution_id="choice", step_seq=1, revision=0,
                                                   task=task, context=context))
    assert result.ok and result.implementation == "ModelCoordinator" and result.reply.kind == "tool"


@pytest.mark.parametrize("try_redelegating", [False, True])
@pytest.mark.parametrize("capability", ["author", "primary", None])
def test_evidence_to_scene_leader_to_publisher(tmp_path, monkeypatch, try_redelegating, capability):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("exhibition"), "offline")
    graph = plan("record", role="researcher", goal="Record the temperature reading.")
    graph["payload"]["items"][0]["work_order"] = {"capability":"author", "extra_tools":[]}
    graph["payload"]["items"].extend([
        {"local_key":"decision", "proposed_agent":"coordinator", "goal":"Select the display location.",
         "acceptance":["Deliver a signed choice."], "depends_on":[{"local_key":"record"}],
         "work_order":{"capability":"author","extra_tools":[]}},
        {"local_key":"notify", "proposed_agent":"coder", "goal":"Issue the label for the selected hall.",
         "acceptance":["Deliver the public label."], "depends_on":[{"local_key":"decision"}]},
    ])
    graph["payload"]["wait_for"] = [{"local_key":"notify"}]
    decision_item = graph["payload"]["items"][1]
    if capability is None:
        decision_item.pop("work_order")
    else:
        decision_item["work_order"]["capability"] = capability

    class Contribution(ScriptedAgent):
        def step(self, task, context, services):
            if context.phase == "work":
                assert task.parent_task_id and len(task.inputs) == 1
                assert context.scenario["actor_id"] == "desk_lead"
            return super().step(task, context, services)

    steps = [tool("files.read", artifact_ref="$FIRST_INPUT"), *product("decision.md", "Use Hall B.")]
    if try_redelegating:
        steps = [plan("nested", goal="Take over the decision.")]
    leaf = Contribution("coordinator", steps)
    original = CoordinatorAgent.step
    def step(actor, task, context, services):
        if task.parent_task_id:
            return leaf.step(task, context, services)
        return original(actor, task, context, services)
    monkeypatch.setattr(CoordinatorAgent, "step", step)
    sessions.post("exhibition", "Choose a hall and prepare its public label.", run_id="display", options={
        "scripts":{"coordinator":[graph, SUBMIT], "researcher":product("record.txt", "Hall B: 18 C"),
                   "coder":[tool("files.read", artifact_ref="$FIRST_INPUT"), *product("label.txt", "Hall B")]}})
    state = sessions.engine.snapshot("display")
    record, decision, notice = [state["tasks"][k] for k in state["tasks"][state["root_task_id"]]["children"]]
    assert record["status"] == "DONE", (record["error"], record["observations"])
    assert decision["input"]["inputs"] == record["artifact_refs"]
    assert decision["work_order"] == {"capability":"author","extra_tools":[]}
    assert not decision["children"]
    if try_redelegating:
        assert decision["status"] == "FAILED" and not notice["artifact_refs"]
        return
    assert record["status"] == decision["status"] == notice["status"] == "DONE"
    assert notice["input"]["inputs"] == decision["artifact_refs"] and len(notice["input"]["inputs"]) == 1
    decision_ref, = decision["artifact_refs"]
    manifest = state["artifacts"][f"{decision_ref['artifact_id']}:{decision_ref['version']}"]
    assert manifest["owner_agent"] == "coordinator" and manifest["source_task_id"] == decision["input"]["task_id"]


def test_implicit_contribution_after_requester_clarifies_the_fund_decision(tmp_path, monkeypatch):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("fund-review"), "offline", source_mode="local_only")
    ask = {"kind":"ask_human","payload":{"question_type":"clarification",
           "question":"Which investment horizon should guide the simulation?", "options":[]}}
    order = plan("decision",role="coordinator",goal="Decide the simulated portfolio allocation.",
                 acceptance=["Explain the allocation and the assumed horizon."])
    original = CoordinatorAgent.step
    def author(actor, task, ctx, services):
        if task.parent_task_id:
            assert "Use a five-year horizon." in task.acceptance
            return ScriptedAgent("coordinator",product("allocation.md","Assume five years and retain a cash reserve.")).step(task,ctx,services)
        return original(actor,task,ctx,services)
    monkeypatch.setattr(CoordinatorAgent,"step",author)
    final = deepcopy(SUBMIT)
    final["payload"]["artifact_refs"] = "$OBSERVATION_ARTIFACTS"
    response = sessions.post("fund-review","Prepare a simulated portfolio.",run_id="allocation",
        options={"scripts":{"coordinator":[ask,order,final]}})
    sessions.reply("fund-review",response["pending_requests"][0]["request_id"],run_id="allocation",answer="Use a five-year horizon.")
    result = sessions.resume("fund-review")
    assert result["status"] == "DONE", result["tasks"]
    root, decision = result["tasks"]
    assert decision["work_order"] == {"capability":"author","extra_tools":[]}
    assert root["artifact_refs"] == decision["artifact_refs"] and len(root["artifact_refs"]) == 1


def test_implicit_order_rejects_empty_or_superseded_criteria_and_preserves_tool_limits():
    scope = "group:technical"
    sheet = requirement_sheet.new_sheet("Plan a release.", ["Use a public endpoint."])
    requirement_sheet.edit(sheet,"restrict","Replace R2 with Use the internal endpoint.")
    bound = SimpleNamespace(state={"scenario":{"scope_id":scope},"root_task_id":"lead","requirement_sheet":sheet})
    context = {"input":{"task_id":"lead","assigned_agent":"coordinator","scope_id":scope}}
    items = plan("local",role="coordinator",goal="Write the release choice.",acceptance=[])["payload"]
    with pytest.raises(ValueError,match="acceptance criterion"):
        TeamDispatcher._bind_leader_contributions(bound,context,items)
    item = items["items"][0]
    item["acceptance"] = ["Use a public endpoint."]
    with pytest.raises(ValueError,match="withdrawn"):
        TeamDispatcher._bind_leader_contributions(bound,context,items)
    item["acceptance"] = ["Use the internal endpoint."]
    item["work_order"] = {"capability":"primary","extra_tools":["search.fetch"]}
    TeamDispatcher._bind_leader_contributions(bound,context,items)
    assert item["work_order"] == {"capability":"primary","extra_tools":["search.fetch"]}
    item.pop("work_order")
    for private in ("private:coordinator:requester", "standalone"):
        context["input"]["scope_id"] = private
        TeamDispatcher._bind_leader_contributions(bound,context,items)
        assert "work_order" not in item


def test_model_driven_planner_dispatches_implicit_contribution_after_a_real_requester_reply(tmp_path,monkeypatch):
    def ask(question):
        return {"kind":"ask_human","payload":{"question_type":"clarification","question":question,"options":[]}}
    graph = plan("access-policy",role="coordinator",goal="Choose and explain the preservation policy.",
                 acceptance=["State the selected policy and its effect on access."])
    client = MockModelClient([ask("Which access constraints are mandatory?"),graph,
                              ask("Does the new policy take effect immediately or next term?")])
    monkeypatch.setattr(engine,"TrustedModelClient",lambda *args:client)
    sessions = Sessions(tmp_path,TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("collections"),"live",source_mode="local_only")
    first = sessions.post("collections","Prepare a preservation policy for the collection.",run_id="policy")
    sessions.reply("collections",first["pending_requests"][0]["request_id"],run_id="policy",answer="Keep visitor access available.")
    result = sessions.resume("collections")
    snapshot = sessions.engine.snapshot("policy")
    child_id, = snapshot["tasks"][snapshot["root_task_id"]]["children"]
    child = snapshot["tasks"][child_id]
    assert result["status"] == "WAITING_HUMAN" and child["status"] == "WAITING_HUMAN"
    assert child["work_order"] == {"capability":"author","extra_tools":[]}
    assert "Keep visitor access available." in child["input"]["acceptance"]
    assert not any(event["type"] == "invalid_reply" for event in snapshot["events"])


def test_replacing_finished_work_requires_new_order_without_losing_history(tmp_path):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("exhibition"), "offline")
    stale = {"kind":"plan","payload":{"items":[], "updates":[{"task_id":"$LAST_CHILD_TASK_ID",
             "goal":"Modify the earlier inspection."}],"wait_for":[]}}
    sessions.post("exhibition", "Check both cabinets.", run_id="inspection", options={"scripts":{
        "coordinator":[plan("first", goal="Inspect the blue cabinet."), stale,
                       plan("second", goal="Inspect the green cabinet."), SUBMIT], "coder":[SUBMIT]}})
    state = sessions.engine.snapshot("inspection")
    root = state["tasks"][state["root_task_id"]]
    assert root["status"] == "DONE" and len(root["children"]) == 2
    assert state["tasks"][root["children"][0]]["input"]["goal"] == "Inspect the blue cabinet."
    assert any(o["payload"].get("code") == "OPEN_NEW_ASSIGNMENT" for o in root["observations"])
