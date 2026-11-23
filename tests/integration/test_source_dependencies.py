from copy import deepcopy
from hashlib import sha256

import pytest

from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.integration.source_dependencies import _bindings
from test_private_team_sessions import answer, tool


BODY = "Dock B lost power for six minutes. The logger recorded 93 V, below the 110 V warning threshold."


def run(tmp_path, *, inline, response=BODY):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("harbour"), "offline")
    produce = "Collect the pier observations and " + (
        "report the measured voltage in your reply." if inline else "save the measured values to readings.txt.")
    analyze = ("Using the researcher's findings, assess the evidence and recommend precautions." if inline else
               "Using readings.txt, assess the evidence and recommend precautions.")
    collector = "researcher" if inline else "coder"
    plan = {"kind":"plan","payload":{"items":[
        {"local_key":"advice","proposed_agent":"reviewer","goal":analyze,
         "acceptance":["Return precautions and their basis."],"work_order":{"capability":"assess","extra_tools":[]}},
        {"local_key":"measure","proposed_agent":collector,"goal":produce,"acceptance":["Identify the dock."]}],
        "updates":[], "wait_for":[{"local_key":"advice"},{"local_key":"measure"}]}}
    source = ([answer(response)] if inline else [tool("files.write",path="readings.txt",content=BODY),
              tool("artifacts.export",paths=["readings.txt"]),answer("Measured values attached.","$LAST_EXPORT_ARTIFACTS")])
    sessions.post("harbour","Determine the root cause of yesterday's harbour brownout.",run_id="harbour-run",
        options={"scripts":{"coordinator":[plan,answer("Investigation completed.")],collector:source,
                            "reviewer":[tool("files.read",artifact_ref="$FIRST_INPUT"),answer("Inspect the transformer.")]}})
    state = sessions.engine.snapshot("harbour-run")
    by_role = {t["input"]["assigned_agent"]:t for t in state["tasks"].values()}
    return state, by_role[collector], by_role["reviewer"]


@pytest.mark.parametrize("inline",[True,False])
def test_source_available_before_assessment_and_version_opens_in_consumer(tmp_path,inline):
    state, source, advice = run(tmp_path,inline=inline)
    source_id=source["input"]["task_id"]
    assert source["status"] == advice["status"] == "DONE", (source["artifact_refs"],state["artifacts"],
        [o.get("payload",{}).get("error") for o in source["observations"]],advice.get("error"))
    assert advice["dependencies"] == [source_id]
    ref,=advice["input"]["inputs"]
    assert ref["sha256"] == sha256(BODY.encode()).hexdigest()
    assert advice["source_handoffs"][source_id] == [ref]
    event = next(e for e in state["events"] if e["type"]=="source_handoff_received")
    done = next(e for e in state["events"] if e["type"]=="task_terminal" and e["task_id"]==source_id)
    assert done["seq"] < event["seq"]
    assert any(o["payload"].get("data",{}).get("text")==BODY for o in advice["observations"])
    record=state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]
    assert record["owner_agent"] == source["input"]["assigned_agent"] and record["source_task_id"]==source_id
    if inline:
        assert record["artifact_io"]=="dependency_reply" and ref not in source["artifact_refs"]
        with pytest.raises(PermissionError):
            PhaseToolGateway(tmp_path).inspect(ref,"group:other")
    else:
        assert ref in source["artifact_refs"]


@pytest.mark.parametrize("receipt",["The research brief is complete.","Job done."])
def test_status_only_source_receipt_cannot_satisfy_an_assessment(tmp_path,receipt):
    _,source,advice=run(tmp_path,inline=True,response=receipt)
    assert source["status"]=="DONE"
    assert advice["status"]=="BLOCKED" and not advice["input"]["inputs"]
    assert "submitted findings" in advice["error"]


def test_unrelated_supplied_files_and_unrelated_parallel_work(tmp_path):
    state,source,advice=run(tmp_path,inline=False)
    ref=advice["input"]["inputs"][0]
    advice["dependencies"]=[]
    source["status"]="READY"
    assert _bindings(state,advice,[source,advice])=={}
    another={**ref,"artifact_id":"different"}
    state["artifacts"]["different:1"]={"ref":another,"scopes":[advice["input"]["scope_id"]],"filename":"manual.txt"}
    advice["input"]["inputs"]=[another]
    assert _bindings(state,advice,[source,advice])=={source["input"]["task_id"]:["readings.txt"]}
    # A producer depending on the assessor cannot supply that assessor.
    source["dependencies"]=[advice["input"]["task_id"]]
    assert _bindings(state,advice,[source,advice])=={}
    peer=deepcopy(advice)
    peer["input"]["goal"]="Summarize the attached manual."
    assert _bindings(state,peer,[source,peer])=={}
