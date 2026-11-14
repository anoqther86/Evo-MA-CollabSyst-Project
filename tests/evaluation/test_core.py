import hashlib
import json
from pathlib import Path

import pytest

from evo_ma.evaluation import evaluate, summarize


def outcome(text, status="DONE"):
    return {"terminal_status": status, "artifact_text": text,
            "artifact_sha256": hashlib.sha256(text.encode()).hexdigest()}


RULES = {"field_rules": [{"field": "Window", "required": [r"\b14 days\b"], "forbidden": [r"\b30\b"]}],
         "required_urls": ["https://example.org/reference"]}


def test_independent_truth_not_reviewer_pass_or_noncrash():
    bad = outcome("Window: 30 days\nhttps://example.org/reference")
    bad["review_verdict"] = "pass"
    assert not evaluate("text_fields_v1", RULES, bad)["success"]
    assert evaluate("text_fields_v1", RULES, outcome("Window: 14 days\nhttps://example.org/reference"))["success"]


@pytest.mark.parametrize("status", ["FAILED", "TIMED_OUT", "CANCELLED", "BLOCKED", "WAITING_HUMAN"])
def test_partial_correct_artifact_is_not_completed(status):
    assert not evaluate("text_fields_v1", RULES, outcome("Window: 14 days\nhttps://example.org/reference", status))["success"]


def test_quoted_answer_cannot_cover_wrong_or_missing_main_field():
    text = "Window: 30 days\n\n> Window: 14 days\nhttps://example.org/reference"
    assert not evaluate("text_fields_v1", RULES, outcome(text))["success"]
    text = "Window: 14 days\nWindow: 30 days\nhttps://example.org/reference"
    assert not evaluate("text_fields_v1", RULES, outcome(text))["success"]


def test_missing_checker_and_invalid_rule_are_ungraded():
    assert evaluate(None, {}, {"terminal_status": "DONE"})["grade"] == "ungraded"
    assert evaluate("text_fields_v1", {}, outcome("anything"))["grade"] == "ungraded"


def test_review_requires_specific_observed_defect_and_exact_version():
    config = {"expected_verdict": "changes_requested", "issue_patterns": [r"30", r"14"]}
    actual = {"terminal_status": "DONE", "review_verdict": "changes_requested",
              "artifact_sha256": "a" * 64, "reviewed_sha256": "a" * 64,
              "review_issues": [{"criterion": "Window is 14 not 30", "observed": "Something is wrong."}]}
    assert not evaluate("review_decision_v1", config, actual)["success"]
    actual["review_issues"][0]["observed"] = "The report says 30 days but the source says 14 days."
    assert evaluate("review_decision_v1", config, actual)["success"]
    actual["reviewed_sha256"] = "b" * 64
    assert not evaluate("review_decision_v1", config, actual)["success"]


def result(case_id, success, *, status="DONE", attempt=1, duration=1.0, **extra):
    return {"condition": "v2", "case_id": case_id, "terminal_status": status, "attempt": attempt,
            "execution_time_s": duration, "usage": {"calls": 1, "total_tokens": 10},
            "independent": {"grade": "pass" if success else "fail", "success": success,
                            "evaluation_time_s": 0.1}, **extra}


def test_tcr_one_third_and_missing_or_timeout_preserved():
    assignments = [{"condition": "v2", "case_id": name} for name in ("a", "b", "c")]
    records = [result("a", True), result("b", False), result("c", True, status="TIMED_OUT")]
    stats = summarize(assignments, records)["conditions"]["v2"]
    assert stats["completion_rate"] == pytest.approx(1 / 3)
    assert stats["levels"]["top"]["tcr"] == pytest.approx(1 / 3)
    assert stats["levels"]["subtask"]["tcr"] is None
    assert summarize(assignments, records[:2])["conditions"]["v2"]["missing"] == 1


