import json
from pathlib import Path

import pytest
from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam
from evo_ma.integration.roster_identity import recognize_roster, read_roster


@pytest.mark.parametrize("resubmissions", [0,1,2])
def test_revise_both_files_then_pass_exact_versions_to_downstream_without_human(tmp_path, monkeypatch, resubmissions):
    team = NativeTeam(Settings(tmp_path), "market")
    roster = read_roster(Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room")
    team.create(recognize_roster(roster), [], 1, 600, "offline", "local_only", 2, 2)
    latest_calls = []
    actor_ids = [a["actor_id"] for a in roster]

    def order(ident, actor, capability, dependencies, outputs):
        tools = ["files.read"] if capability == "review" else ["files.read","files.write","artifacts.export"]
        return {"id":ident, "actor_id":actor, "capability":capability, "goal":"Prepare a checked opening notice.",
                "acceptance":["Verify location and opening hour."], "outputs":outputs, "tools":tools, "depends_on":dependencies}

    def decide(_, run):
        def generate(messages, schema):
            if schema["title"] == "WorkPlan":
                return {"deliverables":["notice.txt"], "orders":[
                    order("sources", actor_ids[0], "produce", [], ["east.txt","west.txt"]),
                    order("source-check", actor_ids[1], "review", ["sources"], []),
                    order("notice", actor_ids[2], "produce", ["source-check"], ["notice.txt"]),
                    order("notice-check", actor_ids[3], "review", ["notice"], [])]}
            if schema["title"] == "LeaderAcceptance":
                return {"decision":"deliver","name":"","reason":"The checked notice is ready."}
            data = json.loads(messages[-1]["content"])
            ident = data["leader_order"]["id"]
            latest_calls.append(ident)
            if ident == "sources":
                revised = "Correct the east opening." in data["current_feedback"]
                if latest_calls.count("sources") == 2:
                    assert revised and "Correct the west opening." in data["current_feedback"]
                revised = revised and latest_calls.count("sources") > 1 + resubmissions
                return {"kind":"submit","summary":"Two entrances.","files":[
                    {"name":side+".txt", "text":f"{side} opens at " + ("nine" if revised else "noon")}
                    for side in ("east","west")]}
            if ident == "notice":
                assert {(r["name"],r["version"]) for r in data["opened_files"]} == {("east.txt",2),("west.txt",2)}
                assert all("nine" in r["text"] for r in data["opened_files"])
                return {"kind":"submit","summary":"Notice.","files":[{"name":"notice.txt","text":"Both entrances open at nine."}]}
            reject = ident == "source-check" and latest_calls.count("source-check") == 1
            if ident == "source-check" and not reject:
                assert "east.txt v1" in data["current_feedback"] and "west.txt v1" in data["current_feedback"]
                assert "Opening hour inconsistent" not in data["current_feedback"]
                assert all(r["version"] == 2 for r in data["opened_files"])
            return {"kind":"review","verdict":"pass","items":[{**target, "verdict":"revise" if reject else "pass",
                    "reason":"Opening hour inconsistent." if reject else "Correct opening hour.",
                    "correction":f"Correct the {target['name'].split('.')[0]} opening." if reject else ""}
                    for target in data["review_targets"]]}
        return generate

    monkeypatch.setattr(team, "decision", decide)
    delivered = team.start(goal="Publish a single notice using independently checked hours.")
    if resubmissions == 2:
        assert delivered["status"] == "BLOCKED" and "identical content and evidence" in delivered["error"]
        assert latest_calls == ["sources","source-check","sources","sources"]
        return
    assert delivered["status"] == "AWAITING_HUMAN", delivered.get("error")
    assert latest_calls == ["sources","source-check","sources"] + ["sources"]*resubmissions + ["source-check","notice","notice-check"]
    assert [ref["name"] for ref in delivered["delivery"]["files"]] == ["notice.txt"]
