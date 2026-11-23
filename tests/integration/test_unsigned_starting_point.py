import pytest

from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.integration.starting_point import manifest_for, select_inputs
from test_coordinator_recovery import FAIL, plan
from test_sessions import OFFLINE_POST


def test_explicit_derivative_reads_only_displayed_named_draft_without_acceptance(tmp_path):
    team=Sessions(tmp_path,TeamEngine(Settings(tmp_path)))
    team.create(build_scenario("catalog"),"offline",task_count=2)
    p=plan("label",goal="Produce label.md",acceptance=["Return the exhibit label."])
    p["payload"]["customer_products"]=[{"requested_item":"exhibit label","filename":"label.md","owner":"coder"}]
    def tool(name,args):
        return {"kind":"tool","payload":{"tool_name":name,"arguments":args}}
    author=[tool("files.write",{"path":"label.md","content":"Boat"}),
            tool("artifacts.export",{"paths":["label.md"]}),
            {"kind":"submit","payload":{"result_type":"answer","summary":"Draft ready.",
                "artifact_refs":"$LAST_EXPORT_ARTIFACTS","evidence_event_ids":[]}}]
    first=team.post("catalog","Prepare the exhibit label.",options={"scripts":{"coordinator":[p,FAIL],"coder":author}})
    packet=first["current_result"]; doc,=packet["documents"]
    team.review_delivery("catalog",first["run_id"],packet["delivery_id"],"continue-unsigned")
    state=team._load("catalog")
    for unrelated in ["Plan an unrelated exhibit.", "Extend the weather forecast.", "Do not use the previous label. Start fresh."]:
        assert select_inputs(state,unrelated,team._project_run,team._snapshot)==[]
    second=team.post("catalog","Extend the exhibit label with a second language.",options=OFFLINE_POST)
    draft,=second["imported_artifacts"]
    assert draft=={"ref":doc["ref"],"source_run_id":first["run_id"],"unsigned_starting_point":packet["delivery_id"]}
    assert not team._load("catalog")["runs"][0].get("delivery_decision")
    history=team.engine.snapshot(second["run_id"])
    assert any("unsigned starting versions" in m["content"] for m in history["messages"])
    assert doc["ref"] in history["tasks"][history["root_task_id"]]["input"]["inputs"]
    for altered,room,run in [({**draft,"unsigned_starting_point":"other"},"group:catalog", second["run_id"]),
                             (draft,"group:unrelated",second["run_id"]),(draft,"group:catalog","stale")]:
        with pytest.raises(ValueError):
            manifest_for(team.engine.store,run,altered,room)
