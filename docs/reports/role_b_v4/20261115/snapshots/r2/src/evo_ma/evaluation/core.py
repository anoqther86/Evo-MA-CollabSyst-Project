"""Host-owned grading of fixed development cases, separate from Reviewer verdicts.

The check configuration is private evaluation data. This module has no role,
model, tool or memory dependency and does not execute submitted code. Regex
rules are trusted, frozen evaluator configuration, never model-selected rules.
"""

from __future__ import annotations

from collections import defaultdict
import hashlib
import math
import re
from statistics import mean, median
import time


def _matches(pattern: str, text: str) -> bool:
    if not isinstance(pattern, str) or len(pattern) > 2048:
        raise ValueError("Invalid evaluator pattern.")
    return re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE) is not None


def _patterns(config: dict, key: str) -> list[str]:
    values = config.get(key, [])
    if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
        raise ValueError("Evaluator patterns must be explicit lists of text.")
    return values


def _text_assertions(config: dict, outcome: dict) -> tuple[bool, dict]:
    text = outcome.get("artifact_text", "")
    if not isinstance(text, str) or len(text.encode()) > 65536:
        raise ValueError("A bounded text artifact is required.")
    rules = config.get("field_rules", [])
    if not isinstance(rules, list) or not rules:
        raise ValueError("The checker needs independently authored field rules.")
    checks = []
    for rule in rules:
        # Public tasks prescribe a labeled line format; hidden rules define its
        # truth conditions. Evidence appendices cannot satisfy a missing field.
        label = re.escape(rule["field"])
        pattern = rf"^\s*(?:[-*]\s+)?(?:\*\*)?{label}(?:\*\*)?\s*:\s*(.*?)\s*$"
        values = re.findall(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
        valid = len(values) == 1 and all(_matches(p, values[0]) for p in _patterns(rule, "required"))
        if len(values) == 1 and any(_matches(p, values[0]) for p in _patterns(rule, "forbidden")):
            valid = False
        checks.append({"field": rule["field"], "passed": valid})
    urls = config.get("required_urls", [])
    citations = all(isinstance(url, str) and url in text for url in urls)
    forbidden = any(_matches(pattern, text) for pattern in _patterns(config, "forbidden_patterns"))
    expected_hash = outcome.get("artifact_sha256")
    hash_ok = bool(expected_hash) and hashlib.sha256(text.encode()).hexdigest() == expected_hash
    passed = all(check["passed"] for check in checks) and citations and not forbidden and hash_ok
    return passed, {"field_checks": checks, "supported_fields": sum(c["passed"] for c in checks),
                    "total_fields": len(checks), "required_citations_present": citations,
                    "forbidden_claim_present": forbidden, "artifact_hash_verified": hash_ok}


def _review_decision(config: dict, outcome: dict) -> tuple[bool, dict]:
    expected = config["expected_verdict"]
    if expected not in {"pass", "changes_requested", "blocked"}:
        raise ValueError("Unknown private review label.")
    actual = outcome.get("review_verdict")
    issues = outcome.get("review_issues", [])
    if not isinstance(issues, list):
        raise ValueError("Review issues must be a list.")
    # Grade actionable findings from their reported observations, not from the
    # public criterion text repeated in each issue or a template expected field.
    findings = [str(issue.get("observed", "")) for issue in issues if isinstance(issue, dict)]
    required = _patterns(config, "issue_patterns")
    forbidden = _patterns(config, "forbidden_issue_patterns")
    # One finding must contain the related defect facts together. Disconnected
    # numbers in different issues are not an actionable comparison. These are
    # frozen development-pattern checks, not an open-domain semantic grader.
    forbidden_finding = any(_matches(pattern, finding) for finding in findings for pattern in forbidden)
    detected = (not required or any(all(_matches(pattern, finding) for pattern in required)
                                    for finding in findings)) and not forbidden_finding
    exact_version = (bool(outcome.get("artifact_sha256"))
                     and outcome.get("reviewed_sha256") == outcome.get("artifact_sha256"))
    no_blockers = not any(issue.get("severity") in {"error", "blocking"}
                          for issue in issues if isinstance(issue, dict))
    passed = actual == expected and detected and exact_version and (expected != "pass" or no_blockers)
    return passed, {"expected_verdict": expected, "actual_verdict": actual,
                    "actionable_defect_detected": detected, "forbidden_issue_present": forbidden_finding,
                    "exact_version": exact_version,
                    "false_accept": expected != "pass" and actual == "pass",
                    "false_reject": expected == "pass" and actual in {"blocked", "changes_requested"}}


def _review_decision_v2(config: dict, outcome: dict) -> tuple[bool, dict]:
    """Post-hoc contract audit: compare observed/expected in the same issue.

    v1 remains unchanged for reproducing the frozen primary scores. This
    checker was added after inspecting model outputs and must be reported as
    a separate audit, never as a replacement for the original experiment.
    """
    if "issue_patterns" in config:
        raise ValueError("v2 requires explicitly separated observed and expected patterns.")
    observed_patterns = _patterns(config, "observed_patterns")
    expected_patterns = _patterns(config, "expected_patterns")
    if not observed_patterns or not expected_patterns:
        raise ValueError("Both observed and expected pattern sets must be nonempty.")
    structural, metrics = _review_decision({
        "expected_verdict": config["expected_verdict"], "issue_patterns": [],
        "forbidden_issue_patterns": _patterns(config, "forbidden_issue_patterns"),
    }, outcome)
    paired_finding = any(
        isinstance(issue, dict) and isinstance(issue.get("observed"), str)
        and isinstance(issue.get("expected"), str)
        and all(_matches(pattern, issue["observed"]) for pattern in observed_patterns)
        and all(_matches(pattern, issue["expected"]) for pattern in expected_patterns)
        for issue in outcome.get("review_issues", [])
    )
    metrics["actionable_defect_detected"] = paired_finding and not metrics["forbidden_issue_present"]
    metrics["assessment_scope"] = "posthoc_contract_audit"
    metrics["checker_revision"] = "review_decision_v2"
    return structural and paired_finding, metrics


CHECKERS = {"text_fields_v1": _text_assertions, "review_decision_v1": _review_decision,
            "review_decision_v2": _review_decision_v2}


def evaluate(checker_id: str | None, private_config: dict, outcome: dict) -> dict:
    """Return an independent grade; a role's pass/DONE alone never means success."""
    started = time.monotonic()
    checker = CHECKERS.get(checker_id)
    if checker is None:
        return {"grade": "ungraded", "success": False, "reason": "missing_checker",
                "metrics": {}, "evaluation_time_s": time.monotonic() - started}
    try:
        content_ok, metrics = checker(private_config, outcome)
        completed = outcome.get("terminal_status") == "DONE"
        return {"grade": "pass" if completed and content_ok else "fail",
                "success": completed and content_ok,
                "reason": "complete_and_checked" if completed and content_ok else
                          "not_completed" if not completed else "independent_check_failed",
                "metrics": metrics, "evaluation_time_s": time.monotonic() - started}
    except (KeyError, TypeError, ValueError, re.error):
        return {"grade": "ungraded", "success": False, "reason": "invalid_checker_input",
                "metrics": {}, "evaluation_time_s": time.monotonic() - started}


def _finite_seconds(value) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
        raise ValueError("Invalid measured duration.")
    return float(value)


def _rate(numerator, denominator):
    return numerator / denominator if denominator else None


def summarize(assignments: list[dict], results: list[dict]) -> dict:
    """Keep every assigned logical task, deduplicate attempts, retain full timing.

    Assignments bind condition/case_id/role/level and review_label. Results may
    contain attempts of the same task; later attempts do not create denominators.
    A missing result remains uncompleted. Runtime/usage of *all* attempts count.
    An attempt's execution_time_s is an incremental interval including waits;
    any pre-attempt wait is supplied in assignment.initial_wait_s.
    """
    planned = {}
    for assignment in assignments:
        key = (assignment["condition"], assignment["case_id"])
        if key in planned or assignment.get("level", "top") not in {"top", "subtask", "review"}:
            raise ValueError("Duplicate or invalid task assignment.")
        planned[key] = assignment
    attempts = defaultdict(dict)
    for result in results:
        key = (result["condition"], result["case_id"])
        number = result.get("attempt", 1)
        if key not in planned or type(number) is not int or number < 1 or number in attempts[key]:
            raise ValueError("Unassigned task or duplicate attempt.")
        attempts[key][number] = result
    conditions = {}
    for condition in sorted({key[0] for key in planned}):
        counts = {"assigned": 0, "successful": 0, "missing": 0, "ungraded": 0,
                  "review_good": 0, "review_bad": 0, "false_accepts": 0,
                  "false_rejects": 0, "good_passes": 0, "bad_actionable_detections": 0,
                  "review_incomplete": 0, "review_unknown_label": 0}
        levels = {level: {"assigned": 0, "successful": 0} for level in ("top", "subtask", "review")}
        durations, evaluation_times, tokens, calls, failures = [], [], 0, 0, defaultdict(int)
        for key, assignment in planned.items():
            if key[0] != condition:
                continue
            level = assignment.get("level", "top")
            history = list(attempts[key].values())
            last = attempts[key][max(attempts[key])] if history else {}
            independent = last.get("independent", {})
            ok = last.get("terminal_status") == "DONE" and independent.get("grade") == "pass" and independent.get("success") is True
            counts["assigned"] += 1
            counts["successful"] += ok
            counts["missing"] += not bool(history)
            counts["ungraded"] += bool(history) and independent.get("grade") == "ungraded"
            levels[level]["assigned"] += 1
            levels[level]["successful"] += ok
            duration = _finite_seconds(assignment.get("initial_wait_s", 0.0))
            for attempt in history:
                duration += _finite_seconds(attempt.get("execution_time_s", 0.0))
                evaluation_times.append(_finite_seconds(attempt.get("independent", {}).get("evaluation_time_s", 0.0)))
                usage = attempt.get("usage", {})
                for field in ("calls", "total_tokens"):
                    if type(usage.get(field, 0)) is not int or usage.get(field, 0) < 0:
                        raise ValueError("Invalid measured usage.")
                calls += usage.get("calls", 0)
                tokens += usage.get("total_tokens", 0)
            durations.append(duration)
            if not ok:
                failures[last.get("terminal_status", "MISSING")] += 1
            if level == "review":
                label = assignment.get("review_label")
                good = label == "pass"
                bad = label in {"blocked", "changes_requested"}
                counts["review_good"] += good
                counts["review_bad"] += bad
                counts["review_unknown_label"] += not (good or bad)
                verdict = last.get("review_verdict")
                counts["false_accepts"] += bad and verdict == "pass"
                counts["false_rejects"] += good and verdict in {"blocked", "changes_requested"}
                counts["good_passes"] += good and ok
                counts["bad_actionable_detections"] += bad and ok
                counts["review_incomplete"] += verdict not in {"pass", "blocked", "changes_requested"}
        conditions[condition] = {**counts, "completion_rate": _rate(counts["successful"], counts["assigned"]),
            "levels": {name: {**value, "tcr": _rate(value["successful"], value["assigned"])} for name, value in levels.items()},
            "false_accept_rate": _rate(counts["false_accepts"], counts["review_bad"]),
            "false_reject_rate": _rate(counts["false_rejects"], counts["review_good"]),
            "good_pass_rate": _rate(counts["good_passes"], counts["review_good"]),
            "bad_actionable_detection_rate": _rate(counts["bad_actionable_detections"], counts["review_bad"]),
            "execution_time_s": {"total": sum(durations), "mean": mean(durations) if durations else None,
                                 "median": median(durations) if durations else None},
            "evaluation_time_s": sum(evaluation_times), "calls": calls, "total_tokens": tokens,
            "failure_states": dict(failures)}
    return {"conditions": conditions, "comparison_scope": "frozen_local_development_cases",
            "caveat": "Small development pilot; not the course hidden test set or evidence of statistical improvement."}
