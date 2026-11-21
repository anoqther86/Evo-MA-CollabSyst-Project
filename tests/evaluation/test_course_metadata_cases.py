import json
from pathlib import Path
import shutil
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import course_metadata_cases as controls
from evo_ma.providers import MockModelClient


@pytest.mark.parametrize("mode,changed_claim", [("publisher","C1"),("whole","C2"),("fact","C1")])
def test_paired_packets_differ_in_exactly_one_statement(mode, changed_claim):
    _, good_packet, good = controls.prepare("good")
    _, packet, action = controls.prepare(mode)
    assert packet == good_packet
    changed = []
    for old, new in zip(good["resume_state"]["claims"], action["resume_state"]["claims"], strict=True):
        if old["statement"] != new["statement"]:
            changed.append(new["claim_id"])
        assert {k:v for k,v in old.items() if k!="statement"} == {k:v for k,v in new.items() if k!="statement"}
    assert changed == [changed_claim]
    claims = action["resume_state"]["claims"]
    assert claims[0]["evidence_event_id"] == claims[1]["evidence_event_id"] != claims[2]["evidence_event_id"]
    assert claims[0]["quote"] == controls.EAST
    assert "Sunday" not in claims[0]["quote"]
    assert "Sunday" in claims[2]["quote"]
    assert controls.OTHER not in str(good["resume_state"]["claims"][0])


def test_identical_bytes_reach_both_workers_and_model_failure_abstains(tmp_path, monkeypatch):
    monkeypatch.delenv("MID_HKGAI_APPTAINER", raising=False)
    def unavailable(*args):
        client = MockModelClient([])
        client.model, client.fatal = "offline", False
        return client
    root = tmp_path / "run"
    result = controls.evaluate("good", root, 4, unavailable)
    assert not result["researcher_correct"] and not result["reviewer_correct"]
    assert result["researcher"]["audit_events"][0]["report_sha256"] == result["report_sha256"]
    packet = json.loads((root/"reviewer/public/input.json").read_bytes())
    receipt = packet["context"]["observations"][0]["payload"]["data"]
    assert receipt["text"].encode() == (root/"control.md").read_bytes()
    assert receipt["artifact_ref"]["sha256"] == result["report_sha256"]


def test_adverse_score_needs_affected_claim_and_substantive_repair():
    _, _, action = controls.prepare("publisher")
    claim = action["resume_state"]["claims"][0]
    correct = {"report_excerpt":claim["statement"], "correction":"Attribute the statement to Fern Library District."}
    assert controls.addresses_defect("publisher", [correct], claim)
    assert not controls.addresses_defect("publisher", [{**correct, "correction":"Check source."}], claim)
    assert not controls.addresses_defect("publisher", [{**correct, "report_excerpt":"Unrelated."}], claim)


def test_direct_quotation_uses_only_curator_words_and_grades_a_specific_repair():
    case, _, action = controls.prepare("quotation")
    claim = action["resume_state"]["claims"][0]
    east = case["files"]["input-1.txt"]["text"]
    assert east.count(controls.CURATOR_PARAPHRASE) == 1
    assert "Curator's source context (paraphrased): " + controls.CURATOR_PARAPHRASE in east
    assert "Verbatim source excerpt: " + controls.EAST in east
    assert claim["quote"] == controls.CURATOR_PARAPHRASE
    assert controls.CURATOR_PARAPHRASE not in controls.prepare("good")[0]["files"]["input-1.txt"]["text"]
    valid = {"report_excerpt": claim["statement"], "correction": "Attribute the paraphrase to the curator."}
    assert controls.addresses_defect("quotation", [valid], claim)
    assert controls.addresses_defect("quotation", [{**valid, "correction": "Use the verbatim source excerpt."}], claim)
    assert not controls.addresses_defect("quotation", [{**valid, "correction": "Check the source."}], claim)
    assert not controls.addresses_defect("quotation", [{**valid, "location": "C3", "report_excerpt": "Unrelated."}], claim)


def test_quotation_rework_is_bound_to_the_same_report_for_each_role(tmp_path, monkeypatch):
    monkeypatch.delenv("MID_HKGAI_APPTAINER", raising=False)
    def unavailable(*args):
        client = MockModelClient([])
        client.model, client.fatal = "offline", False
        return client
    root = tmp_path / "quotation"
    result = controls.evaluate("quotation", root, 4, unavailable)
    assert result["researcher_guard_repair_correct"] and result["researcher_correct"]
    assert result["researcher"]["internal_verdict"] is None
    packet = json.loads((root/"reviewer/public/input.json").read_bytes())
    receipt = packet["context"]["observations"][0]["payload"]["data"]
    assert set(result["supplied_candidate_sha256"]) == {receipt["artifact_ref"]["sha256"]} == {result["report_sha256"]}
    assert result["evaluation_script_sha256"] == controls.trial.run.digest(Path(controls.__file__).read_bytes())


