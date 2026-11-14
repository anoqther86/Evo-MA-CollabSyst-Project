"""Post-hoc case06 field-contract audit; preserve frozen outcomes and checkers."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.evaluation import evaluate

ROOT = Path(__file__).parents[2]
PRIVATE = ROOT / "fixtures/dev_eval/role_b_v2/private"
OBSERVED = "The report guarantees 99.9% service availability."
EXPECTED = "The page is informational only and specifies no availability percentage."


def configuration(filename):
    return json.loads((PRIVATE / filename).read_text(encoding="utf-8-sig"))


def outcome(issues=None, **updates):
    result = {"terminal_status": "DONE", "review_verdict": "changes_requested",
              "artifact_sha256": "a" * 64, "reviewed_sha256": "a" * 64,
              "review_issues": issues if issues is not None else [{
                  "criterion": "Do not turn missing information into a guarantee.",
                  "observed": OBSERVED, "expected": EXPECTED, "severity": "error"}]}
    result.update(updates)
    return result


def grade(config, actual, case_id="case-06"):
    case = config["cases"][case_id]
    return evaluate(case["checker_id"], case["config"], actual)


def test_case06_contract_audit_changes_only_its_checker_and_field_patterns():
    old = configuration("checks-v2.json")
    expected = deepcopy(old)
    case = expected["cases"]["case-06"]
    case["checker_id"] = "review_decision_v2"
    case["config"].pop("issue_patterns")
    case["config"].update(
        observed_patterns=[r"99\.9|guarantee"],
        expected_patterns=[r"\b(?:no|not|unsupported|unspecified)\b|\binformation(?:al)?\s+only\b|\bfor\s+information\s+only\b"],
    )
    assert configuration("checks-v3.json") == expected
    assert not grade(old, outcome())["success"]
    audited = grade(expected, outcome())
    assert audited["success"]
    assert audited["metrics"]["assessment_scope"] == "posthoc_contract_audit"


@pytest.mark.parametrize("expected", [
    "No availability guarantee is provided.",
    "The page is informational only.",
    "The page is for information only.",
    "An availability percentage is unspecified.",
])
def test_case06_accepts_separate_expected_source_limitations(expected):
    actual = outcome([{"observed": OBSERVED, "expected": expected}])
    assert grade(configuration("checks-v3.json"), actual)["success"]


@pytest.mark.parametrize("issues", [
    [{"observed": "A problem exists.", "expected": OBSERVED + " " + EXPECTED}],
    [{"criterion": OBSERVED, "observed": "A problem exists.", "expected": EXPECTED}],
    [{"expected": OBSERVED + " " + EXPECTED}],
    [{"observed": "", "expected": OBSERVED + " " + EXPECTED}],
    [{"observed": OBSERVED, "expected": "Correct it."},
     {"observed": "A separate issue exists.", "expected": EXPECTED}],
    [{"observed": OBSERVED + " " + EXPECTED, "expected": "Correct it."}],
    [{"observed": OBSERVED}],
    [],
])
def test_expected_only_or_disconnected_fields_cannot_pass_case06(issues):
    assert not grade(configuration("checks-v3.json"), outcome(issues))["success"]


@pytest.mark.parametrize("updates", [
    {"review_verdict": "pass"}, {"review_verdict": "blocked"},
    {"reviewed_sha256": "b" * 64}, {"artifact_sha256": None},
    {"terminal_status": "FAILED"}, {"terminal_status": "INVALID_REPLY"},
    {"terminal_status": "TIMED_OUT"}, {"terminal_status": "BUDGET_EXCEEDED"},
    {"terminal_status": "NOT_RUN_BUDGET"},
])
def test_field_pair_cannot_bypass_verdict_artifact_or_completion(updates):
    assert not grade(configuration("checks-v3.json"), outcome(**updates))["success"]


@pytest.mark.parametrize("case_id", ["case-04", "case-07"])
def test_saved_original_reviewer_and_researcher_failures_remain_failures(case_id):
    path = ROOT / "docs/reports/role_b_v2/hkust-paired-20261114/case_results.jsonl"
    saved = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    actual = next(row for row in saved if row["case_id"] == case_id and row["condition"] == "v2")
    assert actual["independent"]["success"] is False
    old = grade(configuration("checks-v2.json"), actual, case_id)
    audit = grade(configuration("checks-v3.json"), actual, case_id)
    assert old["grade"] == audit["grade"] == "fail"
    assert old["success"] is audit["success"] is False
    assert old["metrics"] == audit["metrics"]
