import sqlite3
import time
from pathlib import Path

import pytest

from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import recognize_roster, read_roster
from evo_ma.runtime.store import atomic_json


@pytest.fixture
def stopped(tmp_path):
    team = NativeTeam(Settings(tmp_path), "override")
    roster = recognize_roster(read_roster(Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"))
    team.create(roster, ["Commission signs", "Use the previous sign"], 2, 600, "offline", "local_only", 2, 2)
    team.start()
    state = read(team.path)
    space = team.space(state)
    def file(owner,name,body):
        return space.publish(owner,name,body,grants=["files.write","artifacts.export"])
    support = file("lens","notes.md","Internal notes")
    old = file("quill","sign.md","Old text")
    new = file("quill","sign.md","Changed text")
    def order(ident,actor,outputs,files,capability="produce",deps=()):
        return {"id":ident,"actor_id":actor,"capability":capability,"outputs":outputs,
                "files":files,"depends_on":list(deps),"status":"done" if files else "queued"}
    run = state["runs"][0]
    run.update(deliverables=["sign.md","label.md"], staged_files=[support,old,new],
               orders=[order("research","lens",["notes.md"],[support]),order("write","quill",["sign.md"],[new]),
                       order("print","bell",["label.md"],[]), order("verify","reed",[],[],"review",["write"])],
               error="Executable check has no result.")
    run["reviews"] = [{"order_id":"verify","actor_id":"reed","ref":old,"verdict":"pass",
                       "reason":"Old text was checked.","correction":""}]
    run["events"].append({"event":"independent_review","order_id":"verify","actor_id":"reed","ref":new,
                          "verdict":"revise","reason":"Location is unclear.","correction":"Name the entrance."})
    atomic_json(team.path,state)
    return team, old, new


def test_override_is_version_specific_partial_and_carries_disclosed_limitations(stopped):
    team,old,new = stopped
    state = read(team.path)
    offer = team.view(state)["human_override_offer"]
    assert offer["files"] == [new] and offer["missing"] == ["label.md"]
    assert any("Name the entrance." in w for w in offer["warnings"])
    with pytest.raises(ValueError):
        team.review_delivery(offer["run_id"],offer["delivery_id"],"approve")
    signed = team.review_delivery(offer["run_id"],offer["delivery_id"],"accept-current")
    assert signed["status"]=="SIGNED" and signed["reviews"] == state["runs"][0]["reviews"]
    receipt=signed["delivery"]
    assert receipt["acceptance_mode"]=="human_override" and receipt["files"]==[new] and not receipt["late"]
    original = read(team.path)
    assert original["memories"]=={} and original["receipts"][offer["delivery_id"]] == receipt
    again=team.review_delivery(offer["run_id"],offer["delivery_id"],"accept-current")
    assert again["signoff"]==signed["signoff"] and read(team.path)==original
    team.start()
    next_run = read(team.path)["runs"][1]
    assert next_run["prior"] == [new] and next_run["prior_signoff"]["missing"] == ["label.md"]


def test_unsigned_history_can_be_signed_after_deadline_without_replaying_current_task(stopped):
    team,_,new = stopped
    view=team.view(read(team.path))
    team.review_delivery(view["run_id"],view["partial_id"],"continue-unsigned")
    team.start()
    state=read(team.path)
    old,active=state["runs"]
    old["deadline"]=time.time()-1
    atomic_json(team.path,state)
    history=team.view(state,history=True)
    assert "human_override_offer" not in history
    offer=history["runs"][0]["human_override_offer"]
    assert offer["late"] and offer["source_status"]=="CONTINUED_UNSIGNED"
    signed=team.review_delivery(old["run_id"],offer["delivery_id"],"accept-current")
    assert signed["signoff"]["late"] and signed["signoff"]["run_id"]==old["run_id"]
    assert signed["run_id"]==active["run_id"] and signed["status"]=="BLOCKED"
    historical,current=read(team.path)["runs"]
    assert current==active and historical["closed_at"]==old["closed_at"] and historical["signed_at"]>=old["closed_at"]
    assert historical["delivery"]["files"]==[new]
    assert [e["decision"] for e in historical["events"] if e["event"]=="requester_decision"]==["continue-unsigned","accept-current"]


def test_stale_or_corrupted_version_cannot_be_signed(stopped):
    team,_,new=stopped
    state=read(team.path)
    first=team.view(state)["human_override_offer"]
    state["runs"][0]["requirements"].append("Latest instruction")
    atomic_json(team.path,state)
    with pytest.raises(ValueError,match="exact current"):
        team.review_delivery(first["run_id"],first["delivery_id"],"accept-current")
    latest=team.view(state)["human_override_offer"]
    assert latest["delivery_id"]!=first["delivery_id"]
    with sqlite3.connect(team.space(state).db) as db:
        db.execute("UPDATE artifact SET body=? WHERE id=? AND version=?", (b"wrong", new["artifact_id"], new["version"]))
    with pytest.raises(ValueError,match="exact version"):
        team.review_delivery(latest["run_id"],latest["delivery_id"],"accept-current")
    assert read(team.path)==state


def test_no_override_for_materials_private_drafts_or_unsubmitted_replacement(stopped):
    team,_,_=stopped
    state=read(team.path)
    run=state["runs"][0]
    run["orders"][1]["files"]=[]
    assert "human_override_offer" not in team.view(state)
    run["orders"][1]["baseline"]=[run["staged_files"][-1]]
    offer=team.view(state)["human_override_offer"]
    assert len(offer["files"])==1 and any("newer submission was requested" in w for w in offer["warnings"])
    run["orders"][1]["actor_id"]="bell"  # A replan assigned this product to a different author.
    assert "human_override_offer" not in team.view(state)


def test_expired_formal_offer_is_signable_without_changing_deadline(stopped,monkeypatch):
    team,_,new=stopped
    state=read(team.path)
    run=state["runs"][0]
    run.update(status="AWAITING_HUMAN", deadline=time.time()-1,
               deliverables=[new["name"]],delivery={"files":[new],"delivery_id":"formal","status":"AWAITING_HUMAN"})
    state["deadline"]=run["deadline"]
    atomic_json(team.path,state)
    monkeypatch.setattr(team, "space", lambda *_: pytest.fail("An archived signature started a workspace"))
    offer=team.view(state)["human_override_offer"]
    assert offer["late"] and offer["missing"]==[]
    signed=team.review_delivery(run["run_id"],offer["delivery_id"],"accept-current")
    assert signed["signoff"]["late"] and signed["status"]=="SIGNED"
    with pytest.raises(ValueError,match="deadline has expired"):
        team.start()


@pytest.mark.parametrize("historical", [False, True])
def test_pending_requester_update_cannot_reopen_work_during_signing(stopped, historical):
    team, _, _ = stopped
    view = team.view(read(team.path))
    rid = view["run_id"]
    if historical:
        team.review_delivery(rid, view["partial_id"], "continue-unsigned")
        team.start()
    before = read(team.path)
    offer = team.view(before, history=True)["runs"][0]["human_override_offer"]
    if historical:
        # Recovering an older session may reveal an unapplied update on disk.
        atomic_json(team.directory / "updates" / rid / "queued.json",
                    {"id": "queued", "message": "Use the new wording"})
    else:
        team.update(rid, "Use the new wording")
    with pytest.raises(ValueError, match="exact current"):
        team.review_delivery(rid, offer["delivery_id"], "accept-current")
    assert read(team.path) == before
    refreshed = team.view(before, history=True)["runs"][0]["human_override_offer"]
    assert any("Use the new wording" in warning for warning in refreshed["warnings"])
    team.review_delivery(rid, refreshed["delivery_id"], "accept-current")
    after = read(team.path)
    assert after["runs"][0]["delivery"]["warnings"] == refreshed["warnings"]
    assert after["runs"][0]["requirements"] == before["runs"][0]["requirements"]
    if historical:
        assert after["runs"][1] == before["runs"][1]
