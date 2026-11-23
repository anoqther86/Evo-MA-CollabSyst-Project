from copy import deepcopy
from types import SimpleNamespace

import pytest

from evo_ma.integration.native_team import ModelDecisionError, NativeTeam
from evo_ma.integration.public_files import public_name


def ref(version):
    # A later author edit reverted to identical bytes. The accepted edition still matters.
    return {"name":"roster.md","artifact_id":"native-abc","owner":"producer",
            "version":version,"size":5,"sha256":"a" * 64}


def vote(order,actor,edition,verdict="pass"):
    return {"order_id":order, "actor_id":actor, "ref":edition, "verdict":verdict,
            "reason":"Inspected the exact edition.", "correction":""}


def package():
    current = ref(3)
    orders = [{"id":"write","actor_id":"producer","outputs":["roster.md"],"files":[current],"capability":"produce"},
              {"id":"facts","actor_id":"inspector","outputs":[],"files":[],"capability":"review","depends_on":["write"]},
              {"id":"use","actor_id":"usability","outputs":[],"files":[],"capability":"review","depends_on":["write"]}]
    return {"deliverables":["roster.md"],"orders":orders,"goal":"A readable roster","requirements":["List the names."],
            "events":[],"run_id":"test","revision_count":1,
            "reviews":[vote("facts","inspector",ref(1)),vote("facts","inspector",current,"revise"),
                       vote("facts","inspector",current),vote("use","usability",current)]}


def host(response, packets, reworks):
    def decide(messages,schema):
        packets.append(messages[-1]["content"])
        return response
    return SimpleNamespace(
        actor=lambda s,i:{"actor_id":i,"instructions":"Lead the team."},
        space=lambda s:SimpleNamespace(open_files=lambda actor,refs,grants:[{**r,"text":"Names"} for r in refs]),
        _workspace_call=lambda run,fn,*args,**kwargs:fn(*args,**kwargs),
        decision=lambda s,r:decide, _updates=lambda s,r:False,
        _rework=lambda s,r,names:reworks.extend(names))


def test_leader_receives_latest_exact_votes_from_every_assigned_reviewer():
    run, packets = package(), []
    NativeTeam._release(host({"decision":"deliver","name":"","reason":"Both current checks passed."},packets,[]),
                        {"leader_id":"chief","mode":"live","receipts":{}},run)
    assert [r["verdict"] for r in packets[0]["reviews"]] == ["pass","pass"]
    assert packets[0]["current_editions"]["roster.md"] == public_name("roster.md",ref(3))["target_selector"]
    assert run["delivery"]["files"] == [ref(3)]


@pytest.mark.parametrize("bad", [vote("use","usability",ref(1)),vote("use","other",ref(3)),
                                 vote("use","usability",ref(3),"revise")])
def test_older_equal_bytes_another_actor_or_latest_refusal_cannot_clear_the_package(bad):
    run = package()
    run["reviews"][-1] = deepcopy(bad)
    with pytest.raises(ValueError,match="roster.md v3: use"):
        NativeTeam._release(None,{},run)


def test_final_leader_cannot_send_current_author_back_for_an_old_edition():
    run, repairs, packets = package(),[],[]
    response = {"decision":"revise","name":"roster.md","reason":"The final row lacks a contact.",
                "target_ref":public_name("roster.md",ref(1))["target_selector"]}
    leader = host(response,packets,repairs)
    state = {"leader_id":"chief","mode":"live"}
    with pytest.raises(ModelDecisionError,match="submitted edition"):
        NativeTeam._release(leader,state,run)
    assert not repairs and not run["events"]
    response["target_ref"] = packets[0]["current_editions"]["roster.md"]
    NativeTeam._release(leader,state,run)
    assert repairs == ["roster.md"]
