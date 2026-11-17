"""Explicit provider continuation preserves evidence and consumes one durable retry."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import evaluate_research_recovery_v42 as recovery
import provider_recovery_v42 as provider
from evo_ma.contracts import ModelUsage, TaskInput, canonical_json
from evo_ma.providers.budgeted import BudgetLedger
from evo_ma.providers.profiles import select_profile


@pytest.fixture
def failed(tmp_path, monkeypatch):
    app = recovery.application
    root = tmp_path / "reports"
    old = root / "first"
    old.mkdir(parents=True)
    control = tmp_path / "control"
    profile = select_profile("deepseek", "v4", recovery.PROFILE)
    monkeypatch.setattr(app, "ROOT", root)
    monkeypatch.setattr(app, "PROFILE", recovery.PROFILE)
    monkeypatch.setattr(app, "SCOPE", "group:role-b-v42-research-recovery")
    monkeypatch.setattr(app, "LEDGER", control / profile.ledger_filename)
    monkeypatch.setattr(app, "execute", lambda *a, **k: pytest.fail("No API in offline recovery tests"))
    run = recovery.ResearchRecoveryRun(recovery._old_cases()["app-csv"], old / "role")
    run.steps = 2
    run.context["observations"].append(app.old.observe(app.old.receipt("source1", {
        "tool_name": "search.fetch", "source_id": "source1", "url": "https://docs.example.org/api", "text": "Actual source.",
        "status": "fetched"}), "source-event"))
    run.context["resume_state"] = {"requirements_state": {"fingerprint": run.fingerprint()}, "search_plan": "Keep actual evidence."}
    run.save_case()
    run.last_reply = {"task_id": run.identity, "kind": "fail", "payload": {"error_code": "MODEL_ERROR",
        "message": "Provider request failed or returned invalid JSON; reservation retained.", "recoverable": False},
        "resume_state": deepcopy(run.context["resume_state"])}
    run.usage = {"calls": 3, "prompt_tokens": 30, "completion_tokens": 15, "total_tokens": 45}
    ledger = BudgetLedger(app.LEDGER, profile.limits, profile.binding())
    metadata = {"agent_version": "v4", "provider_route": "deepseek",
        "generation_parameters": profile.binding()["routes"]["deepseek"]["generation_parameters"]}
    records = []
    for status in ("ok", "invalid_or_failed_response"):
        request_id = ledger.reserve(100, "deepseek", profile.model, metadata)
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        cache = {"status": "unknown", "hit_tokens": None, "miss_tokens": None, "cached_tokens": None, "prompt_tokens": 10}
        ledger.finish(request_id, status, ModelUsage(calls=1, **usage), provider_usage=usage, cache_usage=cache)
        records.append({"request_id": request_id, "status": status, "provider_usage": usage, "cache_usage": cache})
    run.cache_records = deepcopy(records)
    output = {"ok": True, "error": None, "reply": run.last_reply,
        "usage": {"calls": 2, "prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}}
    witness = {"ok": False, "status": "FAILED", "exit_code": 1, "truncated": False,
        "stdout": json.dumps(output), "cache_usage": records,
        "stderr": json.dumps({"event": "provider_cache_usage", "cache_usage": records}) + "\n"}
    app.old.write_json(run.directory / "step-02-result.json", witness)
    run.started = time.monotonic() - 50
    run.checkpoint("FAILED")
    app.old.write_json(old / "manifest.json", {"profile": recovery.PROFILE, "case": "app-csv", "mode": "research",
        "freeze_status": "verified_unchanged", "freeze": {"image_sha256": "a" * 64}})
    return app, run, witness


def restore(failed, suffix="resumed"):
    app, original, _ = failed
    return provider.restore_provider_failure(app, recovery.ResearchRecoveryRun, original.directory,
        app.ROOT / suffix, case_id="app-csv", current_freeze={"image_sha256": "b" * 64})


def rewrite(app, path, mutate):
    data = app.old.read_json(path)
    mutate(data)
    app.old.write_json(path, data)


def test_resume_keeps_original_failure_sources_identity_usage_budget_and_new_image_lineage(failed):
    app, original, _ = failed
    files = {p: p.read_bytes() for p in original.directory.parent.rglob("*") if p.is_file()}
    ledger = app.LEDGER.read_bytes()
    resumed, lineage = restore(failed)
    assert resumed.task == original.task and resumed.identity == original.identity
    assert resumed.context["observations"] == original.context["observations"]
    assert resumed.context["resume_state"] == original.context["resume_state"]
    assert resumed.context["remaining_budget"] == original.context["remaining_budget"]
    assert resumed.last_reply == original.last_reply and not resumed.last_reply["payload"]["recoverable"]
    assert resumed.usage == original.usage and resumed.steps == original.steps
    assert resumed.step_limit == 16 and resumed.time_limit == 1200
    assert time.monotonic() - resumed.started >= 50
    assert resumed.context["messages"][-1]["sender"] == "coordinator"
    assert resumed.action_recovery_count == 1 and resumed.action_failure_history[-1]["error_code"] == "MODEL_ERROR"
    assert resumed.action_failure_history[-1]["original_recoverable"] is False
    assert lineage["old_image_sha256"] == "a" * 64 and lineage["new_image_sha256"] == "b" * 64
    assert app.LEDGER.read_bytes() == ledger
    assert all(path.read_bytes() == raw for path, raw in files.items())
    assert app.old.read_json(Path(lineage["control_marker"]))["status"] == "reserved"
    # The next ordinary step consumes its next original slot; nothing is refilled.
    resumed.steps += 1
    resumed.save_case()
    assert resumed.context["remaining_budget"]["steps_remaining"] == 14
    assert resumed.context["remaining_budget"]["remaining_seconds"] < 1150


def test_original_checkpoint_cannot_be_branched_for_a_second_provider_retry(failed):
    restore(failed)
    with pytest.raises(FileExistsError):
        restore(failed, "second-branch")
    app, _, _ = failed
    assert len(list((app.LEDGER.parent / "provider-retries").glob("*.json"))) == 1


@pytest.mark.parametrize("fault", ["request", "status", "telemetry", "successful_model_fail", "truncated",
    "critic", "executed_tool", "context_changed", "unverified_manifest", "case", "budget", "history", "existing_retry",
    "refunded_usage", "missing_request_history", "wrong_profile"])
def test_invalid_or_already_executed_steps_never_receive_a_retry_marker(failed, fault):
    app, run, witness = failed
    checkpoint = run.directory / "checkpoint.json"
    if fault == "request":
        witness["cache_usage"][-1]["request_id"] = "unknown-request"
        witness["stderr"] = json.dumps({"event": "provider_cache_usage", "cache_usage": witness["cache_usage"]})
    elif fault == "status":
        rewrite(app, app.LEDGER, lambda data: data["calls"][-1].update(status="timeout_unknown_charge"))
    elif fault == "telemetry":
        witness["stderr"] = ""
    elif fault == "successful_model_fail":
        witness["cache_usage"][-1]["status"] = "ok"
    elif fault == "truncated":
        witness["truncated"] = True
    elif fault == "critic":
        witness["stderr"] += json.dumps({"event": "researcher_proposal_audit", "verdict": "unavailable"}) + "\n"
    elif fault == "executed_tool":
        app.old.write_json(run.directory / "step-02-tool.json", {"ok": True})
    elif fault == "context_changed":
        rewrite(app, checkpoint, lambda data: data["state"]["context"]["resume_state"].update(extra="changed"))
    elif fault == "unverified_manifest":
        rewrite(app, run.directory.parent / "manifest.json", lambda data: data.update(freeze_status="pending"))
    elif fault == "case":
        rewrite(app, checkpoint, lambda data: data["state"]["public"].update(case_id="other"))
    elif fault == "budget":
        rewrite(app, checkpoint, lambda data: data["state"].update(steps=16))
    elif fault == "history":
        rewrite(app, checkpoint, lambda data: data["state"].update(action_recovery_count=1))
    elif fault == "existing_retry":
        rewrite(app, checkpoint, lambda data: data["state"].update(action_recovery_count=1,
            action_failure_history=[{"continued": True, "recovery_kind": provider.RECOVERY_KIND}]))
    elif fault == "refunded_usage":
        rewrite(app, checkpoint, lambda data: data["state"]["usage"].update(calls=0))
    elif fault == "missing_request_history":
        rewrite(app, checkpoint, lambda data: data["state"].update(cache_records=[]))
    else:
        rewrite(app, app.LEDGER, lambda data: data["binding"].update(profile="application-repair-v4"))
    app.old.write_json(run.directory / "step-02-result.json", witness)
    with pytest.raises((ValueError, TypeError)):
        restore(failed)
    assert not (app.LEDGER.parent / "provider-retries").exists()


def test_full_shared_ledger_is_not_refunded_or_replaced(failed):
    app, run, _ = failed
    profile = select_profile("deepseek", "v4", recovery.PROFILE)
    ledger = BudgetLedger(app.LEDGER, profile.limits, profile.binding())
    data = ledger._read()
    for _ in range(48):
        ledger.reserve(100, "deepseek", profile.model, data["calls"][0]["metadata"])
    before = app.LEDGER.read_bytes()
    with pytest.raises(ValueError, match="50-attempt"):
        restore(failed)
    assert app.LEDGER.read_bytes() == before


def test_cli_saves_old_and_new_manifests_and_uses_normal_same_task_run(failed, monkeypatch, capsys):
    app, original, _ = failed
    current = {"image_sha256": "b" * 64, "files": {"controller.py": "c" * 64}}
    seen = []
    def finish_without_provider(self):
        seen.append(self)
        return {"terminal_status": "DONE", "usage": deepcopy(self.usage)}
    monkeypatch.setattr(recovery.ResearchRecoveryRun, "run", finish_without_provider)
    assert provider.main(["--mode", "research", "--case", "app-csv", "--resume-from", str(original.directory),
        "--output", str(app.ROOT / "cli"), "--retry-provider"], app=app,
        runner_type=recovery.ResearchRecoveryRun, freeze=lambda: deepcopy(current)) == 0
    output = json.loads(capsys.readouterr().out)
    manifest = app.old.read_json(app.ROOT / "cli/manifest.json")
    assert output["terminal_status"] == "DONE" and len(seen) == 1
    assert manifest["freeze_status"] == "verified_unchanged"
    assert manifest["provider_retry"]["old_image_sha256"] != manifest["freeze"]["image_sha256"]
    assert manifest["provider_retry"]["original_recoverable"] is False
    assert seen[0].task == original.task


@pytest.fixture
def audit_failed(failed):
    app, _, _ = failed
    run, _ = restore(failed, "after-provider/role")
    run.steps += 1
    run.save_case()
    run.last_reply = {"task_id": run.identity, "kind": "fail", "payload": {"error_code": "MODEL_ERROR",
        "message": "RESEARCH_AUDIT_UNAVAILABLE: report was not written; independent audit INVALID_JUDGMENT.", "recoverable": True},
        "resume_state": deepcopy(run.context["resume_state"])}
    profile = select_profile("deepseek", "v4", recovery.PROFILE)
    ledger = BudgetLedger(app.LEDGER, profile.limits, profile.binding())
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    records = []
    for _ in range(2):
        request_id = ledger.reserve(100, "deepseek", profile.model, ledger._read()["calls"][0]["metadata"])
        cache = {"status": "unknown", "hit_tokens": None, "miss_tokens": None, "cached_tokens": None, "prompt_tokens": 10}
        ledger.finish(request_id, "ok", ModelUsage(calls=1, **usage), provider_usage=usage, cache_usage=cache)
        records.append({"request_id": request_id, "status": "ok", "provider_usage": usage, "cache_usage": cache})
    raw = {"verdict": "pass"}  # Genuine JSON, but missing required critique checks.
    audit_input = {"task": TaskInput.model_validate(run.task).model_dump(mode="json"),
        "proposed_report": {"content": "A source-bound report candidate."}}
    audit = {"event": "researcher_proposal_audit", "verdict": "unavailable", "error": "INVALID_JUDGMENT",
        "model_called": True, "judgment_is_model_based": True, "raw_judgment": raw, "audit_input": audit_input,
        "response_sha256": provider._sha(canonical_json(raw).encode()),
        "input_sha256": provider._sha(canonical_json(audit_input).encode()),
        "report_sha256": provider._sha(audit_input["proposed_report"]["content"].encode()),
        "requirements_fingerprint": run.fingerprint(), "critic_version": "research-proposal-audit-v42-2",
        "usage": {"calls": 1, **usage}}
    run.cache_records += deepcopy(records)
    for field, value in {"calls": 2, "prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}.items():
        run.usage[field] += value
    witness = {"ok": False, "status": "FAILED", "exit_code": 1, "truncated": False,
        "stdout": json.dumps({"ok": True, "error": None, "reply": run.last_reply,
            "usage": {"calls": 2, "prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}}),
        "cache_usage": records,
        "stderr": json.dumps(audit) + "\n" + json.dumps({"event": "provider_cache_usage", "cache_usage": records}) + "\n"}
    app.old.write_json(run.directory / f"step-{run.steps:02d}-result.json", witness)
    run.checkpoint("FAILED")
    app.old.write_json(run.directory.parent / "manifest.json", {"profile": recovery.PROFILE, "case": "app-csv", "mode": "research",
        "freeze_status": "verified_unchanged", "freeze": {"image_sha256": "b" * 64}})
    return app, run, witness, audit


def restore_audit(fixture, suffix="audit-resumed"):
    app, run, _, _ = fixture
    return provider.restore_provider_failure(app, recovery.ResearchRecoveryRun, run.directory,
        app.ROOT / suffix, case_id="app-csv", current_freeze={"image_sha256": "c" * 64},
        recovery_kind=provider.AUDIT_RECOVERY_KIND)


def test_audit_retry_retains_prior_provider_retry_and_all_task_charges(audit_failed):
    app, run, _, audit = audit_failed
    before = app.LEDGER.read_bytes()
    resumed, lineage = restore_audit(audit_failed)
    assert resumed.task == run.task and resumed.steps == run.steps and resumed.usage == run.usage
    assert resumed.context["observations"] == run.context["observations"]
    assert resumed.context["resume_state"] == run.context["resume_state"]
    assert resumed.context["remaining_budget"] == run.context["remaining_budget"]
    assert resumed.last_reply == run.last_reply and resumed.last_reply["payload"]["recoverable"] is True
    assert resumed.action_recovery_count == 2 and [entry["recovery_kind"] for entry in resumed.action_failure_history] == [
        provider.RECOVERY_KIND, provider.AUDIT_RECOVERY_KIND]
    assert lineage["audit_error"] == "INVALID_JUDGMENT" and lineage["audit_response_sha256"] == audit["response_sha256"]
    assert app.LEDGER.read_bytes() == before
    assert len(list((app.LEDGER.parent / "provider-retries").glob("*.json"))) == 1
    assert len(list((app.LEDGER.parent / "audit-retries").glob("*.json"))) == 1
    assert time.monotonic() - resumed.started >= 50
    with pytest.raises(FileExistsError):
        restore_audit(audit_failed, "audit-fork")


@pytest.mark.parametrize("fault", ["semantic_rejection", "accepted", "other_error", "missing_trace", "raw_hash",
    "input_hash", "report_hash", "requirements", "usage", "transport", "executed", "exhausted", "already_retried"])
def test_audit_retry_requires_actual_format_failure_not_semantic_or_transport_retry(audit_failed, fault):
    app, run, witness, audit = audit_failed
    if fault == "semantic_rejection":
        audit.update(verdict="revise", judgment={"verdict": "revise"})
    elif fault == "accepted":
        audit.update(verdict="pass", judgment={"verdict": "pass"})
    elif fault == "other_error": audit["error"] = "RESPONSE_LIMIT"
    elif fault == "raw_hash": audit["response_sha256"] = "0" * 64
    elif fault == "input_hash": audit["input_sha256"] = "0" * 64
    elif fault == "report_hash": audit["report_sha256"] = "0" * 64
    elif fault == "requirements": audit["requirements_fingerprint"] = "0" * 64
    elif fault == "usage": audit["usage"]["completion_tokens"] = 4
    elif fault == "transport":
        witness["cache_usage"][-1]["status"] = "invalid_or_failed_response"
    elif fault == "executed":
        app.old.write_json(run.directory / f"step-{run.steps:02d}-tool.json", {"ok": True})
    elif fault in {"exhausted", "already_retried"}:
        checkpoint = app.old.read_json(run.directory / "checkpoint.json")
        entries = ([{"continued": True}, {"continued": True}] if fault == "exhausted" else
                   [{"continued": True, "recovery_kind": provider.AUDIT_RECOVERY_KIND}])
        checkpoint["state"]["action_failure_history"] += entries
        checkpoint["state"]["action_recovery_count"] += len(entries)
        app.old.write_json(run.directory / "checkpoint.json", checkpoint)
    witness["stderr"] = ("" if fault == "missing_trace" else json.dumps(audit) + "\n") + json.dumps({
        "event": "provider_cache_usage", "cache_usage": witness["cache_usage"]}) + "\n"
    app.old.write_json(run.directory / f"step-{run.steps:02d}-result.json", witness)
    with pytest.raises(ValueError):
        restore_audit(audit_failed)
    assert not (app.LEDGER.parent / "audit-retries").exists()


def test_audit_cli_uses_explicit_distinct_mode_and_preserves_prior_history(audit_failed, monkeypatch, capsys):
    app, run, _, _ = audit_failed
    monkeypatch.setattr(recovery.ResearchRecoveryRun, "run", lambda self: {"terminal_status": "DONE", "usage": self.usage})
    assert provider.main(["--mode", "research", "--case", "app-csv", "--resume-from", str(run.directory),
        "--output", str(app.ROOT / "audit-cli"), "--retry-audit"], app=app,
        runner_type=recovery.ResearchRecoveryRun, freeze=lambda: {"image_sha256": "c" * 64}) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["audit_retry"]["audit_error"] == "INVALID_JUDGMENT"
    manifest = app.old.read_json(app.ROOT / "audit-cli/manifest.json")
    assert manifest["controller_recovery_origin"] == "explicit_audit_retry" and manifest["freeze_status"] == "verified_unchanged"
    history = app.old.read_json(app.ROOT / "audit-cli/role/action-failure-history.json")
    assert [row["recovery_kind"] for row in history] == [provider.RECOVERY_KIND, provider.AUDIT_RECOVERY_KIND]


def extend_critic_trace(fixture, *, two_candidates=False):
    """Persist successful synthetic HTTP reservations for the bounded r4 trace."""
    app, run, witness, original = fixture
    audits = [deepcopy(original)]
    audits[0]["critic_attempt"] = 1
    second = deepcopy(audits[0])
    second["critic_attempt"] = 2
    second["raw_judgment"] = {"verdict": "pass", "different_format_error": True}
    second["response_sha256"] = provider._sha(canonical_json(second["raw_judgment"]).encode())
    if two_candidates:
        from evo_ma.agents.researcher.proposal_audit import AXES
        judgment = {"verdict": "revise", "claim_checks": [{"claim_id": "C1", "assessment": "revise", "rationale": "The proposed condition needs correction."}],
            "step_checks": [], "criterion_checks": [{"criterion": criterion, "assessment": "revise", "rationale": "The proposal needs correction."} for criterion in run.task["acceptance"]],
            "report_checks": [{"axis": axis, "assessment": "revise", "rationale": "The proposal requires revision."} for axis in AXES],
            "issues": [{"criterion": run.task["acceptance"][0], "report_excerpt": "A source-bound report candidate.",
                "problem": "A documented prerequisite is missing.", "correction": "State and verify the prerequisite.",
                "counterexample_or_check": "Test an input without the prerequisite."}]}
        second.update(verdict="revise", raw_judgment=judgment, judgment=deepcopy(judgment))
        second.pop("error")
        second["response_sha256"] = provider._sha(canonical_json(judgment).encode())
    audits.append(second)
    if two_candidates:
        third = deepcopy(audits[0])
        third["audit_input"]["proposed_report"]["content"] = "A revised report candidate."
        third["input_sha256"] = provider._sha(canonical_json(third["audit_input"]).encode())
        third["report_sha256"] = provider._sha(third["audit_input"]["proposed_report"]["content"].encode())
        fourth = deepcopy(third)
        fourth["critic_attempt"] = 2
        fourth["raw_judgment"] = {"verdict": "insufficient", "still_malformed": True}
        fourth["response_sha256"] = provider._sha(canonical_json(fourth["raw_judgment"]).encode())
        audits += [third, fourth]
    extra_calls = 4 if two_candidates else 1
    profile = select_profile("deepseek", "v4", recovery.PROFILE)
    ledger = BudgetLedger(app.LEDGER, profile.limits, profile.binding())
    records = witness["cache_usage"]
    for _ in range(extra_calls):
        request_id = ledger.reserve(100, "deepseek", profile.model, ledger._read()["calls"][0]["metadata"])
        row = deepcopy(records[-1])
        row["request_id"] = request_id
        ledger.finish(request_id, "ok", ModelUsage(calls=1, **row["provider_usage"]),
            provider_usage=row["provider_usage"], cache_usage=row["cache_usage"])
        records.append(row)
    output = json.loads(witness["stdout"])
    for field, delta in {"calls": extra_calls, "prompt_tokens": 10 * extra_calls,
        "completion_tokens": 5 * extra_calls, "total_tokens": 15 * extra_calls}.items():
        output["usage"][field] += delta
        run.usage[field] += delta
    run.cache_records = [*run.cache_records[:-2], *deepcopy(records)]
    witness["stdout"] = json.dumps(output)
    witness["stderr"] = "\n".join(json.dumps(event) for event in [*audits,
        {"event": "provider_cache_usage", "cache_usage": records}]) + "\n"
    app.old.write_json(run.directory / f"step-{run.steps:02d}-result.json", witness)
    run.checkpoint("FAILED")
    return audits


@pytest.mark.parametrize("two_candidates", [False, True])
def test_r4_invalid_critique_repair_trace_keeps_every_attempt_and_prior_adverse_judgment(audit_failed, two_candidates):
    app, run, witness, _ = audit_failed
    audits = extend_critic_trace(audit_failed, two_candidates=two_candidates)
    before = app.LEDGER.read_bytes()
    resumed, lineage = restore_audit(audit_failed)
    assert resumed.action_recovery_count == 2 and resumed.usage == run.usage
    assert len(witness["cache_usage"]) == (6 if two_candidates else 3)
    assert len(lineage["audit_attempts"]) == (4 if two_candidates else 2)
    assert lineage["audit_attempts"][-1]["request_id"] == witness["cache_usage"][-1]["request_id"]
    assert lineage["audit_response_sha256"] == audits[-1]["response_sha256"]
    if two_candidates:
        assert lineage["audit_attempts"][1]["verdict"] == "revise"
    assert app.LEDGER.read_bytes() == before


@pytest.mark.parametrize("fault", ["accepted_prior", "changed_retry_input", "invalid_attempt", "missing_author_boundary"])
def test_r4_trace_cannot_hide_acceptance_or_change_bytes_during_format_retry(audit_failed, fault):
    app, run, witness, _ = audit_failed
    audits = extend_critic_trace(audit_failed, two_candidates=True)
    if fault == "accepted_prior":
        audits[1]["verdict"] = "pass"
    elif fault == "changed_retry_input":
        audits[-1]["audit_input"]["proposed_report"]["content"] = "Different report during format repair."
        audits[-1]["input_sha256"] = provider._sha(canonical_json(audits[-1]["audit_input"]).encode())
        audits[-1]["report_sha256"] = provider._sha(audits[-1]["audit_input"]["proposed_report"]["content"].encode())
    elif fault == "invalid_attempt":
        audits[-1]["critic_attempt"] = 3
    else:
        audits[1].pop("judgment")
        audits[1].update(verdict="unavailable", error="INVALID_JUDGMENT")
    witness["stderr"] = "\n".join(json.dumps(event) for event in [*audits,
        {"event": "provider_cache_usage", "cache_usage": witness["cache_usage"]}]) + "\n"
    app.old.write_json(run.directory / f"step-{run.steps:02d}-result.json", witness)
    with pytest.raises(ValueError):
        restore_audit(audit_failed)
    assert not (app.LEDGER.parent / "audit-retries").exists()
