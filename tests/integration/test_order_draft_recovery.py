"""Exercise missing commissioned drafts through the same persisted scheduler as Team Chat."""
from hashlib import sha256
from pathlib import Path
import time

import pytest

from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import recognize_roster, read_roster
from evo_ma.runtime.store import atomic_json


DOC = "exhibit/card.md"
TEXT = "At noon the east door opens."
PLAN = {"orders":[
    {"id":"make","actor_id":"quill","capability":"produce","goal":"Design the visitor card.",
     "acceptance":["Use the supplied hours."],"outputs":[DOC],"depends_on":[],
     "tools":["files.read","files.write","artifacts.export"]},
    {"id":"check","actor_id":"reed","capability":"review","goal":"Verify the visitor card.",
     "acceptance":["Hours match the request."],"outputs":[],"depends_on":["make"],"tools":["files.read"]}],
    "deliverables":[DOC]}
SUBMIT = {"kind":"submit","files":[{"name":DOC,"text":TEXT}],"summary":"Visitor card."}
REVIEW = {"kind":"review","verdict":"pass","items":[{"name":DOC,"sha256":sha256(TEXT.encode()).hexdigest(),
           "verdict":"pass","reason":"Correct door and time."}]}
FINAL = {"decision":"deliver","name":"","reason":"The visitor card is signed off."}


@pytest.fixture
def team(tmp_path):
    current = NativeTeam(Settings(tmp_path), "gallery")
    roster = read_roster(Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room")
    current.create(recognize_roster(roster), ["Prepare the exhibit card."], 1, 600, "offline", "local_only", 1, 1)
    return current


def tool(name, **arguments):
    return {"kind":"tool","tool":name,"arguments":{"path":DOC,**arguments}}


@pytest.mark.parametrize("attempt", ["artifacts.export","files.read"])
def test_unwritten_requested_output_reaches_same_author_then_actual_release(team, attempt):
    # Even the correct filename in the actor's previous unrelated work is not an input.
    old = team.space(read(team.path)).publish("quill",DOC,"Unrelated earlier draft.",grants=PLAN["orders"][0]["tools"])
    result = team.start(script=[PLAN,tool(attempt),SUBMIT,REVIEW,FINAL])
    failed, = [e for e in result["events"] if e["event"] == "workspace_file_unavailable"]
    assert (failed["actor"],failed["order"],failed["tool"],failed["path"],failed["outcome"]) == (
        "quill","make",attempt,DOC,"retry")
    assert "submit" in failed["reason"]
    submitted, = result["delivery"]["files"]
    assert result["status"] == "AWAITING_HUMAN"
    assert submitted["version"] == old["version"]+1 and team.archived_file(submitted)["text"] == TEXT


def test_no_new_work_ends_with_specific_actor_path_and_next_action(team):
    result = team.start(script=[PLAN,tool("files.read"),tool("artifacts.export"),tool("files.read"),SUBMIT])
    assert result["status"] == "BLOCKED" and result["staged_files"] == []
    assert all(value in result["error"] for value in ["quill","make",DOC,"files.write"])
    assert [e["outcome"] for e in result["events"] if e["event"] == "workspace_file_unavailable"] == ["retry","create_output"]
    assert team.resume()["status"] == "BLOCKED"
    assert read(team.path)["runs"][0]["script"] == [SUBMIT]


def test_repeated_unwritten_file_is_created_without_a_requester_retry(team):
    result = team.start(script=[PLAN,tool("files.read"),tool("artifacts.export"),tool("files.write",text=TEXT),
                                tool("artifacts.export"),SUBMIT,REVIEW,FINAL])
    assert result["status"] == "AWAITING_HUMAN", result.get("error")
    assert team.archived_file(result["delivery"]["files"][0])["text"] == TEXT


def test_existing_input_remains_readable_and_subsequent_local_edit_is_current(team):
    result = team.start(materials={DOC:"Supplied version."},script=[
        PLAN,tool("files.read"),tool("artifacts.export"),tool("files.write",text=TEXT),tool("files.read"),
        tool("artifacts.export"),SUBMIT,REVIEW,FINAL])
    assert result["status"] == "AWAITING_HUMAN"
    obs = read(team.path)["runs"][0]["orders"][0]["observations"]
    assert [o["result"]["text"] for o in obs if o["tool"]=="files.read"] == ["Supplied version.",TEXT]
    assert [o["result"]["ok"] for o in obs if o["tool"]=="artifacts.export"] == [False,True]
    exported, = [e["ref"] for e in result["events"] if e["event"]=="workspace_file_exported"]
    assert exported == result["delivery"]["files"][0]


@pytest.mark.parametrize("late", [False,True])
def test_explicit_resume_of_old_stopped_member_keeps_deadline_and_progress(team, late):
    team.start(script=[PLAN,{"kind":"ask","question":"Do you have a primary record?"}])
    state=read(team.path)
    run=state["runs"][0]
    run.pop("question")
    run.update(status="BLOCKED",error="No bounded regular file with this name exists in the actor workspace.",
               script=[SUBMIT,REVIEW,FINAL])
    run["events"][-1]={"event":"member_action","action":"tool","order":"make","actor":"quill","opened":[]}
    if late:
        run["deadline"] = time.time()-1
    atomic_json(team.path,state)
    result=team.resume()
    assert result["status"] == ("TIMED_OUT" if late else "AWAITING_HUMAN")
    assert len([e for e in result["events"] if e["event"]=="leader_issued_plan"]) == 1
    saved=read(team.path)["runs"][0]
    assert saved["deadline"] == run["deadline"]
    if late:
        assert saved["script"] == [SUBMIT,REVIEW,FINAL]
