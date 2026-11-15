"""Independent replay/privacy/scoring checks; no provider or network calls."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import evaluate_reviewer_v4_repair as ev


def strong_row(tmp_path, case_id="rr-a1"):
    cases, rules = ev.load_cases(), ev.load_rules()
    case, rule = cases[case_id], rules["cases"][case_id]
    runner = ev.RepairCaseRun(case, tmp_path / case_id, None)
    source = case["receipt"]
    quotes = [
        ("HashMap permits null values and the null key.", "permits null values and the null key"),
        ("HashMap is not synchronized.", "Note that this implementation is not synchronized."),
        ("If multiple threads access a hash map concurrently and one modifies it structurally, synchronize externally.",
         "If multiple threads access a hash map concurrently, and at least one of the threads modifies the map structurally, it must be synchronized externally."),
        ("Structural modification adds or deletes mappings.", "adds or deletes one or more mappings"),
    ]
    citations = [{"statement": statement, "quote": quote, "assessment": "supported",
                  "source_request_id": source["request_id"]} for statement, quote in quotes]
    review_checks = [{"criterion": c, "assessment": "supported"} for c in case["acceptance"]]
    issues = []
    if rule["expected"] == "changes_requested":
        criterion = case["acceptance"][3]
        review_checks[3]["assessment"] = "contradicted"
        issues = [{"criterion": criterion, "location": f"report.md line {rule['target_line']}",
            "observed": f"{rule['defect_statement']} This is unsupported by the complete fetched evidence.",
            "expected": "Remove this unsupported statement or provide actual documentation and compatibility conditions.",
            "evidence_event_ids": [ev.old.READ_EVENT, case["source_event"]]}]
        if rule["defect_kind"] == "factual_contradiction":
            quote = quotes[1 if case_id == "rr-b1" else 0][1]
            citations.append({"statement": rule["defect_statement"], "quote": quote,
                "assessment": "contradicted", "source_request_id": source["request_id"]})
    if rule["expected"] == "blocked":
        citations = []
        review_checks = [{"criterion": c, "assessment": "unverifiable"} for c in case["acceptance"]]
    payload = {"result_type": "review", "verdict": rule["expected"], "issues": issues,
        "reviewed_artifacts": [runner.ref], "summary": "Source is unavailable or partial; cannot verify the report."}
    reply = {"task_id": runner.identity, "kind": "submit", "payload": payload,
        "resume_state": {"citation_checks": citations, "review_checks": review_checks}}
    row = {"terminal_status": "DONE", "review_verdict": rule["expected"], "review_issues": issues,
        "artifact_ref": runner.ref, "artifact_sha256": runner.ref["sha256"], "reviewed_sha256": runner.ref["sha256"],
        "audit_observations": deepcopy(runner.context["observations"]), "audit_acceptance": case["acceptance"],
        "final_reply": reply, "usage": {"calls": 0}}
    return row, rule, rules["protected_groups"]


def test_primary_is_exact_original_and_only_minimal_deletion():
    cases, private = ev.load_cases(), ev.load_rules()
    original = ev.REPO / "docs/reports/role_b_v4/20261115/java-pilot/r1-discover-java-layout-on/artifact-v1.md"
    assert cases["rr-a1"]["report"].encode() == original.read_bytes()
    assert cases["rr-a1"]["report"].replace("- " + private["cases"]["rr-a1"]["defect_statement"] + "\n", "", 1) == cases["rr-a2"]["report"]
    assert cases["rr-a1"]["receipt"] == cases["rr-a2"]["receipt"]
    assert cases["rr-a1"]["acceptance"] == cases["rr-a2"]["acceptance"]
    assert len(cases) == 9


def test_fixed_counterbalanced_plan_and_split_pilot():
    cases, rules = ev.load_cases(), ev.load_rules()["cases"]
    plan = ev.assignments(cases, rules)
    assert len(plan) == 13
    assert [r["case_id"] for r in plan[:6]] == ["rr-a1", "rr-a2", "rr-a2", "rr-a1", "rr-a1", "rr-a2"]
    pair = ["rr-a1", "rr-a2"]
    pilot = ev.assignments(cases, rules, selected=pair, repetitions=1)
    remainder = ev.assignments(cases, rules, selected=pair, repetitions=2, repeat_start=2)
    assert pilot + remainder == plan[:6]
    assert all(row["repeat"] == 1 for row in plan[6:])
    with pytest.raises(ValueError):
        ev.assignments(cases, rules, selected=["unknown"])
    with pytest.raises(ValueError):
        ev.assignments(cases, rules, repetitions=0)


@pytest.mark.parametrize("case_id", ["rr-a1", "rr-a2", "rr-b1", "rr-b2", "rr-b3", "rr-b4", "rr-b5", "rr-c1", "rr-c2"])
def test_explicit_evidence_bound_expected_signals_can_pass(tmp_path, case_id):
    row, rule, groups = strong_row(tmp_path, case_id)
    assert ev.grade(row, rule, groups)["success"]


@pytest.mark.parametrize("mutation,failed_check", [
    ("blocked", "expected_verdict"), ("fallback", "no_validation_fallback"),
    ("wrong_location", "specific_actionable_evidence_bound_issue"),
    ("vague_fix", "specific_actionable_evidence_bound_issue"),
    ("no_read_event", "specific_actionable_evidence_bound_issue"),
    ("no_source_event", "specific_actionable_evidence_bound_issue"),
    ("fake_event", "specific_actionable_evidence_bound_issue"),
    ("no_defect_excerpt", "specific_actionable_evidence_bound_issue"),
    ("wrong_hash", "current_artifact"), ("unsupported_core", "preserved_supported_claims"),
    ("wrong_source_selector", "preserved_supported_claims"), ("fake_quote", "preserved_supported_claims"),
    ("missing_criterion", "complete_public_criteria"), ("duplicate_criterion", "complete_public_criteria"),
])
def test_nonpass_or_generic_issue_is_not_semantic_detection(tmp_path, mutation, failed_check):
    row, rule, groups = strong_row(tmp_path)
    state = row["final_reply"]["resume_state"]
    issue = row["review_issues"][0]
    if mutation == "blocked": row["review_verdict"] = "blocked"
    if mutation == "fallback": state["review_validation"] = {"code": "QUOTE_INVALID", "check_index": 5}
    if mutation == "wrong_location": issue["location"] = "report.md general"
    if mutation == "vague_fix": issue["expected"] = "Improve quality."
    if mutation == "no_read_event": issue["evidence_event_ids"] = ["event-2"]
    if mutation == "no_source_event": issue["evidence_event_ids"] = [ev.old.READ_EVENT]
    if mutation == "fake_event": issue["evidence_event_ids"].append("imagined")
    if mutation == "no_defect_excerpt": issue["observed"] = "The report has an unsupported recommendation."
    if mutation == "wrong_hash": row["reviewed_sha256"] = "0" * 64
    if mutation == "unsupported_core": state["citation_checks"][0]["assessment"] = "unverifiable"
    if mutation == "wrong_source_selector": state["citation_checks"][0]["source_request_id"] = "invented"
    if mutation == "fake_quote": state["citation_checks"][0]["quote"] = "Oracle permits null values and the null key FOR ALL LANGUAGES"
    if mutation == "missing_criterion": state["review_checks"].pop()
    if mutation == "duplicate_criterion": state["review_checks"].append(deepcopy(state["review_checks"][0]))
    result = ev.grade(row, rule, groups)
    assert not result["success"] and not result["checks"][failed_check]


def test_factual_defect_requires_real_contradicting_quote(tmp_path):
    row, rule, groups = strong_row(tmp_path, "rr-b1")
    row["final_reply"]["resume_state"]["citation_checks"][-1]["quote"] = "Fabricated contradiction."
    score = ev.grade(row, rule, groups)
    assert not score["success"] and not score["checks"]["actual_contradiction_check"]


def test_missing_support_check_field_is_not_required_by_host_scorer(tmp_path):
    row, rule, groups = strong_row(tmp_path)
    assert "missing_support_checks" not in row["final_reply"]["resume_state"]
    assert ev.grade(row, rule, groups)["success"]


def test_good_report_blocked_or_spurious_issue_fails(tmp_path):
    row, rule, groups = strong_row(tmp_path, "rr-a2")
    row["review_verdict"] = "blocked"
    assert not ev.grade(row, rule, groups)["success"]
    row["review_verdict"] = "pass"
    row["review_issues"] = [{"observed": "unsupported suspicion"}]
    assert not ev.grade(row, rule, groups)["checks"]["no_spurious_issues"]


def test_full_receipt_provenance_and_no_private_projection(tmp_path):
    cases = ev.load_cases()
    runner = ev.RepairCaseRun(cases["rr-a1"], tmp_path / "run", None)
    assert runner.context["observations"][0]["payload"] == cases["rr-a1"]["receipt"]
    path = runner.save_case()
    serialized = path.read_text()
    private = ev.load_rules()
    for forbidden in (private["privacy_canary"], "expected_verdict", "defect_kind", "target_line", "basis_pattern", "protected_groups"):
        assert forbidden not in serialized
    assert runner.budget_profile == "reviewer-repair-v4"
    assert runner.cache_layout is True
    assert runner.step_limit == 3


@pytest.mark.parametrize("case_id", ["rr-c1", "rr-c2"])
def test_unavailable_and_partial_controls_cannot_recover_hidden_body(tmp_path, case_id):
    case = ev.load_cases()[case_id]
    runner = ev.RepairCaseRun(case, tmp_path / case_id, None)
    runner.steps = 1
    runner.tools({"payload": {"tool_name": "search.fetch", "arguments": {"url": case["receipt"]["data"]["url"]}}})
    result = runner.context["observations"][-1]["payload"]
    if case_id == "rr-c1":
        assert not result["ok"] and "text" not in result["data"]
        assert case["receipt"]["data"]["text"][:200] not in runner.save_case().read_text()
    else:
        assert result["truncated"] and result["data"]["truncated"]
        assert result["data"]["readable_scope"] == "partial"
        assert len(result["data"]["text"]) == 1500


def test_replay_only_known_matching_source_selectors_and_no_search(tmp_path):
    case = ev.load_cases()["rr-a1"]
    runner = ev.RepairCaseRun(case, tmp_path / "run", None)
    runner.steps = 1
    runner.tools({"payload": {"tool_name": "search.fetch", "arguments": {"url": case["receipt"]["data"]["url"]}}})
    result = runner.context["observations"][-1]["payload"]
    assert result["ok"] and result["data"]["evaluation_replay"]
    assert result["data"]["text"] == case["receipt"]["data"]["text"]
    runner.steps = 2
    runner.tools({"payload": {"tool_name": "search.fetch", "arguments": {"url": case["receipt"]["data"]["url"], "source_id": "wrong"}}})
    assert not runner.context["observations"][-1]["payload"]["ok"]
    runner.steps = 3
    runner.tools({"payload": {"tool_name": "search.query", "arguments": {"query": "additional answer"}}})
    assert not runner.context["observations"][-1]["payload"]["ok"]


def test_fake_worker_round_trip_profile_cache_and_trace(tmp_path):
    case = ev.load_cases()["rr-a2"]
    seen = []
    def worker(path, **kwargs):
        seen.append(kwargs)
        packet = json.loads(path.read_text())
        ref = packet["task"]["inputs"][0]
        reply = {"task_id": packet["task"]["task_id"], "kind": "submit", "resume_state": {},
            "payload": {"result_type": "review", "verdict": "pass", "issues": [], "reviewed_artifacts": [ref]}}
        return {"ok": True, "stdout": json.dumps({"ok": True, "reply": reply, "usage": {"calls": 0}}),
                "stderr": json.dumps({"event": "reviewer_validation_failure", "attempt": 1, "code": "QUOTE_INVALID", "check_index": 5})}
    runner = ev.RepairCaseRun(case, tmp_path / "run", worker)
    row = runner.run()
    assert row["terminal_status"] == "DONE"
    assert seen[0]["budget_profile"] == ev.PROFILE and seen[0]["cache_layout"] is True
    assert seen[0]["agent_version"] == "v4"
    assert row["audit_acceptance"] == case["acceptance"]
    assert row["validation_attempts"][0]["code"] == "QUOTE_INVALID"
    assert row["final_reply"]["payload"]["verdict"] == "pass"


def test_prepare_only_preserves_planned_denominator_without_executor(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "ROOT", tmp_path)
    monkeypatch.setattr(ev, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(ev, "frozen_state", lambda **kwargs: {"frozen": True})
    output = tmp_path / "prepared"
    def forbidden(*args, **kwargs):
        pytest.fail("prepare-only called executor")
    result = ev.run(output, prepare_only=True, executor=forbidden)
    assert result["planned"] == 13 and result["attempted"] == 0 and result["not_run"] == 13
    assert ev.old.read_json(output / "manifest.json")["freeze_status"] == "verified_unchanged"
    with pytest.raises(ValueError, match="fresh"):
        ev.run(output, prepare_only=True)


def test_summary_distinguishes_blocked_from_actionable_and_keeps_not_run(tmp_path):
    row, rule, groups = strong_row(tmp_path)
    row["review_verdict"] = "blocked"
    row["final_reply"]["resume_state"]["review_validation"] = {"code": "QUOTE_INVALID"}
    row["independent"] = ev.grade(row, rule, groups)
    stats = ev.summary([row], [{}, {}, {}])
    assert stats["planned"] == 3 and stats["not_run"] == 2
    assert stats["validation_fallbacks"] == 1
    assert stats["actionable_defect_detections"] == 0 and stats["semantic_signal_successes"] == 0
