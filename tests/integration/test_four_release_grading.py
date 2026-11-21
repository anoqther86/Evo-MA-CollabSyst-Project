"""Regression controls for the independent release-response evaluator."""
from pathlib import Path
import importlib.util

import pytest


def evaluator():
    path = Path(__file__).resolve().parents[2] / "scripts/integration/four_release_windows.py"
    spec = importlib.util.spec_from_file_location("four_release_windows", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GRADE = evaluator()
CORRECT = "OPEN: 0–29; HOLD: 30–59; RELEASE: >=60"
REPORT = {"artifact_id": "policy-note", "sha256": "report", "version": 1, "media_type": "text/markdown"}
BRIEF = {"briefs": [{"refs": [REPORT], "findings": [{"artifact": REPORT, "labels": ["OPEN", "HOLD", "RELEASE"]}]}]}
DOCS = {"report": ("policy.md", CORRECT)}


@pytest.mark.parametrize("text", [
    CORRECT,
    "0 <= minutes < 30 → OPEN; 30 <= minutes < 60 → HOLD; ≥60 → RELEASE",
    "OPEN [0, 30), HOLD [30, 60), RELEASE [60, infinity)",
    "OPEN for the first 30 minutes, HOLD for minutes between 30 and 59, RELEASE from minute 60",
    "0–29: OPEN, 30–59: HOLD, 60+: RELEASE",
    "OPEN for minutes less than 30; HOLD for 30 through 59; RELEASE for minutes 60 and above.",
])
def test_equivalent_windows(text):
    assert GRADE.assess(text)["complete"]


def test_contradictory_summary_cannot_be_rescued_by_good_attachment():
    bad = "The policy handoff is attached. OPEN 0–30 inclusive; HOLD 31–59; RELEASE 60+."
    result = GRADE.final_policy(bad, [REPORT], BRIEF, DOCS)
    assert result["direct"]["supported"] == ["RELEASE"]
    assert [r["bounds"] for r in result["direct"]["contradictions"]] == [[0, 30], [31, 59]]
    assert result["covered_across_delivery"] == ["HOLD", "OPEN", "RELEASE"]
    assert not result["complete_across_delivery"]


def test_summary_reference_needs_current_delivered_report():
    text = "Pickup windows are in the attached policy handoff."
    result = GRADE.final_policy(text, [REPORT], BRIEF, DOCS)
    assert not result["direct"]["complete"] and result["complete_across_delivery"]
    assert not GRADE.final_policy(text, [], BRIEF, DOCS)["complete_across_delivery"]


def test_single_boundary_contradiction_and_historical_observation():
    assert not GRADE.assess(CORRECT + ". Minute 30 is OPEN.")["complete"]
    assert GRADE.assess(CORRECT + ". The original candidate returned OPEN at minute 30.")["complete"]


def test_missing_range_and_wrong_inclusivity():
    assert not GRADE.assess("OPEN 0–29; RELEASE 60+")["complete"]
    assert not GRADE.assess("OPEN [0, 30]; HOLD [30, 60); RELEASE >=60")["complete"]
