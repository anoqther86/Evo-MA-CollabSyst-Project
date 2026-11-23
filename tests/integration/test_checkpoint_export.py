import hashlib
import time

import pytest

from evo_ma.config import Settings
from evo_ma.contracts import AgentContext
from evo_ma.integration import checkpoint_export, team_clock
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from test_coordinator_recovery import plan
from test_team_gateway import call, task


def test_historic_notice_write_is_recoverable_by_requester_as_unsigned_exact_bytes(tmp_path,monkeypatch):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("museum"),"offline",task_count=2,session_seconds=900)
    name, text = "timetable.txt", "Opening times\nThursday 10:00–13:00\n"
    steps = plan("notice",goal="Write timetable.txt for visitors.",acceptance=["Export timetable.txt."])
    steps["payload"]["customer_products"] = [{"requested_item":"visitor timetable","filename":name,"owner":"coder","sources":[]}]
    def at_write(s, _):
        return any((r.get("result") or {}).get("data",{}).get("path") == name for r in s["requests"].values())
    monkeypatch.setattr(team_clock,"requester_checkpoint_due",at_write)
    write = {"kind":"tool","payload":{"tool_name":"files.write","arguments":{"path":name,"content":text}}}
    status = sessions.post("museum","Prepare the requested timetable.",options={"scripts":{"coordinator":[steps],"coder":[write]}})
    assert status["status"] == "BLOCKED", status
    doc, = status["current_result"]["documents"]
    ref = doc["ref"]
    assert doc["review_verdict"] == "unverified" and ref["sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert sessions.artifact("museum",ref["artifact_id"],ref["version"])["files"] == {name:text}
    s = sessions.engine.store.load(status["run_id"])
    proof = s["checkpoint_export"]
    assert proof["ref"] == ref
    assert s["requests"][proof["export_id"]]["result"]["artifact_refs"] == [ref]
    assert s["requests"][proof["write_id"]]["result"]["data"]["sha256"] == ref["sha256"]
    assert not s["tasks"][proof["task_id"]]["artifact_refs"]

    author = s["tasks"][proof["task_id"]]
    author["status"] = "READY"
    assert checkpoint_export.written_candidate(s,[author]) is None  # already exposed
    s["artifacts"] = {}
    assert checkpoint_export.written_candidate(s,[author])[-1] == proof["write_id"]
    journal = s["requests"][proof["write_id"]]
    journal["scope_id"] = "group:elsewhere"
    assert checkpoint_export.written_candidate(s,[author]) is None
    journal["scope_id"] = author["input"]["scope_id"]
    s["tasks"][s["root_task_id"]]["customer_products"][0]["owner"] = "reviewer"
    assert checkpoint_export.written_candidate(s,[author]) is None


@pytest.mark.parametrize("problem", ["hash", "requirement", "expired"])
def test_gateway_declines_changed_or_late_checkpoint_before_exposing_version(tmp_path,problem):
    gateway = PhaseToolGateway(tmp_path)
    member = task()
    ctx = AgentContext()
    gateway.bind_task(member, context=ctx)
    write = call(gateway,member,"files.write",{"path":"timetable.txt","content":"Thursday 10am"})
    assert write.ok
    args = {"paths":["timetable.txt"],"expected_write_sha256":write.data["sha256"],
            "expected_requirements":write.data["requirements_fingerprint"],"checkpoint_deadline":time.time()+4}
    if problem == "hash":
        args["expected_write_sha256"] = "0"*64
    elif problem == "requirement":
        args["expected_requirements"] = "0"*64
    else:
        args["checkpoint_deadline"] = time.time()-1
    refused = call(gateway,member,"artifacts.export",args)
    assert not refused.ok and not refused.artifact_refs
    assert not list((gateway.root/"versions").glob("*.json"))
