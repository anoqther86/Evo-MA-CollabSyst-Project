"""Work orders for advice, evidence files, and independent clearance at issuance."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from evo_ma.config import Settings
from evo_ma.integration.commission_delivery import align_work_orders
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from test_coordinator_recovery import FAIL, plan


def test_preparatory_advice_commission_can_actually_supply_the_named_file(tmp_path):
    team = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    team.create(build_scenario("library"), "offline")
    initial = plan("inspect", role="reviewer",
                   goal="Assess risks in the library condition brief. Return recommendations in your reply.",
                   acceptance=["Deliver: condition_report.md (damage risks and handling precautions)",
                               "State how to store the donated books."])
    team.post("library", "Plan the storage of donated books.", run_id="condition-check",
              options={"scripts":{"coordinator":[initial,FAIL],"reviewer":[FAIL]}})
    state = team.engine.snapshot("condition-check")
    work = next(t for t in state["tasks"].values() if t["input"]["assigned_agent"] == "reviewer")
    assert work["work_order"] == {"capability":"author","extra_tools":["artifacts.export","files.write"]}
    assert "in your reply" not in work["input"]["goal"]
    assert "condition_report.md" in work["input"]["goal"]
    assert "State how to store the donated books." in work["input"]["acceptance"]
    event = next(e for e in state["events"] if e["type"] == "work_order_delivery_aligned")
    assert event["data"]["filenames"] == ["condition_report.md"]


@pytest.fixture
def planner():
    scenario = build_scenario("chart")
    parent = {"input":{"scope_id":scenario["scope_id"],"assigned_agent":"coordinator","task_id":"root"},"children":[]}
    state = {"scenario":scenario,"tasks":{"root":parent},"root_task_id":"root","team_options":{},"artifacts":{}}
    engine = SimpleNamespace(state=state, tools=SimpleNamespace(catalog=lambda role:["files.read"],code_runner=None,search=None),
                             _event=lambda *args, **kwargs:None)
    return engine, parent


@pytest.mark.parametrize("goal", ["Read intake.md, then write the findings to condition_report.md.",
                                  "Use intake.md. Prepare a report and save it as condition_report.md."])
def test_explicit_destination_in_prose_excludes_source_and_retries_are_idempotent(planner, goal):
    engine, parent = planner
    row = {"target_agent":"reviewer", "goal":goal, "acceptance":["Discuss observations in your reply."]}
    assert align_work_orders(engine,parent,"delegate",row) is None
    assert row["work_order"]["capability"] == "author"
    assert row["goal"].endswith("for condition_report.md.")
    after = deepcopy(row)
    assert align_work_orders(engine,parent,"delegate",row) is None
    assert row == after


def test_evaluation_cannot_clear_and_write_the_record_on_one_order(planner):
    engine, parent = planner
    row = {"target_agent":"reviewer","goal":"Independently inspect a final report and issue a verdict. Save it as gate.md.",
           "acceptance":[], "work_order":{"capability":"author","extra_tools":["files.write","artifacts.export"]}}
    assert "per-file verdict" in align_work_orders(engine,parent,"delegate",row)
    row["goal"] = "Transcribe the previously issued verdict into the handover log. Save it as gate.md."
    assert align_work_orders(engine,parent,"delegate",row) is None


def test_reply_work_and_permission_boundaries(planner):
    engine, parent = planner
    row = {"target_agent":"reviewer","goal":"Read map.html and give me the findings in your reply.",
           "acceptance":["Cover both stairwells."]}
    before = deepcopy(row)
    assert align_work_orders(engine,parent,"delegate",row) is None and row == before
    row["acceptance"] = ["Deliver: safety.md"]
    row["goal"] += " No attachments."
    assert "reply-only" in align_work_orders(engine,parent,"delegate",row)
    row["goal"] = before["goal"]
    reviewer = next(a for a in engine.state["scenario"]["actors"] if a["slot"] == "reviewer")
    reviewer["grantable_tools"] = ["files.write"]
    assert "cannot create and export safety.md" in align_work_orders(engine,parent,"delegate",row)
    assert "work_order" not in row


def test_incidental_packaging_of_explicit_inline_advice_does_not_expand_tools(planner):
    engine, parent = planner
    parent["customer_products"] = [{"filename":"permit.txt", "owner":"coder",
                                    "requested_item":"Approved permit", "sources":[]}]
    row = {"target_agent":"reviewer", "work_order":{"capability":"assess","extra_tools":[]},
           "goal":"Read the incident notes and give recommendations in your reply.",
           "acceptance":["Deliver: findings.md (handling recommendations)", "Explain severity."]}
    assert align_work_orders(engine,parent,"delegate",row) is None
    assert row["work_order"] == {"capability":"assess","extra_tools":[]}
    assert row["acceptance"] == ["Return handling recommendations in the reply.", "Explain severity."]


@pytest.mark.parametrize(("goal","is_writer"), [
    ("Prepare a visitor checklist (welcome.md) from the approved hours.csv.",True),
    ("Investigate opening hours and write the findings (welcome.md), using hours.csv as a lead.",False),
    ("Prepare internal observations based on welcome.md and hours.csv.",False),
    ("Read welcome.md and hours.csv and assess their accuracy.",False),
])
def test_named_product_author_uses_its_approved_inputs_with_existing_file_tools(planner,goal,is_writer):
    engine,parent=planner
    engine.tools.catalog=lambda role:["files.read","files.write","artifacts.export"]
    parent["customer_products"]=[{"requested_item":"Visitor checklist","filename":"welcome.md",
                                  "owner":"researcher","sources":["hours.csv"]}]
    row={"target_agent":"researcher","goal":goal,"acceptance":[]}
    assert align_work_orders(engine,parent,"delegate",row) is None
    assert row.get("work_order")==({"capability":"author","extra_tools":[]} if is_writer else None)
    once=deepcopy(row)
    assert align_work_orders(engine,parent,"delegate",row) is None and row==once


@pytest.mark.parametrize(("assignment","observable"), [
    ("Build a shared tool for teams to claim a unique collection item.", "clear conflict"),
    ("Build a shared system in which independent users append tree sightings.", "both simultaneous independent changes persist"),
    ("Prepare a headline and push notification for a water advisory.", "in isolation"),
])
def test_author_and_examiner_get_same_use_check_as_recipient(planner, assignment, observable):
    engine, parent = planner
    parent["input"]["goal"] = assignment
    product = {"requested_item":"Community resource", "filename":"output.md", "owner":"coder", "sources":[],
               "use_check":"Visitors can determine when it is safe to proceed."}
    items = [{"proposed_agent":"coder", "goal":"Prepare the Community resource.", "acceptance":[],
              "work_order":{"capability":"author"}},
             {"proposed_agent":"reviewer", "goal":"Issue a verdict on the Community resource.", "acceptance":[]},
             {"proposed_agent":"researcher", "goal":"Collect background material.", "acceptance":[]}]
    plan = {"items":items, "customer_products":[product]}
    assert align_work_orders(engine,parent,"plan",plan) is None
    assert items[0]["acceptance"] == items[1]["acceptance"]
    assert observable in " ".join(items[0]["acceptance"])
    assert product["use_check"] in " ".join(items[0]["acceptance"])
    assert items[2]["acceptance"] == []
    before = deepcopy(items)
    assert align_work_orders(engine,parent,"plan",plan) is None
    assert items == before
