"""Historical source assistance is a new, labeled task, never old completion."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import evaluate_research_recovery_v42 as recovery
import source_seed_research_v42 as seed
from evo_ma.contracts import ModelUsage
from evo_ma.providers.budgeted import BudgetLedger
from evo_ma.providers.profiles import select_profile


@pytest.fixture
def archive(tmp_path, monkeypatch):
    app = recovery.application
    root = tmp_path / "reports"
    (root / "original").mkdir(parents=True)
    profile = select_profile("deepseek", "v4", recovery.PROFILE)
    monkeypatch.setattr(app, "ROOT", root)
    monkeypatch.setattr(app, "PROFILE", recovery.PROFILE)
    monkeypatch.setattr(app, "SCOPE", "group:role-b-v42-research-recovery")
    monkeypatch.setattr(app, "LEDGER", tmp_path / "control" / profile.ledger_filename)
    monkeypatch.setattr(app, "execute", lambda *a, **k: pytest.fail("No API in source-import tests"))
    public = recovery._old_cases()["app-sqlite"]
    original = recovery.ResearchRecoveryRun(public, root / "original/role")
    for step in (1, 2):
        original.steps = step
        original.save_case()
        receipt = app.old.receipt(f"application-researcher-tool-{step}", {
            "tool_name": "search.fetch", "status": "fetched", "source_origin": "public_web_fetch", "body_fetched": True,
            "source_id": f"sqlite-{step}", "url": "https://docs.python.org/3.11/library/sqlite3.html",
            "text": f"Literal documented source window {step}.", "offset": (step - 1) * 1000,
            "retrieved_at": "2026-11-17T01:00:00Z", "truncated": step == 2, "text_truncated": step == 2})
        receipt["truncated"] = step == 2
        original.context["observations"].append(app.old.observe(receipt, f"event-{step}"))
        app.old.write_json(original.directory / f"step-{step:02d}-tool.json", receipt)
        app.old.write_json(original.directory / f"step-{step:02d}-result.json", {"ok": True, "truncated": False,
            "provider": "deepseek", "agent_version": "v4", "budget_profile": recovery.PROFILE,
            "stdout": json.dumps({"ok": True, "mode": "real", "reply": {"task_id": original.identity, "kind": "tool",
                "payload": {"tool_name": "search.fetch", "arguments": {"url": receipt["data"]["url"]}}}})})
    original.context["resume_state"] = {"claims": ["OLD_REPORT_NOT_TO_IMPORT"],
        "proposal_audit": {"verdict": "pass"}, "handoff": {"implementation_steps": ["OLD_RECIPE_NOT_TO_IMPORT"]}}
    original.context["observations"].append(app.old.observe(app.old.receipt("write-old", {
        "tool_name": "files.write", "validated_proposal_audit": {"verdict": "pass"}, "path": "report.md",
        "text": "OLD_REPORT_NOT_TO_IMPORT"}), "old-write-event"))
    original.usage = {"calls": 9, "prompt_tokens": 90, "completion_tokens": 9, "total_tokens": 99}
    original.checkpoint("DONE")
    app.old.write_json(original.directory.parent / "manifest.json", {"profile": recovery.PROFILE, "mode": "research",
        "case": "app-sqlite", "freeze_status": "verified_unchanged", "freeze": {"image_sha256": "a" * 64}})
    ledger = BudgetLedger(app.LEDGER, profile.limits, profile.binding())
    metadata = {"agent_version": "v4", "provider_route": "deepseek",
        "generation_parameters": profile.binding()["routes"]["deepseek"]["generation_parameters"]}
    for _ in range(9):
        request = ledger.reserve(100, "deepseek", profile.model, metadata)
        ledger.finish(request, "ok", ModelUsage(calls=1, prompt_tokens=10, completion_tokens=1, total_tokens=11))
    return app, original, public, ledger


def make_seeded(archive):
    app, original, public, _ = archive
    return seed.create_seeded_run(app, recovery.ResearchRecoveryRun, public, app.ROOT / "seeded-role", original.directory)


def test_new_ids_labeled_budget_and_only_namespaced_real_source_bodies_are_imported(archive):
    app, original, _, _ = archive
    originals = {p: p.read_bytes() for p in original.directory.parent.rglob("*") if p.is_file()}
    ledger = app.LEDGER.read_bytes()
    run, lineage = make_seeded(archive)
    assert run.task["task_id"] != original.task["task_id"] and run.task["run_id"] != original.task["run_id"]
    assert run.steps == 0 and run.usage["calls"] == 0 and run.action_recovery_count == 0
    assert run.context["remaining_budget"] == {"steps_remaining": 16, "remaining_seconds": 1200}
    assert run.context["resume_state"] == {} and run.search_events == [] and run.ref is None
    assert run.context["messages"][-1]["sender"] == "coordinator" and seed.CONDITION_NOTE in run.task["goal"]
    assert len(run.context["observations"]) == 2 and not lineage["fresh_autonomous_discovery"]
    for step, observation in enumerate(run.context["observations"], 1):
        old = original.context["observations"][step - 1]
        assert observation["request_id"].startswith("seed-fetch-") and observation["request_id"] == observation["payload"]["request_id"]
        assert observation["evidence_event_ids"][0].startswith("seed-event-") and f"event-{step}" not in observation["evidence_event_ids"]
        assert observation["payload"]["truncated"] == old["payload"]["truncated"]
        data, old_data = observation["payload"]["data"], old["payload"]["data"]
        for key in ("text", "url", "source_id", "offset", "retrieved_at", "truncated", "text_truncated"):
            assert data[key] == old_data[key]
        assert data["source_origin"] == "historical_successful_fetch" and data["historical_import"]["network_fetch_performed"] is False
        assert data["historical_import"]["original_request_id"] == old["request_id"]
    prompt = json.dumps({"task": run.task, "context": run.context})
    assert "OLD_REPORT_NOT_TO_IMPORT" not in prompt and "OLD_RECIPE_NOT_TO_IMPORT" not in prompt
    assert "validated_proposal_audit" not in prompt and "private_rubric" not in prompt
    assert lineage["original_task_usage"]["calls"] == 9 and lineage["shared_calls_before"] == 9
    assert app.LEDGER.read_bytes() == ledger and all(path.read_bytes() == raw for path, raw in originals.items())


@pytest.mark.parametrize("fault", ["changed_case", "human_update", "unverified", "changed_body", "missing_witness", "mock", "injected_source"])
def test_invalid_archive_is_rejected_before_creating_a_new_task(archive, fault):
    app, original, _, _ = archive
    checkpoint = original.directory / "checkpoint.json"
    saved = app.old.read_json(checkpoint)
    if fault == "changed_case": saved["state"]["spec"]["goal"] += " Different semantics."
    elif fault == "human_update": saved["state"]["human_updates"] = [{"message_id": "human-change"}]
    elif fault == "unverified":
        manifest = app.old.read_json(original.directory.parent / "manifest.json")
        manifest["freeze_status"] = "pending"
        app.old.write_json(original.directory.parent / "manifest.json", manifest)
    elif fault in {"changed_body", "injected_source"}:
        field = "text" if fault == "changed_body" else "source_origin"
        saved["state"]["context"]["observations"][0]["payload"]["data"][field] = "unwitnessed_value"
    elif fault == "missing_witness":
        receipt = app.old.read_json(original.directory / "step-01-tool.json")
        receipt["request_id"] = "other-request"
        app.old.write_json(original.directory / "step-01-tool.json", receipt)
    else:
        envelope = app.old.read_json(original.directory / "step-01-result.json")
        output = json.loads(envelope["stdout"])
        output["mode"] = "mock"
        envelope["stdout"] = json.dumps(output)
        app.old.write_json(original.directory / "step-01-result.json", envelope)
    app.old.write_json(checkpoint, saved)
    with pytest.raises(ValueError):
        make_seeded(archive)
    assert not (app.ROOT / "seeded-role").exists()


@pytest.mark.parametrize("spent,allowed", [(42, True), (43, False)])
def test_optional_condition_requires_eight_slots_and_never_refunds_old_calls(archive, spent, allowed):
    app, _, _, ledger = archive
    old_call = ledger._read()["calls"][0]
    for _ in range(spent - 9):
        ledger.reserve(100, old_call["provider"], old_call["model"], old_call["metadata"])
    before = app.LEDGER.read_bytes()
    if allowed:
        _, lineage = make_seeded(archive)
        assert lineage["shared_calls_before"] == 42
    else:
        with pytest.raises(ValueError, match="eight"):
            make_seeded(archive)
    assert app.LEDGER.read_bytes() == before


def test_cli_keeps_source_assisted_condition_in_both_manifest_and_outcome(archive, monkeypatch, capsys):
    app, original, _, _ = archive
    monkeypatch.setattr(recovery.ResearchRecoveryRun, "run", lambda self: {"terminal_status": "DONE", "usage": self.usage})
    assert seed.main(["--mode", "research", "--case", "app-sqlite", "--output", str(app.ROOT / "cli"),
        "--seed-research-from", str(original.directory)], app=app, runner_type=recovery.ResearchRecoveryRun,
        freeze=lambda: {"image_sha256": "b" * 64}) == 0
    result = json.loads(capsys.readouterr().out)
    manifest = app.old.read_json(app.ROOT / "cli/manifest.json")
    outcome = app.old.read_json(app.ROOT / "cli/role/outcome.json")
    for record in (result, manifest, outcome):
        assert record["condition"] == seed.CONDITION and record["fresh_autonomous_discovery"] is False
    assert manifest["new_attempt"] and not manifest["old_task_continuation"]
    assert manifest["freeze_status"] == "verified_unchanged" and outcome["source_assisted"] is True
