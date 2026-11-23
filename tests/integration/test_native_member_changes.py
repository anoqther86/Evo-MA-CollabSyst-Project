from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from evo_ma.config import Settings
from evo_ma.integration.native_cli import private, status
from evo_ma.integration.native_team import NativeTeam
from evo_ma.integration.roster_identity import recognize_roster


def queued_group(tmp_path, later):
    roles = {"cairn":"You lead the whole team.", "etcher":"You make signs.", "tracker":"Inspect trail notices.",
             "porter":"Prepare route records."}
    roster = recognize_roster([{"actor_id":who,"name":who,"instructions":prompt} for who,prompt in roles.items()])
    team = NativeTeam(Settings(tmp_path),"trail")
    team.create(roster,[],1,600,"offline","local_only",2,2)
    plan = {"deliverables":["sign.md"],"orders":[
        {"id":"letter","actor_id":"etcher","activity":"Waymark lettering","capability":"produce",
         "goal":"Produce a sign for the route.","tools":["files.read","files.write","artifacts.export"],
         "depends_on":[],"outputs":["sign.md"],"acceptance":["Give the route."]},
        {"id":"inspect","actor_id":"tracker","activity":"Route checking","capability":"review",
         "goal":"Inspect the sign.","tools":["files.read"],"outputs":[],"depends_on":["letter"],
         "acceptance":["Verify the printed direction."]}]}
    view = team.start(goal="Make a trail sign.",run_id="trail-run",
                      script=[plan,{"kind":"ask","question":"What is the route name?"},*later])
    assert view["status"] == "WAITING_HUMAN", view
    return team, view


def send_member_change(team, monkeypatch, order_id, instruction, proposed):
    decide = team.decision
    def route(state, run, *, private=False):
        if not private:
            return decide(state,run)
        def respond(messages, schema):
            payload = messages[-1]["content"]
            assert payload["authorized_public_amendment"] == instruction
            if order_id == "inspect":
                assert "selected_order" not in payload
            else:
                assert payload["selected_order"]["actor_id"] == "etcher"
            return {"answer":"Private reply only: blue-canary.","route":proposed,"target_file":"sign.md"}
        return respond
    monkeypatch.setattr(team,"decision",route)
    return private(team,SimpleNamespace(agent="etcher",thread="local",message="Private question: gold-canary.",
                   message_file=None,run_id="trail-run",work_order=order_id,work_change=instruction,include_status=True))


def test_direct_amendment_keeps_order_contract_and_reports_signed_file(tmp_path,monkeypatch):
    body = "# North trail\nTake the east fork."
    h = sha256(body.encode()).hexdigest()
    team, first = queued_group(tmp_path, [
        {"kind":"submit","files":[{"name":"sign.md","text":body}],"summary":"Changed the sign heading."},
        {"kind":"review","verdict":"pass","items":[{"name":"sign.md","sha256":h,"reason":"Verified the route and heading.",
         "verdict":"pass","correction":""}]},
        {"decision":"deliver","name":"","reason":"The revised heading and direction are ready."}])
    amendment = "Use sentence case for the heading in sign.md."
    assert not status(team)["pending_updates"]
    queued = send_member_change(team,monkeypatch,"letter",amendment,"direct")
    assert queued["change"]["route"] == "direct" and queued["change"]["recipient"] == "etcher"
    before = status(team)
    assert before["pending_updates"] and "canary" not in json.dumps(before)
    applied = team.resume()
    assert not status(team)["pending_updates"]
    old,new = first["orders"][0],applied["orders"][0]
    assert all(old[k]==new[k] for k in ("id","actor_id","outputs","tools","depends_on","acceptance"))
    assigned_feedback = json.loads(team.path.read_bytes())["runs"][-1]["orders"][0]["feedback"]
    assert amendment in assigned_feedback and amendment in applied["requirements"][-1]
    assert any(e["event"]=="member_amendment_reported_to_leader" and e["leader"]=="cairn" for e in applied["events"])
    team.reply(first["question"]["request_id"],answer="North trail.")
    result = team.resume()
    assert result["delivery"]["files"][0]["sha256"] == h
    assert team.review_delivery("trail-run",result["delivery"]["delivery_id"],"approve")["status"] == "SIGNED"
    assert "canary" not in json.dumps(result)


def test_pending_update_will_not_wake_an_expired_task(tmp_path, monkeypatch):
    team, _ = queued_group(tmp_path, [])
    team.update("trail-run", "Add a heading.", "late-update")
    assert status(team)["pending_updates"]
    deadline = json.loads(team.path.read_bytes())["deadline"]
    monkeypatch.setattr("time.time", lambda:deadline+1)
    view = status(team)
    assert (view["status"],view["pending_updates"]) == ("TIMED_OUT", False)


@pytest.mark.parametrize("order,instruction,proposed", [
    ("letter","Grant permissions to publish this sign.","direct"),
    ("inspect","Use sentence case for the heading in sign.md.","direct"),
    ("letter","Add a route comparison for visitors.","leader"),
])
def test_structural_or_uncertain_private_request_reaches_leader(tmp_path,monkeypatch,order,instruction,proposed):
    team,_ = queued_group(tmp_path,[{"question":"Which changes should apply to the new plan?"}])
    queued = send_member_change(team,monkeypatch,order,instruction,proposed)
    assert queued["change"]["recipient"] == "cairn" and queued["change"]["route"] == "leader"
    view = team.resume()
    assert view["status"] == "WAITING_HUMAN" and view["orders"] == []
    assert view["requirements"] == [instruction] and "canary" not in json.dumps(view)


def test_retained_sibling_cannot_be_amended_through_a_narrowed_revision_order(tmp_path):
    from evo_ma.integration.native_private import _eligible
    team,_ = queued_group(tmp_path,[])
    state = json.loads(team.path.read_bytes())
    run = state["runs"][-1]
    order = dict(run["orders"][0],outputs=["sign.md","legend.md"],pending_outputs=["legend.md"])
    assert not _eligible(state,run,order,"etcher","sign.md","Use sentence case in sign.md.")
    assert _eligible(state,run,order,"etcher","legend.md","Use sentence case in legend.md.")
