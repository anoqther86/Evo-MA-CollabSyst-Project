import json
from pathlib import Path

import pytest

from evo_ma.config import Settings
from evo_ma.integration import native_evidence
from evo_ma.integration.native_team import NativeTeam, lookup_handoff, read
from evo_ma.integration.roster_identity import read_roster, recognize_roster


def test_unread_external_numbers_reach_checker_as_a_gap_and_corrected_notice_passes(tmp_path, monkeypatch):
    team = NativeTeam(Settings(tmp_path), "reservoir")
    folder = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    roster = read_roster(folder)
    team.create(recognize_roster(roster), [], 1, 600, "offline", "web", 2, 2)
    collector, writer, checker, _ = [m["actor_id"] for m in roster]
    space = team.space(read(team.path))
    monkeypatch.setattr(space, "execute", lambda *a, **kw: {"ok":False, "error":"Page unavailable."})
    publish = ["files.read", "files.write", "artifacts.export"]
    claim = "The reservoir currently holds 43 million litres."
    corrected = "The current storage level is unverified. The illustrative scenario assumes 43 million litres."
    decisions = []

    def order(ident, actor, outputs, depends, tools, source=""):
        return {"id":ident, "actor_id":actor, "capability":"produce" if outputs else "review",
                "goal":"Prepare the public water notice.", "acceptance":["State verified levels or the limitation."],
                "outputs":outputs, "depends_on":depends, "tools":tools, "public_evidence_order":source}

    def decide(state, run):
        def choose(messages, schema):
            if schema["title"] == "WorkPlan":
                return {"deliverables":["notice.md"], "orders":[
                    order("monitor", collector, ["observations.md"], [], [*publish, "search.fetch"], "monitor"),
                    order("write", writer, ["notice.md"], ["monitor"], publish),
                    order("check", checker, [], ["write"], ["files.read"])]}
            if schema["title"] == "LeaderAcceptance":
                return {"decision":"deliver", "name":"", "reason":"Checked corrected public notice."}
            data = json.loads(messages[-1]["content"])
            job = data["leader_order"]["id"]
            if job == "monitor":
                if not data["tool_observations"]:
                    return {"kind":"tool", "tool":"search.fetch", "arguments":{"url":"https://example.org/water"}}
                return {"kind":"submit", "summary":"Reported measurement.",
                        "files":[{"name":"observations.md","text":"Confirmed by monitoring station. " + claim}]}
            if job == "write":
                body = corrected if "no readable page" in data["current_feedback"] else claim
                return {"kind":"submit", "summary":"Notice.", "files":[{"name":"notice.md","text":body}]}
            opened = {r["name"]:r for r in data["opened_files"]}
            assert opened["observations.md"]["opened_by"] == checker
            receipt, = data["source_evidence"]["receipts"]
            assert receipt["opened_pages"] == 0 and receipt["fetches"] == 1
            assert opened[receipt["name"]]["owner"] == "system"
            assert "No public fact has been verified" in opened[receipt["name"]]["text"]
            target, = data["review_targets"]
            assert target["name"] == "notice.md"
            decisions.append(opened["notice.md"]["version"])
            return {"kind":"review","verdict":"pass","items":[{**target,"verdict":"pass","reason":"Looks usable."}]}
        return choose

    monkeypatch.setattr(team, "decision", decide)
    result = team.start(goal="Publish a notice. A missing measurement may be reported as unavailable.")
    assert result["status"] == "AWAITING_HUMAN", result.get("error")
    assert decisions == [1, 2]
    votes = [e for e in result["events"] if e["event"] == "independent_review"]
    assert [v["verdict"] for v in votes] == ["revise", "pass"]
    assert claim.rstrip(".") in votes[0]["reason"]
    assert space.inspect(result["delivery"]["files"][0])["text"] == corrected


def test_conflicting_versions_and_private_material_are_not_substituted():
    def ref(name, version):
        return {"artifact_id":name, "version":version, "sha256":name+str(version), "name":name}
    first, latest = ref("measurement", 1), ref("measurement", 2)
    product, other = ref("release", 1), ref("private", 1)
    store = {}
    native_evidence.attach(store, [product], [first])
    native_evidence.attach(store, [other], [latest])
    evidence, _ = native_evidence.lineage(store, [latest, product])
    assert evidence == [first]
    with pytest.raises(ValueError, match="measurement v1"):
        native_evidence.verify_opened([first], [{**latest,"opened_by":"checker"}], "checker")
    with pytest.raises(ValueError, match="measurement v1"):
        native_evidence.verify_opened([first], [{**first,"opened_by":"author"}], "checker")
    native_evidence.verify_opened([first], [{**first,"opened_by":"checker"}], "checker")


def test_long_sources_pin_each_missing_middle_once_and_handoff_through_writer(tmp_path):
    team = NativeTeam(Settings(tmp_path), "storm")
    roster = read_roster(Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room")
    team.create(recognize_roster(roster), [], 1, 600, "offline", "web", 2, 2)
    space = team.space(read(team.path))
    collector, writer, checker, _ = [m["actor_id"] for m in roster]
    rows = [{"tool":"search.fetch", "result":{"ok":True,"body_fetched":True,"retrieved_at":"2026-04-11",
             "url":"https://example.org/"+side, "text":"ü"*9000 + "The closed gate is " + side + ". " + "x"*18000}}
            for side in ("north", "south")]
    job = {"id":"survey", "public_evidence_order":"survey", "observations":[*rows, rows[0]]}
    grants = ["files.write","artifacts.export"]
    source = space.publish(collector, "field-notes.md", "Check gate closures.", grants=grants)
    article = space.publish(writer, "visitor-news.md", "Check the northern gate.", grants=grants)
    receipt = native_evidence.record_lookup(space, job, [source], lookup_handoff)
    assert len(receipt["passages"]) == 2
    assert "The closed gate" not in space.inspect(receipt["file"])["text"]
    store = {}
    native_evidence.attach(store, [source], [], receipt)
    native_evidence.attach(store, [article], [source])
    refs, _ = native_evidence.lineage(store, [article])
    opened = space.open_files(checker, refs, grants=["files.read"])
    native_evidence.verify_opened(refs, opened, checker)
    for side in ("north", "south"):
        part, = [r for r in opened if "The closed gate is " + side in r["text"]]
        assert "https://example.org/"+side in part["text"] and "Fetched text range [" in part["text"]
