"""Field-aware post-hoc audit; frozen v1 results remain reproducible."""

from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.evaluation import evaluate

CONFIG = {"expected_verdict": "changes_requested", "observed_patterns": ["90"], "expected_patterns": ["30"]}


def outcome(issues=None, **updates):
    result = {"terminal_status": "DONE", "review_verdict": "changes_requested",
              "artifact_sha256": "a" * 64, "reviewed_sha256": "a" * 64,
              "review_issues": issues if issues is not None else [{
                  "criterion": "Accurate retention period.", "observed": "The report says 90 days.",
                  "expected": "The source allows 30 days.", "severity": "error"}]}
    result.update(updates)
    return result


def test_valid_split_contract_is_accepted_only_by_new_audit_checker():
    actual = outcome()
    old = {"expected_verdict": "changes_requested", "issue_patterns": ["90", "30"]}
    assert not evaluate("review_decision_v1", old, actual)["success"]
    audit = evaluate("review_decision_v2", CONFIG, actual)
    assert audit["success"]
    assert audit["metrics"]["assessment_scope"] == "posthoc_contract_audit"
    assert audit["metrics"]["checker_revision"] == "review_decision_v2"


@pytest.mark.parametrize("issues", [
    [{"criterion": "90 should be 30", "expected": "30 days", "observed": "A problem exists."}],
    [{"expected": "90 should be 30", "observed": "A problem exists."}],
    [{"criterion": "30 days", "observed": "90 days", "expected": "Correct the value."}],
    [{"observed": "90 days", "expected": "Correct it."}, {"observed": "A separate issue", "expected": "30 days"}],
    [{"observed": "30 days", "expected": "90 days"}],
    [{"observed": "90 and 30 days", "expected": "Correct the value."}],
    [{"observed": "90 days"}], [],
])
def test_expected_or_criterion_cannot_replace_observation_or_same_issue_pair(issues):
    assert not evaluate("review_decision_v2", CONFIG, outcome(issues))["success"]


@pytest.mark.parametrize("updates", [
    {"reviewed_sha256": "b" * 64}, {"terminal_status": "FAILED"},
    {"review_verdict": "blocked"}, {"review_verdict": "pass"},
])
def test_correct_field_pair_cannot_bypass_completion_verdict_or_hash(updates):
    assert not evaluate("review_decision_v2", CONFIG, outcome(**updates))["success"]


@pytest.mark.parametrize("changes", [
    {"observed_patterns": []}, {"expected_patterns": []},
    {"observed_patterns": None}, {"expected_patterns": "30"}, {"issue_patterns": ["90", "30"]},
])
def test_ambiguous_or_one_sided_pattern_configuration_is_ungraded(changes):
    config = {**CONFIG, **changes}
    assert evaluate("review_decision_v2", config, outcome())["grade"] == "ungraded"


def test_separate_audit_config_changes_only_case02_and_preserves_other_rules():
    private_dir = Path(__file__).parents[2] / "fixtures/dev_eval/role_b_v2/private"
    original = json.loads((private_dir / "checks.json").read_text(encoding="utf-8-sig"))
    audit = json.loads((private_dir / "checks-v2.json").read_text(encoding="utf-8-sig"))
    expected = deepcopy(original)
    case = expected["cases"]["case-02"]
    case["checker_id"] = "review_decision_v2"
    case["config"].pop("issue_patterns")
    case["config"].update(observed_patterns=["90"], expected_patterns=["30"])
    assert audit == expected
    new_case = audit["cases"]["case-02"]
    assert evaluate(new_case["checker_id"], new_case["config"], outcome())["success"]
    old_case = original["cases"]["case-02"]
    assert not evaluate(old_case["checker_id"], old_case["config"], outcome())["success"]


def test_case04_stays_on_frozen_checker_and_blocked_outcome_still_fails():
    private_dir = Path(__file__).parents[2] / "fixtures/dev_eval/role_b_v2/private"
    audit = json.loads((private_dir / "checks-v2.json").read_text(encoding="utf-8-sig"))
    case = audit["cases"]["case-04"]
    assert case["checker_id"] == "review_decision_v1"
    actual = outcome([{"observed": "Citation quote does not match source.", "expected": "Real quote.", "severity": "blocking"}],
                     review_verdict="blocked")
    assert not evaluate(case["checker_id"], case["config"], actual)["success"]
