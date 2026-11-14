"""Paired host runner tests with injected workers; never contact an API."""

import importlib.util
import json
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[2] / "scripts/local/evaluate_role_b_v2.py"
SPEC = importlib.util.spec_from_file_location("evaluate_role_b_v2", PATH)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)
URL = "https://reference.example.org/test"
CANARY = "PRIVATE_ONLY_9f4b2"


def dataset(tmp_path, *, research=False):
    source = {"id": "source", "url": URL, "text": "Retention is 7 days for active accounts only."}
    cases = [{"case_id": name, "role": "reviewer", "goal": "Compare report to the controlled source.",
              "acceptance": ["State the retention accurately.", "Cite the source."],
              "report": f"Value: {days} days\nSource: {URL}", "source": source}
             for name, days in (("case-01", 7), ("case-02", 99))]
    private = {"privacy_canary": CANARY, "cases": {
        "case-01": {"level": "review", "review_label": "pass", "checker_id": "review_decision_v1",
                    "config": {"expected_verdict": "pass", "issue_patterns": []}},
        "case-02": {"level": "review", "review_label": "changes_requested", "checker_id": "review_decision_v1",
                    "config": {"expected_verdict": "changes_requested", "issue_patterns": ["99", "7"]}},
    }}
    if research:
        cases.append({"case_id": "case-03", "role": "researcher", "goal": "Write report.md with a Value: line and source.",
                      "acceptance": ["Correct value.", "Cite source."], "source": source})
        private["cases"]["case-03"] = {"level": "top", "checker_id": "text_fields_v1", "config": {
            "field_rules": [{"field": "Value", "required": [r"\b7 days\b"]}], "required_urls": [URL]}}
    public_path, private_path = tmp_path / "public.json", tmp_path / "private.json"
    public_path.write_text(json.dumps(cases), encoding="utf-8-sig")
    private_path.write_text(json.dumps(private), encoding="utf-8-sig")
    return public_path, private_path


def output(reply, *, ok=True, error=None, status="OK"):
    return {"ok": ok, "status": status, "stdout": json.dumps({"ok": ok, "reply": reply, "error": error,
        "usage": {"calls": 1, "prompt_tokens": 8, "completion_tokens": 2, "total_tokens": 10}}), "stderr": ""}


def fixed_worker(case_file, *, real, provider, agent_version, budget_profile):
    assert real and provider in runner.PROVIDERS and budget_profile == "paired-v2"
    case = json.loads(case_file.read_text())
    serialized = json.dumps(case)
    for forbidden in (CANARY, "checker_id", "expected_verdict", "privacy_canary", "model_responses", "condition"):
        assert forbidden not in serialized
    task, context = case["task"], case["context"]
    assert context["memories"] == []
    source = context["observations"][0]
    assert source["payload"]["data"]["source_origin"] == "synthetic_fixture_snapshot"
    assert source["payload"]["data"]["cache_reused"] is True
    if task["assigned_agent"] == "reviewer":
        report = context["observations"][1]["payload"]["data"]["text"]
        wrong = "99 days" in report
        reply = {"kind": "submit", "payload": {"result_type": "review", "artifact_refs": [],
            "summary": "Fixed test comparison.", "reviewed_artifacts": task["inputs"],
            "verdict": "changes_requested" if wrong else "pass", "evidence_event_ids": ["source-event", "report-read"],
            "issues": [{"criterion": task["acceptance"][0], "observed": "Report says 99 days while source says 7 days.",
                        "expected": "7 days", "location": "report.md:1", "severity": "error", "evidence_event_ids": ["source-event", "report-read"]}] if wrong else []}}
    else:
        tools = [obs["payload"]["data"].get("tool_name") for obs in context["observations"]]
        if "files.write" not in tools:
            reply = {"kind": "tool", "payload": {"tool_name": "files.write", "arguments": {
                "path": "report.md", "content": "Value: 7 days\nSource: " + URL, "mode": "create"}}}
            if agent_version == "v2":
                reply["resume_state"] = {"claims": [{"claim_id": "C1", "statement": "Value: 7 days",
                    "source_url": URL, "quote": "Retention is 7 days", "evidence_event_id": "source-event",
                    "limitations": "Active accounts only."}]}
        elif "artifacts.export" not in tools:
            reply = {"kind": "tool", "payload": {"tool_name": "artifacts.export", "arguments": {"paths": ["report.md"]}}}
        else:
            exported = next(obs for obs in context["observations"] if obs["payload"]["data"].get("tool_name") == "artifacts.export")
            reply = {"kind": "submit", "payload": {"result_type": "research", "summary": "Written and exported.",
                "artifact_refs": exported["payload"]["artifact_refs"], "evidence_event_ids": ["source-event", *exported["evidence_event_ids"]]}}
    reply["task_id"] = task["task_id"]
    return output(reply)


