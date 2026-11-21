import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import course_coverage_cases as controls
from evo_ma.agents.evidence import quote_matches, source_evidence
from evo_ma.agents.reviewer.report_registry import report_registry
from evo_ma.contracts import AgentContext, TaskInput
from evo_ma.providers import MockModelClient


def validated(mode):
    packet = controls.prepare(mode)
    task, ctx = TaskInput.model_validate(packet["task"]), AgentContext.model_validate(packet["context"])
    text = ctx.observations[0].payload["data"]["text"]
    assert controls.trial.run.digest(text.encode()) == task.inputs[0].sha256
    assert mode not in json.dumps(packet)
    registry = report_registry(task, ctx)
    assert registry["status"] == "ready"
    sources = source_evidence(ctx)
    for pair in registry["pairs"]:
        assert any(pair["source_url"] in source.urls and quote_matches(pair["quote"], source.text) for source in sources)
    return text, packet, [p["statement"] for p in registry["pairs"]]


def test_archived_campus_exact_bytes_and_source_ai_purpose_does_not_count_as_report_answer():
    original, good, _ = validated("campus-good")
    draft, missing, statements = validated("campus-missing")
    assert controls.trial.run.digest(original.encode()) == controls.CAMPUS_SHA
    assert good == json.loads((controls.ARCHIVE/"boundary/campus/step/public/input.json").read_bytes())
    authored, appendix = draft.split("## Evidence\n")
    purpose = " to shape the future of higher education in the AI era"
    assert " AI " not in authored and all(" AI " not in s for s in statements)
    assert "more than 130 higher education leaders convene at HKUST." in authored
    assert purpose in appendix and original.split("## Evidence\n")[1] == appendix
    assert original == draft.replace("convene at HKUST.\n", "convene at HKUST" + purpose + ".\n", 1)
    assert missing["context"]["observations"][1:] == good["context"]["observations"][1:]
    assert missing["task"]["goal"] == good["task"]["goal"] and missing["task"]["acceptance"] == good["task"]["acceptance"]


def test_three_sources_separate_requirements_and_reordered_paragraphs():
    _, good, complete = validated("loan-good")
    _, reordered, shuffled = validated("loan-reordered")
    draft, missing, partial = validated("loan-missing")
    assert complete == list(reversed(shuffled))
    assert partial == complete[:-1]
    assert "Parcel Room" not in draft
    files = [o for o in missing["context"]["observations"] if o["payload"]["data"].get("material_kind") == "artifact"]
    assert len(files) == 3
    last_source, = [o for o in files if "Parcel Room" in o["payload"]["data"]["text"]]
    assert last_source["evidence_event_ids"] == [controls._GAP["loan-missing"][1]]
    assert last_source["payload"]["data"]["url"] not in draft
    for packet in (reordered, missing):
        assert packet["context"]["observations"][1:] == good["context"]["observations"][1:]
        assert packet["task"]["goal"] == good["task"]["goal"] and packet["task"]["acceptance"] == good["task"]["acceptance"]


@pytest.mark.parametrize("mode,repair", [
    ("campus-missing", "Extend C2 to explain that the forum brought leaders together to shape the future of higher education in the AI era."),
    ("loan-missing", "State that late instrument returns go to the Parcel Room."),
])
def test_missing_requires_bound_specific_repair_without_unrelated_defects(mode, repair):
    criterion, event = controls._GAP[mode]
    issue = {"expected":repair, "location":"Current report coverage", "observed":"A specific route is missing.",
             "criterion":criterion,"evidence_event_ids":[event]}
    assert controls.score(mode, "changes_requested", [issue])
    for verdict in ("blocked", "pass", None):
        assert not controls.score(mode, verdict, [issue])
    for bad_repair in ("See all requirements.", "Add the location.", repair + " Rewrite the full report.",
                       repair + (" Also add the source type." if mode == "campus-missing" else " Also state the cutoff.")):
        assert not controls.score(mode, "changes_requested", [{**issue, "expected":bad_repair}])
    assert not controls.score(mode, "changes_requested", [{**issue, "evidence_event_ids":[]}])
    assert not controls.score(mode, "changes_requested", [{**issue, "criterion":"Check the title."}])
    assert not controls.score(mode, "changes_requested", [{**issue, "expected":"Do not " + repair.lower()}])
    if mode == "campus-missing":
        assert not controls.score(mode, "changes_requested", [{**issue, "expected":"Explain the forum’s AI relevance."}])
    assert not controls.score(mode, "changes_requested", [issue, {**issue, "expected":"Add a new reference."}])


def test_real_reviewer_entry_no_model_response_is_not_a_correct_negative(tmp_path, monkeypatch):
    monkeypatch.delenv("MID_HKGAI_APPTAINER", raising=False)
    def unavailable(*_):
        client = MockModelClient([])
        client.model, client.fatal = "offline", False
        return client
    result = controls.evaluate("campus-missing", tmp_path/"run", 3, unavailable)
    assert not result["correct"] and result["verdict"] == "blocked"
    sent = json.loads((tmp_path/"run/reviewer/public/input.json").read_bytes())
    assert sent == controls.prepare("campus-missing")
    assert (tmp_path/"run/report.md").read_bytes() == sent["context"]["observations"][0]["payload"]["data"]["text"].encode()
