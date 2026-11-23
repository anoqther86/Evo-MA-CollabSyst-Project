"""Exercise exact public submissions after an internal return through the actual requester entry points."""
import pytest

from evo_ma.config import Settings
from evo_ma.integration.console_room import Room
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import recognize_roster
from evo_ma.runtime.store import atomic_json
from test_native_team_sequence import ROLE_TEXT, output, review, work


def test_returned_submission_can_be_amended_after_internal_budget_is_spent(tmp_path):
    team = NativeTeam(Settings(tmp_path), "notice")
    actors = [{"actor_id":ident,"name":name,"instructions":role} for ident,(name,role) in ROLE_TEXT.items()]
    team.create(recognize_roster(actors), [], 1, 600, "offline", "local_only", 2, 2)
    name = "route.txt"
    first, second, third = "Walk east.", "Walk east to the gate.", "Walk east to the east gate. Open at noon."
    plan = {"deliverables":[name],"orders":[
        work("write","signpainter","produce","Letter the sign.","Write the route.","Directions are clear.",[name],[]),
        work("check","listener","review","Inspect the sign.","Read the route.","The direction is usable.",[],["write"])]}
    def change(reason):
        return {"decision":"revise","name":name,"reason":reason}
    accept = {"decision":"deliver","name":"","reason":"The revised wayfinding instructions have clearance."}
    status = team.start(goal="Give directions.",script=[
        plan,output(name,first),review(name,first),change("Give the destination."),
        output(name,second),review(name,second),change("Specify the east gate.")])
    assert status["status"] == "BLOCKED"
    state = read(team.path)
    run = state["runs"][-1]
    author = run["orders"][0]
    old, current = run["staged_files"]
    assert author["files"] == [] and author["baseline"] == [current] and current["version"] == 2
    assert run["revision_count"] == 2
    run["script"] = [output(name,third),review(name,third),accept]
    atomic_json(team.path,state)

    def request(ref):
        return team.review_delivery(status["run_id"],status["partial_id"],"revise","Add the opening time.",
                                    f"{ref['artifact_id']}@{ref['version']}")

    with pytest.raises(ValueError,match="superseded"):
        request(old)
    assert read(team.path) == state
    result = request(current)
    assert result["status"] == "AWAITING_HUMAN"
    revised, = result["delivery"]["files"]
    assert revised["version"] == 3 and revised["owner"] == current["owner"]
    final_run = read(team.path)["runs"][-1]
    assert final_run["requester_revision_count"] == 1 and final_run["revision_count"] == 3
    assert "Specify the east gate." in final_run["orders"][0]["feedback"]
    assert final_run["review_revision_requests"][name] == {"base":current,"request":"Add the opening time."}
    assert final_run["reviews"][0]["ref"] == revised
    assert team.review_delivery(status["run_id"],result["delivery"]["delivery_id"],"approve")["status"] == "SIGNED"


def test_stopped_group_console_returns_displayed_submission_using_partial_receipt(tmp_path):
    room = Room(None,"group",downloads=tmp_path,write=lambda _:None)
    ref = {"artifact_id":"entry","version":2,"name":"label.txt","owner":"writer"}
    room.state = {"status":"BLOCKED","run_id":"run","partial_id":"partial","staged_files":[ref],
                  "deliverables":["label.txt"],"human_override_offer":{"delivery_id":"override","files":[ref]}}
    sent = []
    room.work = lambda *args: sent.append(args) or True
    with pytest.raises(ValueError,match="/files"):
        room.command("/revise 1 Add visitor hours.")
    room.inventory_view = room.state.copy()
    room.command("/revise 1 Add visitor hours.")
    assert sent == [("review-delivery","--run-id","run","--delivery-id","partial","--decision","revise",
                     "--target-ref","entry@2","--feedback","Add visitor hours.")]