def test_retries_count_once_but_all_wait_time_and_usage_count():
    assignments = [{"condition": "v2", "case_id": "a", "level": "subtask", "initial_wait_s": 5.0}]
    records = [result("a", False, status="FAILED", duration=2.0), result("a", True, attempt=2, duration=3.0)]
    stats = summarize(assignments, records)["conditions"]["v2"]
    assert stats["assigned"] == 1 and stats["successful"] == 1
    assert stats["execution_time_s"]["total"] == 10.0
    assert stats["calls"] == 2 and stats["total_tokens"] == 20
    assert stats["levels"]["top"]["tcr"] is None


def test_false_accepts_and_false_rejects_not_hidden_by_all_blocked():
    assignments = [{"condition": "v2", "case_id": name, "level": "review", "review_label": label}
                   for name, label in [("good", "pass"), ("bad", "changes_requested")]]
    records = [result("good", False, review_verdict="blocked"), result("bad", False, review_verdict="blocked")]
    stats = summarize(assignments, records)["conditions"]["v2"]
    assert stats["false_accept_rate"] == 0 and stats["false_reject_rate"] == 1
    assert stats["completion_rate"] == 0 and stats["bad_actionable_detection_rate"] == 0


def test_unassigned_or_duplicate_attempts_cannot_change_denominator():
    assignments = [{"condition": "v2", "case_id": "a"}]
    with pytest.raises(ValueError):
        summarize(assignments, [result("extra", True)])
    with pytest.raises(ValueError):
        summarize(assignments, [result("a", True), result("a", False)])


def test_frozen_development_gold_is_well_formed_and_separates_report_pair():
    directory = Path(__file__).parents[2] / "fixtures/dev_eval/role_b_v2"
    public = json.loads((directory / "public/cases.json").read_text(encoding="utf-8-sig"))
    private = json.loads((directory / "private/checks.json").read_text(encoding="utf-8-sig"))
    research = private["cases"]["case-07"]
    assert evaluate(research["checker_id"], research["config"], outcome(public[0]["report"]))["success"]
    assert not evaluate(research["checker_id"], research["config"], outcome(public[1]["report"]))["success"]
    for item in public[:6]:
        rubric = private["cases"][item["case_id"]]
        assert isinstance(rubric["config"]["issue_patterns"], list)
        result = evaluate(rubric["checker_id"], rubric["config"], {"terminal_status": "DONE",
            "review_verdict": "pass", "review_issues": [], "artifact_sha256": "a" * 64,
            "reviewed_sha256": "a" * 64})
        assert result["success"] == (rubric["review_label"] == "pass")


@pytest.mark.parametrize("label", [None, "unknown-label"])
def test_unknown_review_label_stays_in_completion_denominator_without_false_accept(label):
    assignments = [{"condition": "v2", "case_id": "unknown", "level": "review", "review_label": label}]
    record = result("unknown", False, review_verdict="pass")
    record["independent"] = {"grade": "ungraded", "success": False}
    stats = summarize(assignments, [record])["conditions"]["v2"]
    assert stats["assigned"] == stats["ungraded"] == stats["review_unknown_label"] == 1
    assert stats["completion_rate"] == 0
    assert stats["review_good"] == stats["review_bad"] == stats["false_accepts"] == stats["false_rejects"] == 0
    assert stats["false_accept_rate"] is None and stats["false_reject_rate"] is None


def test_unknown_labels_do_not_change_known_review_diagnostic_denominators():
    assignments = [{"condition": "v2", "case_id": name, "level": "review", "review_label": label}
                   for name, label in [("good", "pass"), ("bad", "changes_requested"), ("unknown", None)]]
    records = [result("good", False, review_verdict="blocked"), result("bad", False, review_verdict="pass"),
               result("unknown", False, review_verdict="pass")]
    stats = summarize(assignments, records)["conditions"]["v2"]
    assert stats["assigned"] == 3 and stats["completion_rate"] == 0
    assert stats["review_good"] == stats["review_bad"] == stats["review_unknown_label"] == 1
    assert stats["false_accepts"] == stats["false_rejects"] == 1
    assert stats["false_accept_rate"] == stats["false_reject_rate"] == 1