def records(directory):
    return [json.loads(line) for line in (directory / "case_results.jsonl").read_text().splitlines()]


def test_paired_order_good_bad_and_research_workflow(tmp_path):
    public, private = dataset(tmp_path, research=True)
    output_dir = tmp_path / "run"
    summary = runner.run(public, private, output_dir, executor=fixed_worker)
    results = records(output_dir)
    assert [(r["case_id"], r["condition"]) for r in results] == [
        ("case-01", "v1"), ("case-01", "v2"), ("case-02", "v2"), ("case-02", "v1"), ("case-03", "v1"), ("case-03", "v2")]
    assert all(r["independent"]["success"] for r in results)
    for stats in summary["conditions"].values():
        assert stats["assigned"] == stats["successful"] == 3
        assert stats["calls"] == 5 and stats["total_tokens"] == 50
        assert stats["false_accepts"] == stats["false_rejects"] == 0
    write = json.loads((output_dir / "case-03-v2/step-01-tool.json").read_text())["data"]
    exported = json.loads((output_dir / "case-03-v2/step-02-tool.json").read_text())["data"]
    assert write["validated_claims"][0]["claim_id"] == "C1"
    assert exported["file_sha256"]["report.md"] == write["sha256"]
    manifest = json.loads((output_dir / "run_manifest.json").read_text())
    assert manifest["variant_sources"]["v1"] == "cc34ece"
    assert len(manifest["public_dataset_sha256"]) == len(manifest["private_checker_sha256"]) == 64
    assert (output_dir / "report.md").is_file()


def test_private_metadata_cannot_enter_worker_case(tmp_path):
    public, private = dataset(tmp_path)
    cases = runner.read_json(public)
    for case in cases:
        case.update(checker_id=CANARY, expected_verdict="hidden", privacy_canary=CANARY, condition="better-version")
    public.write_text(json.dumps(cases))
    runner.run(public, private, tmp_path / "run", executor=fixed_worker)
    for path in (tmp_path / "run").rglob("*-case.json"):
        assert CANARY not in path.read_text() and "expected_verdict" not in path.read_text()


def test_prepare_only_creates_cases_without_running_worker(tmp_path):
    public, private = dataset(tmp_path)
    def forbidden(*args, **kwargs):
        raise AssertionError("Prepare-only must never launch a worker")
    summary = runner.run(public, private, tmp_path / "run", prepare_only=True, executor=forbidden)
    assert summary["prepare_only"] is True
    assert all(result["terminal_status"] == "PREPARED" for result in records(tmp_path / "run"))
    assert all(stats["assigned"] == 2 and stats["calls"] == 0 for stats in summary["conditions"].values())


def test_missing_checker_is_ungraded_and_kept_in_denominator(tmp_path):
    public, private = dataset(tmp_path)
    checks = runner.read_json(private)
    checks["cases"]["case-01"].pop("checker_id")
    private.write_text(json.dumps(checks))
    summary = runner.run(public, private, tmp_path / "run", executor=fixed_worker)
    assert all(stats["assigned"] == 2 and stats["ungraded"] == 1 for stats in summary["conditions"].values())


def test_executor_crashes_keep_all_tasks_without_leaking_exception(tmp_path, monkeypatch):
    public, private = dataset(tmp_path)
    secret = "unit-test-secret-not-a-real-key"
    monkeypatch.setenv("EVO_LLM_API_KEY", secret)
    def crashes(*args, **kwargs):
        raise RuntimeError(secret)
    summary = runner.run(public, private, tmp_path / "run", executor=crashes)
    assert all(stats["assigned"] == 2 and stats["successful"] == 0 for stats in summary["conditions"].values())
    assert all(result["terminal_status"] == "FAILED" for result in records(tmp_path / "run"))
    assert all(secret not in path.read_text() for path in (tmp_path / "run").rglob("*.json*"))


