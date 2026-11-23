from pathlib import Path

import pytest

from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import read_roster, recognize_roster
from evo_ma.runtime.store import atomic_json


@pytest.fixture
def versioned(tmp_path):
    team = NativeTeam(Settings(tmp_path), "feedback-bases")
    roster = recognize_roster(read_roster(Path(__file__).resolve().parents[2]/"fixtures/dev/reading_room"))
    team.create(roster, [], 2, 300, "offline", "local_only", 3, 8)
    team.start(goal="Draft the label",script=[{"question":"Which title?"}])
    state = read(team.path)
    space = team.space(state)
    grants = ["files.write","artifacts.export"]
    first = space.publish("quill","label.txt","Approved input inherited from task one",grants=grants)
    old = state["runs"][0]
    old.update(status="SIGNED", staged_files=[first], delivery={"files":[first],"status":"SIGNED"})
    atomic_json(team.path,state)
    t2 = team.start(goal="Revise the label",script=[{"question":"Which length?"}])
    state = read(team.path)
    run = state["runs"][-1]
    refs = [space.publish("quill","label.txt",body,grants=grants) for body in
            ["First current-task version", "Second current-task version"]]
    run["staged_files"] = refs[:1]
    run["events"].append({"event":"workspace_file_exported","ref":refs[1],"actor":"quill","order":"write"})
    atomic_json(team.path,state)
    return team,t2["run_id"],first,refs


def selector(ref):
    return f"{ref['artifact_id']}@{ref['version']}"


@pytest.mark.parametrize("method", ["update","compose"])
@pytest.mark.parametrize("version", [0,1], ids=["submitted","exported"])
def test_leader_reopens_exact_version_through_another_update(versioned,method,version,monkeypatch):
    team,rid,_,refs = versioned
    base = refs[version]
    if method == "update":
        team.update(rid,"Shorten the heading.", base_ref=selector(base))
    else:
        opened = team.compose(rid,"begin",base_ref=selector(base))
        assert opened["feedback_draft"]["base"] == base
        team.compose(rid,"submit",opened["feedback_draft"]["id"],"Shorten the heading.")
    got = []
    space = team.space(read(team.path))
    open_files = space.open_files
    def observe(actor, inputs, *, grants):
        output = open_files(actor,inputs,grants=grants)
        got.append([(r["name"],r["sha256"],r["text"]) for r in output])
        return output
    monkeypatch.setattr(space,"open_files",observe)
    monkeypatch.setattr(team,"decision",lambda *args, **kwargs:lambda *args:{"question":"Another detail?"})
    text = space.inspect(base)["text"]
    for followup in (None,"Also print in blue."):
        if followup:
            team.update(rid,followup)
        state = team.resume()
        assert state["status"] == "WAITING_HUMAN"
        assert got[-1] == [("label.txt",base["sha256"],text)]
        assert any(e.get("base") == base for e in state["events"])


def test_invalid_or_another_tasks_base_and_stale_draft_are_rejected(versioned):
    team,rid,first,refs = versioned
    for invalid in ("bogus@9",selector(first)):
        with pytest.raises(ValueError):
            team.update(rid,"Move it.",base_ref=invalid)
        with pytest.raises(ValueError):
            team.compose(rid,"begin",base_ref=invalid)
    current = team.compose(rid,"begin",base_ref=selector(refs[0]))["feedback_draft"]
    with pytest.raises(ValueError):
        team.compose(rid,"begin",base_ref=selector(refs[1]))
    team.compose(rid,"cancel",current["id"])
    newer = team.compose(rid,"begin",base_ref=selector(refs[1]))["feedback_draft"]
    with pytest.raises(ValueError):
        team.compose(rid,"submit",current["id"],"Change the wrong version.")
    assert team.pending_instructions(read(team.path)["runs"][-1]) == []
    assert team.compose(rid,"begin")["feedback_draft"] == newer
