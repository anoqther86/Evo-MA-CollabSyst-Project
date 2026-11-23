"""A rejected dispatch may guide the leader's next plan, but cannot create a delivery."""
import json
from pathlib import Path
from types import SimpleNamespace

from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import read_roster, recognize_roster
from evo_ma.runtime.store import atomic_json


def test_two_bad_plans_then_repair_review_and_signature(tmp_path):
    packet = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    team = NativeTeam(Settings(tmp_path), "entrance")
    team.create(recognize_roster(read_roster(packet)), [], 1, 600, "offline", "local_only", 2, 2)
    state = read(team.path)
    state["mode"] = "live"
    atomic_json(team.path, state)
    name = "entrance.txt"
    write = {"id":"write", "actor_id":"quill", "capability":"produce", "goal":"Give entry directions.",
             "tools":["files.write","artifacts.export"], "outputs":[name], "depends_on":[],
             "acceptance":["State the entrance."]}
    check = {"id":"inspect", "actor_id":"reed", "capability":"review", "goal":"Verify entry directions.",
             "tools":["files.read"], "outputs":[], "depends_on":["write"], "acceptance":["Compare directions."]}
    plans = [
        {"deliverables":[name], "orders":[write, {**write, "id":"rewrite"}]},
        {"deliverables":[name, "internal.txt"], "orders":[write, check]},
        {"deliverables":[name], "orders":[write, check]},
    ]
    decisions = []

    def model(messages, schema, budget):
        title = schema["title"]
        decisions.append(title)
        if title == "WorkPlan":
            if len(plans) < 3:
                correction = messages[-1]["content"]
                previous = json.dumps(correction["previous_order_structure"])
                if len(plans) == 2:
                    assert "rewrite" in previous and "write" in previous and name in correction["validation_feedback"]
                else:
                    assert "internal.txt" in previous and "internal.txt" in correction["validation_feedback"]
            result = plans.pop(0)
        elif title == "ClassroomWorkAction":
            request = json.loads(messages[-1]["content"])
            if request["leader_order"]["id"] == "write":
                result = {"kind":"submit", "summary":"Ready for checking.", "files":[{"name":name,"text":"Use the east door."}]}
            else:
                result = {"kind":"review", "verdict":"pass", "items":[
                    {**ref, "reason":"The east door is named.", "verdict":"pass"} for ref in request["review_targets"]]}
        else:
            assert title == "LeaderAcceptance"
            result = {"decision":"deliver", "name":"", "reason":"The checked directions are ready."}
        return SimpleNamespace(ok=True, content=result)

    team._client = SimpleNamespace(generate_json=model)
    blocked = team.start(goal="Write the entrance directions and verify them.")
    assert blocked["status"] == "BLOCKED" and not blocked["orders"] and not blocked["staged_files"]
    offer = team.resume()
    assert offer["status"] == "AWAITING_HUMAN", offer.get("error")
    assert decisions == ["WorkPlan"] * 3 + ["ClassroomWorkAction"] * 2 + ["LeaderAcceptance"]
    reviewed = offer["reviews"][0]["ref"]
    assert offer["delivery"]["files"] == [reviewed] and team.archived_file(reviewed)["text"] == "Use the east door."
    assert team.review_delivery(offer["run_id"], offer["delivery"]["delivery_id"], "approve")["status"] == "SIGNED"