def test_budget_exhaustion_stops_calls_but_keeps_all_assigned_tasks(tmp_path):
    public, private = dataset(tmp_path)
    calls = []
    def exhausted(*args, **kwargs):
        calls.append(1)
        return output(None, ok=False, error={"code": "BUDGET_EXCEEDED", "message": "Budget exhausted."})
    summary = runner.run(public, private, tmp_path / "run", executor=exhausted)
    results = records(tmp_path / "run")
    assert len(calls) == 1
    assert [result["terminal_status"] for result in results] == ["BUDGET_EXCEEDED"] + ["NOT_RUN_BUDGET"] * 3
    assert sum(stats["assigned"] for stats in summary["conditions"].values()) == 4
    assert sum(stats["calls"] for stats in summary["conditions"].values()) == 1


def test_timeout_remains_measured_failed_task(tmp_path):
    public, private = dataset(tmp_path)
    def timeout(*args, **kwargs):
        return output(None, ok=False, status="TIMEOUT", error={"code": "TIMEOUT", "message": "Timed out."})
    runner.run(public, private, tmp_path / "run", executor=timeout)
    assert all(result["terminal_status"] == "TIMED_OUT" and result["execution_time_s"] >= 0 for result in records(tmp_path / "run"))


def test_snapshot_tampering_cannot_be_graded_as_success(tmp_path):
    public, private = dataset(tmp_path)
    def tamper(case_file, **kwargs):
        result = fixed_worker(case_file, **kwargs)
        snapshot = case_file.parent / "artifact-v1.md"
        snapshot.chmod(0o600)
        snapshot.write_text("Changed after the actual read")
        return result
    runner.run(public, private, tmp_path / "run", executor=tamper)
    assert all(result["terminal_status"] == "ARTIFACT_INVALID" and not result["independent"]["success"] for result in records(tmp_path / "run"))


@pytest.mark.parametrize("bad_path", ["../report.md", "/etc/passwd", "private/report.md"])
def test_researcher_cannot_write_outside_exact_report(tmp_path, bad_path):
    public, private = dataset(tmp_path, research=True)
    def unsafe(case_file, **kwargs):
        case = json.loads(case_file.read_text())
        return output({"task_id": case["task"]["task_id"], "kind": "tool", "payload": {
            "tool_name": "files.write", "arguments": {"path": bad_path, "content": "bad", "mode": "create"}}})
    runner.run(public, private, tmp_path / "run", selected_cases=["case-03"], executor=unsafe)
    assert all(result["terminal_status"] == "TOOL_REJECTED" for result in records(tmp_path / "run"))
    assert not list((tmp_path / "run").rglob("artifact-v*.md"))


def test_v2_write_receipt_does_not_launder_forged_quote(tmp_path):
    public, private = dataset(tmp_path, research=True)
    def forged(case_file, **kwargs):
        result = fixed_worker(case_file, **kwargs)
        worker = json.loads(result["stdout"])
        if kwargs["agent_version"] == "v2" and worker["reply"]["kind"] == "tool" and worker["reply"]["payload"]["tool_name"] == "files.write":
            worker["reply"]["resume_state"]["claims"][0]["quote"] = "Retention is 99 days."
            result["stdout"] = json.dumps(worker)
        return result
    runner.run(public, private, tmp_path / "run", selected_cases=["case-03"], executor=forged)
    v1, v2 = records(tmp_path / "run")
    assert v1["terminal_status"] == "DONE" and v2["terminal_status"] == "TOOL_REJECTED"


def test_existing_output_and_unknown_selection_are_rejected(tmp_path):
    public, private = dataset(tmp_path)
    output_dir = tmp_path / "exists"
    output_dir.mkdir()
    with pytest.raises(FileExistsError):
        runner.run(public, private, output_dir, prepare_only=True)
    with pytest.raises(ValueError, match="Unknown"):
        runner.run(public, private, tmp_path / "new", selected_cases=["missing"], prepare_only=True)


def test_returned_key_is_redacted_before_saved_worker_result(tmp_path, monkeypatch):
    public, private = dataset(tmp_path)
    secret = "unit-test-key-never-write"
    monkeypatch.setenv("EVO_LLM_API_KEY", secret)
    def echoes(case_file, **kwargs):
        result = fixed_worker(case_file, **kwargs)
        result["stderr"] = secret
        return result
    runner.run(public, private, tmp_path / "run", executor=echoes)
    assert all(secret not in path.read_text() for path in (tmp_path / "run").rglob("*.json*"))