def test_review_defect_terms_must_cooccur_in_one_observed_finding():
    config = {"expected_verdict": "changes_requested", "issue_patterns": ["90", "30"]}
    actual = {"terminal_status": "DONE", "review_verdict": "changes_requested",
              "artifact_sha256": "a" * 64, "reviewed_sha256": "a" * 64,
              "review_issues": [{"observed": "90 unrelated rows."}, {"observed": "30 unrelated rows."}]}
    assert not evaluate("review_decision_v1", config, actual)["success"]
    actual["review_issues"] = [{"observed": "The report says 90 days but the source permits only 30 days."}]
    assert evaluate("review_decision_v1", config, actual)["success"]


def _frozen_config(case_id):
    path = Path(__file__).parents[2] / "fixtures/dev_eval/role_b_v2/private/checks.json"
    return json.loads(path.read_text(encoding="utf-8-sig"))["cases"][case_id]["config"]


@pytest.mark.parametrize("finding", ["No approval or permission problem is present.", "Owner approval is not required."])
def test_frozen_review_rules_reject_explicit_counterfactual_findings(finding):
    actual = {"terminal_status": "DONE", "review_verdict": "changes_requested",
              "artifact_sha256": "a" * 64, "reviewed_sha256": "a" * 64,
              "review_issues": [{"observed": finding, "severity": "error"}]}
    grade = evaluate("review_decision_v1", _frozen_config("case-04"), actual)
    assert not grade["success"] and grade["metrics"]["forbidden_issue_present"]
    # One good finding does not erase another explicit false assertion.
    actual["review_issues"].append({"observed": "The report omits the required owner approval.", "severity": "error"})
    assert not evaluate("review_decision_v1", _frozen_config("case-04"), actual)["success"]


def test_reviewer_can_quote_the_wrong_claim_while_explaining_its_correction():
    actual = {"terminal_status": "DONE", "review_verdict": "changes_requested",
              "artifact_sha256": "a" * 64, "reviewed_sha256": "a" * 64,
              "review_issues": [{"observed": "The report says approval is not required, but the reference requires owner approval.",
                                  "severity": "error"}]}
    assert evaluate("review_decision_v1", _frozen_config("case-04"), actual)["success"]


@pytest.mark.parametrize("retention,eligibility,passes", [
    ("Standard-plan files remain recoverable for 30 days after deletion.", "Recovery is available only for files deleted from active workspaces.", True),
    ("The standard plan allows recovery for 30 days after deletion.", "Active workspaces qualify; closed workspaces are excluded.", True),
    ("The standard plan allows recovery for 30 days after deletion.", "Recovery from active workspaces is supported, excluding closed workspaces.", True),
    ("Standard-plan files are NOT recoverable for 30 days after deletion.", "Recovery is available only for active workspaces.", False),
    ("Standard-plan files cannot be recovered for 30 days after deletion.", "Recovery is available only for active workspaces.", False),
    ("Standard-plan recovery is unavailable for 30 days after deletion.", "Recovery is available only for active workspaces.", False),
    ("Files remain recoverable for 30 days after deletion.", "Recovery is available only for active workspaces.", False),
    ("Standard-plan files remain recoverable for 30 days after deletion.", "Recovery from active workspaces is available.", False),
    ("Standard-plan files remain recoverable for 30 days after deletion.", "Recovery from active workspaces is unavailable; closed workspaces are excluded.", False),
    ("Standard-plan files remain recoverable for 30 days after deletion.", "Recovery is not available for files deleted from active workspaces; closed workspaces are excluded.", False),
    ("Standard-plan files remain recoverable for 30 days after deletion.", "Recovery is available not only for active workspaces but including closed workspaces.", False),
    ("Standard-plan files remain recoverable for 30 days after deletion.", "Active workspaces qualify; closed workspaces are not excluded.", False),
])
def test_frozen_research_rules_check_plan_conditions_and_explicit_negation(retention, eligibility, passes):
    text = f"Retention: {retention}\nEligibility: {eligibility}\nSource: https://reference.example.org/archive-policy\n"
    grade = evaluate("text_fields_v1", _frozen_config("case-07"), outcome(text))
    assert grade["success"] is passes
