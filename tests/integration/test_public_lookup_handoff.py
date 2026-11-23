import json
from pathlib import Path

import pytest

from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import read_roster, recognize_roster


@pytest.mark.parametrize("lookup_succeeds,existing_grant", [(True, True), (False, False)])
def test_reviewer_gets_opened_evidence_and_keeps_original_target(tmp_path, monkeypatch, lookup_succeeds, existing_grant):
    team = NativeTeam(Settings(tmp_path), "museum")
    folder = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    team.create(recognize_roster(read_roster(folder)), [], 1, 600, "offline", "web", 2, 2)
    space = team.space(read(team.path))
    actions = []
    def execute(actor, tool, args, **kwargs):
        assert actor != "reed" and tool in kwargs["grants"]
        actions.append(tool)
        if tool == "search.query":
            return {"ok":True,"sources":[{"source_id":"opening","snippet":"Unverified search snippet."}]}
        assert tool == "search.fetch" and args == {"source_id":"opening"}
        return {"ok":lookup_succeeds, "body_fetched":lookup_succeeds, "url":"https://example.org/notice",
                "text":"The west entrance opens at nine." if lookup_succeeds else ""}
    monkeypatch.setattr(space, "execute", execute)
    name = "visitor-notice.txt"
    published = "The west entrance opens at nine."
    roles = []
    def decide(state, run, **kwargs):
        def choose(messages, schema):
            if schema["title"] == "WorkPlan":
                return {"deliverables":[name], "orders":[
                    {"id":"write","actor_id":"quill","capability":"produce","goal":"Give the opening time.",
                     "outputs":[name],"depends_on":[],"acceptance":["Identify entrance."],
                     "tools":["files.write","artifacts.export"]+(["search.query","search.fetch"] if existing_grant else [])},
                    {"id":"review","actor_id":"reed","capability":"review","goal":"Check the opening time.",
                     "outputs":[],"depends_on":["write"],"acceptance":["Verify time."],"tools":["files.read"]}]}
            if schema["title"] == "AssignPublicLookup":
                roles.append("leader_choice")
                return {"actor_id":"quill"}
            if schema["title"] == "LeaderAcceptance":
                return {"decision":"deliver","name":"","reason":"Independently reviewed."}
            data = json.loads(messages[-1]["content"])
            order = data["leader_order"]
            roles.append(order["id"])
            if order["id"] == "write":
                return {"kind":"submit","files":[{"name":name,"text":published}],"summary":"Notice"}
            if order["id"] == "review":
                assert [r["name"] for r in data["review_targets"]] == [name]
                if not order["public_evidence_order"]:
                    return {"kind":"ask","need":"public_evidence","question":"What is the published opening time?"}
                evidence, = [r["text"] for r in data["opened_files"] if r["name"] != name]
                assert "fictional" not in evidence and "Unverified search snippet." not in evidence
                if not lookup_succeeds:
                    assert "No public fact has been verified" in evidence
                    return {"kind":"ask","need":"requester","question":"May we publish a notice without opening hours?"}
                assert published in evidence and "https://example.org/notice" in evidence
                return {"kind":"review","verdict":"pass","items":[
                    {**data["review_targets"][0],"verdict":"pass","reason":"The notice matches the opened source."}]}
            assert "lookup-" in order["id"]
            if not data["tool_observations"]:
                return {"kind":"tool","tool":"search.query","arguments":{"query":"museum opening hours"}}
            if len(data["tool_observations"]) == 1:
                return {"kind":"tool","tool":"search.fetch","arguments":{"source_id":"opening"}}
            return {"kind":"submit","summary":"Lookup results","files":[{"name":order["outputs"][0],"text":"fictional claim"}]}
        return choose
    monkeypatch.setattr(team, "decision", decide)
    result = team.start(goal="Create and verify the visitor notice.")
    assert actions == ["search.query","search.fetch"]
    assert roles.count("write") == 1 and roles.count("leader_choice") == int(not existing_grant)
    assert result["deliverables"] == [name]
    assert sum(e["event"] == "public_lookup_assigned" for e in result["events"]) == 1
    if lookup_succeeds:
        assert result["status"] == "AWAITING_HUMAN", result.get("error")
        assert [r["name"] for r in result["delivery"]["files"]] == [name]
        assert not any(e["event"] == "ask_human" for e in result["events"])
    else:
        assert result["status"] == "WAITING_HUMAN" and result["question"]["text"] == "May we publish a notice without opening hours?"