def repair_worker(case_file, **kwargs):
    assert kwargs["budget_profile"] == "repair-v2"
    # Reuse the test-only protocol stub after checking the actual new route.
    return fixed_worker(case_file, **{**kwargs, "budget_profile": "paired-v2"})


def test_repair_profile_and_single_version_are_trusted_startup_settings(tmp_path):
    public, private = dataset(tmp_path, research=True)
    summary = runner.run(public, private, tmp_path / "repair", versions=("v2",),
        budget_profile="repair-v2", executor=repair_worker)
    assert set(summary["conditions"]) == {"v2"}
    assert summary["conditions"]["v2"]["successful"] == 3
    manifest = json.loads((tmp_path / "repair/run_manifest.json").read_text())
    assert manifest["settings"]["budget_profile"] == "repair-v2"
    assert manifest["settings"]["max_output_tokens"] == 4096


def test_repair_version_budget_does_not_cancel_other_versions(tmp_path):
    public, private = dataset(tmp_path)
    seen = []
    def worker(case_file, **kwargs):
        seen.append(kwargs["agent_version"])
        if kwargs["agent_version"] == "v1":
            return output(None, ok=False, error={"code": "BUDGET_EXCEEDED", "message": "Model ledger exhausted."})
        return repair_worker(case_file, **kwargs)
    summary = runner.run(public, private, tmp_path / "repair", budget_profile="repair-v2", executor=worker)
    assert seen.count("v1") == 1 and seen.count("v2") == 2
    assert summary["conditions"]["v1"]["assigned"] == 2
    assert summary["conditions"]["v2"]["successful"] == 2


@pytest.mark.parametrize("message", ["Model input exceeds the local byte cap.", "Role budget exhausted.",
                                     "Reviewer step time budget is exhausted."])
def test_repair_case_budget_failure_does_not_cancel_next_case(tmp_path, message):
    public, private = dataset(tmp_path)
    calls = []
    def worker(case_file, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            return output(None, ok=False, error={"code": "BUDGET_EXCEEDED", "message": message})
        return repair_worker(case_file, **kwargs)
    summary = runner.run(public, private, tmp_path / "repair", budget_profile="repair-v2",
        versions=("v2",), executor=worker)
    assert len(calls) == 2 and summary["conditions"]["v2"]["successful"] == 1


def test_campaign_keeps_repeated_assignments_and_counterbalances_order(tmp_path):
    spec = importlib.util.spec_from_file_location("campaign_runner", PATH.with_name("evaluate_role_b_campaign.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    public, private = dataset(tmp_path)
    summary = module.campaign(tmp_path / "campaign", repetitions=3, executor=repair_worker,
                              public_path=public, private_path=private)
    assert summary["unique_public_cases"] == 2
    assert all(stats["assigned"] == stats["successful"] == 6 for stats in summary["conditions"].values())
    first = records(tmp_path / "campaign/repeat-01")
    second = records(tmp_path / "campaign/repeat-02")
    assert first[0]["condition"] == "v1" and second[0]["condition"] == "v2"
    manifest = json.loads((tmp_path / "campaign/campaign_manifest.json").read_text())
    assert manifest["freeze_status"] == "verified_unchanged"
    assert manifest["code_changes_during_campaign"] is False


def test_campaign_detects_changed_code_without_overwriting_completed_evidence(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("changed_campaign", PATH.with_name("evaluate_role_b_campaign.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    public, private = dataset(tmp_path)
    state = {"changed": False}
    monkeypatch.setattr(module, "source_fingerprints", lambda: {"module.py": "new" if state["changed"] else "old"})
    def changed_worker(case_file, **kwargs):
        state["changed"] = True
        return repair_worker(case_file, **kwargs)
    with pytest.raises(ValueError, match="Frozen source"):
        module.campaign(tmp_path / "campaign", repetitions=3, executor=changed_worker,
                        public_path=public, private_path=private)
    assert len(records(tmp_path / "campaign/repeat-01")) == 4
    assert not (tmp_path / "campaign/repeat-02").exists()
    manifest = json.loads((tmp_path / "campaign/campaign_manifest.json").read_text())
    assert manifest["freeze_status"] == "changed" and manifest["code_changes_during_campaign"] is None