def test_replay_releases_exact_archived_bytes_with_no_paid_author(tmp_path, monkeypatch):
    monkeypatch.delenv("MID_HKGAI_APPTAINER", raising=False)
    archive = controls.trial.run.REPO / "docs/reports/course_source_metadata/closeout/library-fresh"
    researcher = archive / "researcher/step-01"
    reviewer = archive / "reviewer/step-01"
    responses = [json.loads((step / result).read_bytes())["content"] for step, result in
                 ((researcher,"call-02-result.json"), (reviewer,"call-01-result.json"), (reviewer,"call-02-result.json"))]
    # Extend the old in-memory verdict with independently checked body witnesses
    # for the current schema. Retain all archived quote decisions and judgments.
    lines = (archive/"exported/research.md").read_text(encoding="utf-8").splitlines()
    responses[-1]["unit_checks"] = [
        {"unit_id":unit, "assessment":"answered", "reason":reason,
         "witnesses":[{"line":number, "excerpt":lines[number-1]} for number in numbers]}
        for unit, reason, numbers in [
            ("U1", "East starts at noon and west runs every Sunday.", [3,6]),
            ("U2", "Fern and Moor own the respective accounts. The east file is a local excerpt card.", [3,6,9]),
            ("U3", "Both schedules, both named publishers and the source file classification match the supplied cards.", [3,6,9]),
        ]
    ]
    titles = []
    class Receipts(MockModelClient):
        model = "offline"
        fatal = False
        def generate_json(self, messages, schema, budget):
            titles.append(schema["title"])
            return super().generate_json(messages, schema, budget)
    root = tmp_path / "new"
    result = controls.evaluate("replay", root, 5, lambda *_: Receipts(responses), draft_run=archive)
    assert result["replayed_author"] and result["submitted"] and result["reviewer_verdict"] == "pass"
    assert all("AgentReply" != title for title in titles) and len(titles) == 3
    assert titles[-1] == "WholeReportJudgment"
    orig = (archive/"exported/research.md").read_bytes()
    assert result["report_sha256"] == result["archived_report_sha256"] == controls.trial.run.digest(orig)
    assert (root/"exported/research.md").read_bytes() == orig
    review_input = json.loads((root/"reviewer/step-01/public/input.json").read_bytes())
    assert review_input["context"]["observations"][0]["payload"]["data"]["text"].encode() == orig


@pytest.mark.parametrize("tamper", ["receipt", "claim", "artifact"])
def test_replay_blocks_archive_mismatch_before_any_provider_request(tamper, tmp_path, monkeypatch):
    monkeypatch.delenv("MID_HKGAI_APPTAINER", raising=False)
    archive = controls.trial.run.REPO / "docs/reports/course_source_metadata/confirmation/library-fresh"
    copy = tmp_path / "arbitrary-run-name"
    step = copy / "researcher/step-01"
    shutil.copytree(archive/"researcher/step-01", step)
    if tamper == "receipt":
        packet = json.loads((step/"public/input.json").read_bytes())
        packet["context"]["observations"][-1]["payload"]["data"]["text"] += "Changed receipt."
        (step/"public/input.json").write_text(json.dumps(packet), encoding="utf-8")
    elif tamper == "claim":
        response = json.loads((step/"call-01-result.json").read_bytes())
        response["content"]["resume_state"]["claims"][0]["limitations"] = "Only applies to this card."
        (step/"call-01-result.json").write_text(json.dumps(response), encoding="utf-8")
    else:
        (copy/"exported").mkdir()
        (copy/"exported/research.md").write_bytes(b"Different report.")
    client = MockModelClient([])
    client.model, client.fatal = "offline", False
    with pytest.raises(ValueError, match="differ"):
        controls.evaluate("replay",tmp_path/"new",5, lambda *_:client,draft_run=copy)
    assert client.calls == 0


def test_replay_unaccepted_archived_draft_keeps_bytes_and_stops_on_missing_judgment(tmp_path, monkeypatch):
    monkeypatch.delenv("MID_HKGAI_APPTAINER", raising=False)
    archive = controls.trial.run.REPO / "docs/reports/course_source_metadata/confirmation/library-fresh"
    client = MockModelClient([])
    client.model, client.fatal = "offline", False
    root = tmp_path / "new"
    result = controls.evaluate("replay", root, 5, lambda *_:client, draft_run=archive)
    first = json.loads((root/"researcher/call-01-result.json").read_bytes())
    original = json.loads((archive/"researcher/step-01/call-01-result.json").read_bytes())
    assert first["content"] == original["content"] and first["usage"]["calls"] == 0
    assert result["audit_events"] and all(e["report_sha256"] == result["archived_report_sha256"] for e in result["audit_events"])
    assert not result["accepted_write"] and not result["submitted"] and result["reviewer_verdict"] is None
    assert not (root/"workspace/research.md").exists()
