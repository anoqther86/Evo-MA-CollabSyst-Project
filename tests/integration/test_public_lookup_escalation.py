import json
from pathlib import Path

import pytest

from evo_ma.config import Settings
from evo_ma.integration import native_work
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import read_roster, recognize_roster


def author_order(with_lookup=False):
    tools = ["files.write","artifacts.export"]
    if with_lookup:
        tools.extend(["search.query","search.fetch"])
    return {"id":"notice","actor_id":"quill","capability":"produce","goal":"Prepare verified trail directions.",
            "outputs":["trail.txt"],"depends_on":[],"tools":tools,"acceptance":["Make the directions usable."]}


def test_new_web_questions_require_a_recipient_even_with_own_lookup():
    order = author_order(True)
    def untyped(messages, schema):
        return {"kind":"ask","question":"Please open the trail website and list the open gates."}
    with pytest.raises(ValueError,match="need=public_evidence"):
        native_work.perform(untyped,actor={"actor_id":"quill","instructions":"Write trail notices."},
                            order=order,goal=order["goal"],team_tools=order["tools"],require_ask_recipient=True)


@pytest.mark.parametrize("case,expected_helpers", [
    ("distinct_followup",2), ("same_request",1), ("helper_stalled",1), ("own_lookup",0), ("ignores_guidance",1),
])
def test_unresolved_public_questions_stay_with_team(tmp_path, monkeypatch, case, expected_helpers):
    team = NativeTeam(Settings(tmp_path),"trails")
    packet = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    team.create(recognize_roster(read_roster(packet)),[],1,600,"offline","web",2,2)
    space = team.space(read(team.path))
    def fetch(actor, tool, args, **kwargs):
        assert tool=="search.fetch" and tool in kwargs["grants"]
        return {"ok":True,"body_fetched":True,"url":"https://example.org/trails","text":"The public trail is open."}
    monkeypatch.setattr(space,"execute",fetch)
    asked = []
    def decide(state,run,**kwargs):
        def choose(messages,schema):
            title = schema["title"]
            if title == "WorkPlan":
                return {"deliverables":["trail.txt"],"orders":[author_order(case=="own_lookup"),
                        {"id":"check","actor_id":"reed","capability":"review","goal":"Check the directions.",
                         "outputs":[],"depends_on":["notice"],"tools":["files.read"],"acceptance":["Accurate."]}]}
            if title == "AssignPublicLookup":
                return {"actor_id":"reed"}
            if title == "LeaderAcceptance":
                return {"decision":"deliver","name":"","reason":"The notice was checked."}
            data = json.loads(messages[-1]["content"])
            order = data["leader_order"]
            if order["id"] == "check":
                if case == "distinct_followup":
                    late_sources = [r for r in data["opened_files"] if r["name"].startswith("lookup-")]
                    assert len(late_sources) == 2
                    assert all(r["opened_by"] == "reed" and "The public trail is open." in r["text"]
                               for r in late_sources)
                    assert len(data["source_evidence"]["receipts"]) == 2
                    assert [r["name"] for r in data["review_targets"]] == ["trail.txt"]
                return {"kind":"review","verdict":"pass","items":[{**ref,"verdict":"pass","reason":"Verified."}
                                                                   for ref in data["review_targets"]]}
            if order["id"] != "notice":
                if case == "helper_stalled":
                    return {"kind":"ask","need":"public_evidence","question":"Open the public trail site for me."}
                if not data["tool_observations"]:
                    return {"kind":"tool","tool":"search.fetch","arguments":{"url":"https://example.org/trails"}}
                return {"kind":"submit","files":[{"name":order["outputs"][0],"text":"Lookup."}],"summary":"Fetch complete."}
            if "The team owns public verification" in data["current_feedback"] and case != "ignores_guidance":
                if case == "own_lookup" and not data["tool_observations"]:
                    return {"kind":"tool","tool":"search.fetch","arguments":{"url":"https://example.org/trails"}}
                if case == "distinct_followup":
                    assert len(data["opened_files"]) == 2
                if case == "helper_stalled":
                    assert "No public fact has been verified" in data["opened_files"][0]["text"]
                return {"kind":"submit","files":[{"name":"trail.txt","text":"Only confirmed notices are included."}],
                        "summary":"Remaining facts were omitted."}
            gap = "Find opening hours."
            if case == "distinct_followup":
                gap += f" Check gate {len(asked)}."
            asked.append(gap)
            return {"kind":"ask","need":"public_evidence","question":gap}
        return choose
    monkeypatch.setattr(team,"decision",decide)
    result = team.start(goal="Prepare verified directions for trail visitors.")
    assert not any(e["event"]=="ask_human" for e in result["events"])
    assert sum(e["event"]=="public_lookup_assigned" for e in result["events"]) == expected_helpers
    assert result["status"] == ("BLOCKED" if case=="ignores_guidance" else "AWAITING_HUMAN"), result.get("error")
