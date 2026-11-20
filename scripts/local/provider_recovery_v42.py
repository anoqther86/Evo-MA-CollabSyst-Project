"""Explicit bounded recovery of proved, action-free provider or audit-format failures.

This controller helper does not relabel failures, refill budgets, retry HTTP,
modify old records, or change the published application controller.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import time

from evo_ma.agents.requirements import reply_is_current, requirement_fingerprint
from evo_ma.contracts import AgentContext, AgentReply, ArtifactRef, ModelUsage, TaskInput, canonical_json
from evo_ma.tools.research_search import ResearchSearchTools


PROFILE = "research-recovery-v42"
RECOVERY_KIND = "provider_invalid_response"
AUDIT_RECOVERY_KIND = "audit_invalid_judgment"
STATE_FIELDS = frozenset({"public", "spec", "task", "context", "identity", "condition", "provider", "budget_profile",
    "step_limit", "time_limit", "steps", "usage", "version", "ref", "worker_cases", "last_reply", "search_events",
    "stable_artifact_id", "cache_layout", "cache_records", "amendment", "inject_after", "amendment_applied",
    "human_updates", "action_recovery_count", "action_failure_history", "checkpoint_history", "supplementary_inputs"})


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _hash(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _read(app, path):
    path = app.input_file(path, checkpoint=True, max_bytes=2_000_000)
    raw = path.read_bytes()
    return path, json.loads(raw), _sha(raw)


def _ledger(app):
    # Controller validation needs no HTTP library or credential. The immutable
    # worker independently revalidates its full TrustedProfile before reserving.
    if app.PROFILE != PROFILE or app.LEDGER.name != "research-recovery-v42-pro.json":
        raise ValueError("Provider recovery requires the unchanged fixed v4.2 ledger.")
    if not app.LEDGER.is_file() or any(p.is_symlink() for p in (app.LEDGER, *app.LEDGER.parents)):
        raise ValueError("The actual campaign ledger must already exist without aliases.")
    if app.LEDGER.stat().st_size > 1024 * 1024:
        raise ValueError("Campaign ledger exceeds its fixed size limit.")
    data = json.loads(app.LEDGER.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Campaign ledger must be an object.")
    parameters = {"model": "deepseek-v4-pro", "response_format": {"type": "json_object"},
        "stream": False, "max_tokens": 4096, "thinking": {"type": "disabled"}, "temperature": 0}
    binding = data.get("binding", {})
    reserved_limit = 50 * (128 * 1024 + 4096 + 512)
    expected = {"profile": PROFILE, "profile_revision": 1, "max_calls": 50,
        "max_reserved_tokens": reserved_limit, "max_input_bytes": 128 * 1024, "max_output_tokens": 4096,
        "max_calls_by_agent": {"v4": 50}, "max_calls_by_route": {"deepseek": 50},
        "timeout_s": 60.0, "generation_profile": PROFILE, "allowed_roles": ["researcher", "reviewer"],
        "routes": {"deepseek": {"base_url": "https://api.deepseek.com", "model": "deepseek-v4-pro",
                                "generation_parameters": parameters}}}
    calls = data.get("calls")
    if (data.get("version") != 1 or data.get("max_calls") != 50 or data.get("max_reserved_tokens") != reserved_limit
            or not isinstance(binding, dict) or any(binding.get(key) != value for key, value in expected.items())
            or not isinstance(calls, list) or len(calls) > 50):
        raise ValueError("The actual ledger must retain its original v4.2 route and 50-attempt binding.")
    seen = set()
    for call in calls:
        if (not isinstance(call, dict) or not isinstance(call.get("request_id"), str) or call["request_id"] in seen
                or type(call.get("reserved_tokens")) is not int or call["reserved_tokens"] < 1
                or call.get("provider") != "deepseek" or call.get("model") != "deepseek-v4-pro"
                or call.get("metadata") != {"agent_version": "v4", "provider_route": "deepseek", "generation_parameters": parameters}):
            raise ValueError("Campaign reservation identity is invalid.")
        seen.add(call["request_id"])
    return data


def validate_provider_checkpoint(app, checkpoint_path, *, case_id, recovery_kind=RECOVERY_KIND):
    """Read-only proof of the selected failure, before any tool was executed."""
    if recovery_kind not in {RECOVERY_KIND, AUDIT_RECOVERY_KIND}:
        raise ValueError("Unknown explicit recovery kind.")
    checkpoint_path = Path(checkpoint_path)
    if checkpoint_path.is_dir():
        checkpoint_path /= "checkpoint.json"
    checkpoint_path, saved, checkpoint_hash = _read(app, checkpoint_path)
    state = saved.get("state", {})
    if saved.get("schema_version") != 1 or saved.get("terminal_status") != "FAILED" or set(state) != STATE_FIELDS:
        raise ValueError("Provider recovery requires a complete actual FAILED checkpoint.")
    task, context = TaskInput.model_validate(state["task"]), AgentContext.model_validate(state["context"])
    last = AgentReply.model_validate(state["last_reply"])
    if (last.kind != "fail" or last.payload.error_code != "MODEL_ERROR" or not reply_is_current(last, task, context)
            or task.task_id != state["identity"] or task.assigned_agent != "researcher" or task.scope_id != app.SCOPE
            or state["public"].get("role") != "researcher" or state["public"].get("case_id") != case_id
            or state["condition"] != "v4" or state["provider"] != "deepseek" or state["budget_profile"] != PROFILE
            or any(m.scope_id != task.scope_id for m in context.messages)
            or any(m.scope_id != task.scope_id or m.owner_agent != "researcher" for m in context.memories)):
        raise ValueError("Provider recovery must preserve current Researcher identity, scope and failed action.")
    elapsed, steps = saved.get("elapsed_seconds"), state["steps"]
    if (state["step_limit"] != 16 or state["time_limit"] != 1200.0 or type(steps) is not int or not 0 < steps < 16
            or type(elapsed) not in {float, int} or not math.isfinite(elapsed) or not 0 <= elapsed < 1200.0):
        raise ValueError("Original cumulative task budget is exhausted or invalid.")
    ModelUsage.model_validate(state["usage"])
    count, history = state["action_recovery_count"], state["action_failure_history"]
    if (type(count) is not int or not 0 <= count < app.MAX_ACTION_RECOVERIES or not isinstance(history, list)
            or any(not isinstance(row, dict) or type(row.get("continued")) is not bool for row in history)
            or sum(row["continued"] for row in history) != count
            or any(row.get("recovery_kind") == recovery_kind for row in history)):
        raise ValueError("Provider recovery or cumulative controller recovery allowance is exhausted.")
    if state["supplementary_inputs"]:
        raise ValueError("Research-only provider recovery cannot import code or regression inputs.")
    manifest_path, manifest, manifest_hash = _read(app, checkpoint_path.parent.parent / "manifest.json")
    old_image = manifest.get("freeze", {}).get("image_sha256")
    if (manifest.get("freeze_status") != "verified_unchanged" or manifest.get("profile") != PROFILE
            or manifest.get("mode") != "research" or manifest.get("case") != case_id or not _hash(old_image)):
        raise ValueError("The original failed run must have a verified immutable manifest.")
    witness_path, witness, witness_hash = _read(app, checkpoint_path.parent / f"step-{steps:02d}-result.json")
    worker = json.loads(witness.get("stdout", "{}"))
    if (witness.get("ok") is not False or witness.get("status") != "FAILED" or type(witness.get("exit_code")) is not int
            or witness["exit_code"] != 1 or witness.get("truncated") is not False
            or worker.get("ok") is not True or worker.get("error") is not None or worker.get("reply") != state["last_reply"]):
        raise ValueError("The saved worker envelope does not prove this completed provider failure.")
    case_path, case, _ = _read(app, checkpoint_path.parent / f"step-{steps:02d}-case.json")
    if (case.get("task") != state["task"] or case.get("context") != state["context"]
            or not state["worker_cases"] or Path(state["worker_cases"][-1]).resolve() != case_path.resolve()
            or (checkpoint_path.parent / f"step-{steps:02d}-tool.json").exists()):
        raise ValueError("The failed generation must not have executed an action or changed its input context.")
    records = witness.get("cache_usage")
    usage = ModelUsage.model_validate(worker.get("usage"))
    if (not isinstance(records, list) or not 1 <= len(records) <= (6 if recovery_kind == AUDIT_RECOVERY_KIND else 2) or len(records) != usage.calls
            or any(not isinstance(row, dict) or not isinstance(row.get("request_id"), str) for row in records)
            or len({row["request_id"] for row in records}) != len(records)):
        raise ValueError("The failed step needs its bounded actual HTTP request records.")
    if recovery_kind == RECOVERY_KIND:
        if records[-1].get("status") != "invalid_or_failed_response" or any(row.get("status") != "ok" for row in records[:-1]):
            raise ValueError("Only an actual invalid provider response after bounded author generation may be resumed.")
    elif len(records) < 2 or any(row.get("status") != "ok" for row in records):
        raise ValueError("Audit-format continuation requires successful author and critic HTTP responses, not transport retries.")
    if (not isinstance(state["cache_records"], list) or state["cache_records"][-len(records):] != records
            or any(state["usage"][key] < value for key, value in usage.model_dump().items())):
        raise ValueError("Checkpoint accounting must retain the failed step's actual usage and request records.")
    telemetry, audits = [], []
    for line in witness.get("stderr", "").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") == "researcher_proposal_audit":
            audits.append(event)
        if isinstance(event, dict) and event.get("event") == "provider_cache_usage":
            telemetry.append(event.get("cache_usage"))
    if telemetry != [records]:
        raise ValueError("Saved provider request IDs must match the actual worker telemetry.")
    if recovery_kind == RECOVERY_KIND and audits:
        raise ValueError("Provider recovery cannot resume a step that reached independent critique.")
    audit_lineage = {}
    if recovery_kind == AUDIT_RECOVERY_KIND:
        if (not 1 <= len(audits) <= 4 or not last.payload.message.startswith("RESEARCH_AUDIT_UNAVAILABLE:")
                or not last.payload.message.endswith("INVALID_JUDGMENT.")):
            raise ValueError("Only a saved malformed independent judgment may use audit-format continuation.")
        groups = []
        for audit in audits:
            raw, audit_input = audit.get("raw_judgment"), audit.get("audit_input")
            invalid = audit.get("verdict") == "unavailable" and audit.get("error") == "INVALID_JUDGMENT" and "judgment" not in audit
            adverse = audit.get("verdict") in {"revise", "insufficient"} and "error" not in audit and audit.get("judgment") == raw
            if (not (invalid or adverse) or audit.get("model_called") is not True or audit.get("judgment_is_model_based") is not True
                    or not isinstance(raw, dict) or not isinstance(audit_input, dict)
                    or adverse and raw.get("verdict") != audit["verdict"]
                    or audit.get("response_sha256") != _sha(canonical_json(raw).encode())
                    or audit.get("input_sha256") != _sha(canonical_json(audit_input).encode())
                    or audit.get("requirements_fingerprint") != requirement_fingerprint(task, context)
                    or audit_input.get("task") != task.model_dump(mode="json")):
                raise ValueError("The saved audit must prove an unaccepted, report-bound judgment.")
            content = audit_input.get("proposed_report", {}).get("content")
            if not isinstance(content, str) or audit.get("report_sha256") != _sha(content.encode()):
                raise ValueError("Audit is not bound to its actual proposed report.")
            attempt = audit.get("critic_attempt", 1 if len(audits) == 1 else None)
            if type(attempt) is not int or attempt not in {1, 2}:
                raise ValueError("The critique retry sequence must retain its actual attempt numbers.")
            if attempt == 1:
                if groups and groups[-1][-1].get("verdict") not in {"revise", "insufficient"}:
                    raise ValueError("A later author candidate requires a preceding valid adverse critique.")
                groups.append([audit])
            elif (not groups or len(groups[-1]) != 1 or groups[-1][0].get("error") != "INVALID_JUDGMENT"
                    or any(audit.get(key) != groups[-1][0].get(key) for key in
                           ("report_sha256", "input_sha256", "requirements_fingerprint", "source_fingerprint", "critic_version"))):
                raise ValueError("A format retry must preserve its original candidate, input and binding.")
            else:
                groups[-1].append(audit)
        author_calls = len(records) - len(audits)
        if not 1 <= len(groups) <= author_calls <= 2 or audits[-1].get("error") != "INVALID_JUDGMENT":
            raise ValueError("Only bounded author/critic traces ending in INVALID_JUDGMENT may resume.")
        # An unlogged author schema repair can precede the first audited candidate.
        # Thereafter each new candidate follows one valid adverse critique.
        cursor, attempts = author_calls - len(groups), []
        for group in groups:
            cursor += 1  # The actual author request for this candidate.
            for audit in group:
                critique_usage = ModelUsage.model_validate(audit.get("usage"))
                if critique_usage.calls != 1 or any(critique_usage.model_dump()[key] != records[cursor].get("provider_usage", {}).get(key)
                    for key in ("prompt_tokens", "completion_tokens", "total_tokens")):
                    raise ValueError("Each critique must match its ordered actual successful HTTP response.")
                attempts.append({"request_id": records[cursor]["request_id"], "verdict": audit["verdict"],
                    "report_sha256": audit["report_sha256"], "input_sha256": audit["input_sha256"],
                    "response_sha256": audit["response_sha256"], "critic_attempt": audit.get("critic_attempt", 1)})
                cursor += 1
        if cursor != len(records):
            raise ValueError("The final invalid critique must be the final HTTP request.")
        audit = audits[-1]
        audit_lineage = {"audit_error": "INVALID_JUDGMENT", "audit_input_sha256": audit["input_sha256"],
            "audit_response_sha256": audit["response_sha256"], "audited_report_sha256": audit["report_sha256"],
            "old_critic_version": audit.get("critic_version"), "audit_attempts": attempts}
    ledger = _ledger(app)
    if len(ledger["calls"]) >= 50:
        raise ValueError("The unchanged 50-attempt campaign is exhausted.")
    for row in records:
        matches = [call for call in ledger["calls"] if call.get("request_id") == row["request_id"]]
        if (len(matches) != 1 or matches[0].get("status") != row["status"]
                or matches[0].get("cache_usage") != row.get("cache_usage")
                or matches[0].get("provider_usage") != row.get("provider_usage")):
            raise ValueError("The fixed paid ledger does not prove the failed worker's actual requests.")
    # Retain optional existing files only after checking their original hashes.
    report = snapshot = None
    if saved.get("report_path"):
        path = app.input_file(saved["report_path"], checkpoint=True)
        report = path.read_bytes()
        if _sha(report) != saved.get("report_sha256"):
            raise ValueError("Original report bytes changed.")
    if saved.get("snapshot_path"):
        ref = ArtifactRef.model_validate(state["ref"])
        snapshot = app.input_file(saved["snapshot_path"], checkpoint=True).read_bytes()
        if _sha(snapshot) != ref.sha256:
            raise ValueError("Original artifact bytes changed.")
    elif state["ref"] is not None:
        raise ValueError("An existing artifact must retain its immutable snapshot.")
    lineage = {"checkpoint_path": str(checkpoint_path), "checkpoint_sha256": checkpoint_hash,
        "old_manifest_path": str(manifest_path), "old_manifest_sha256": manifest_hash,
        "failed_worker_path": str(witness_path), "failed_worker_sha256": witness_hash,
        "old_image_sha256": old_image, "provider_request_ids": [row["request_id"] for row in records],
        "original_error_code": last.payload.error_code, "original_recoverable": last.payload.recoverable,
        "prior_cumulative_usage": deepcopy(state["usage"]), "prior_steps": steps, "prior_elapsed_seconds": elapsed,
        "ledger_path": str(app.LEDGER), "run_id": task.run_id, "task_id": task.task_id,
        "recovery_kind": recovery_kind, **audit_lineage}
    return saved, lineage, report, snapshot


def _reserve_once(app, lineage, current_image):
    """Atomic per-task marker also prevents replaying the old checkpoint as a fork."""
    identity = _sha(json.dumps([lineage["run_id"], lineage["task_id"]], separators=(",", ":")).encode())
    directory = app.LEDGER.parent / ("audit-retries" if lineage["recovery_kind"] == AUDIT_RECOVERY_KIND else "provider-retries")
    if any(path.is_symlink() for path in (directory, *directory.parents)):
        raise ValueError("Provider retry registry cannot contain aliases.")
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / (identity + ".json")
    record = {"schema_version": 1, "profile": PROFILE, "status": "reserved",
        "reserved_at_utc": datetime.now(timezone.utc).isoformat(), "new_image_sha256": current_image, **lineage}
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, allow_nan=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    return path


def restore_provider_failure(app, runner_type, checkpoint_path, directory, *, case_id, current_freeze, recovery_kind=RECOVERY_KIND):
    saved, lineage, report, snapshot = validate_provider_checkpoint(app, checkpoint_path, case_id=case_id, recovery_kind=recovery_kind)
    new_image = current_freeze.get("image_sha256")
    if not _hash(new_image):
        raise ValueError("Current worker image must have its own immutable hash.")
    directory = app._new_output(directory)
    marker = _reserve_once(app, lineage, new_image)
    state = saved["state"]
    obj = runner_type.__new__(runner_type)
    for key in STATE_FIELDS:
        setattr(obj, key, deepcopy(state[key]))
    obj.directory, obj.work = directory, directory / "work"
    obj.work.mkdir(mode=0o700)
    obj.report_path, obj.snapshot = obj.work / "report.md", None
    if report is not None:
        obj.report_path.write_bytes(report)
    if snapshot is not None:
        obj.snapshot = directory / f"artifact-v{obj.version}.md"
        obj.snapshot.write_bytes(snapshot)
        obj.snapshot.chmod(0o400)
    obj.executor, obj.search = app.execute, ResearchSearchTools()
    obj.started = time.monotonic() - saved["elapsed_seconds"]
    obj.resume_from = lineage["checkpoint_path"]
    obj.checkpoint_history = [*state["checkpoint_history"], obj.resume_from]
    obj.action_recovery_count += 1
    audit_retry = recovery_kind == AUDIT_RECOVERY_KIND
    message_id = f"controller-{'audit' if audit_retry else 'provider'}-retry-{obj.steps}-{obj.action_recovery_count}"
    reason = ("the saved independent critique returned a structurally invalid judgment. Its HTTP request succeeded, "
        "but no semantic acceptance or rejection was established and no report was written. " if audit_retry else
        "the saved provider response failed to produce valid generation output. No action or independent critique ran for that failed step. ")
    obj.context["messages"].append({"message_id": message_id, "scope_id": obj.task["scope_id"], "sender": "coordinator",
        "content": "Controller explicitly permits one continuation after " + reason + "Retain actual sources, "
        "requirements and accepted state. Reassess the next valid action using the current contract; do not invent "
        "evidence or completion. This is controller feedback, not human input. All prior calls, elapsed execution "
        "time, steps and failures remain charged; the shared 50-attempt limit and original task budget are unchanged."})
    obj.action_failure_history.append({"step": obj.steps, "error_code": "MODEL_ERROR",
        "original_recoverable": lineage["original_recoverable"], "continued": True,
        "recovery_kind": recovery_kind, "message_origin": "controller_recovery", "real_user_message": False,
        "controller_message_id": message_id, "provider_request_ids": lineage["provider_request_ids"],
        "prior_checkpoint": obj.resume_from, "control_marker": str(marker), "cumulative_usage": deepcopy(obj.usage)})
    obj.checkpoint("READY_AFTER_AUDIT_RETRY" if audit_retry else "READY_AFTER_PROVIDER_RETRY")
    app.old.write_json(directory / "action-failure-history.json", obj.action_failure_history)
    return obj, {**lineage, "new_image_sha256": new_image, "control_marker": str(marker)}


def main(argv, *, app, runner_type, freeze):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("research",), required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--resume-from", required=True, type=Path)
    retry = parser.add_mutually_exclusive_group(required=True)
    retry.add_argument("--retry-provider", action="store_true")
    retry.add_argument("--retry-audit", action="store_true")
    args = parser.parse_args(argv)
    if args.case not in app.cases():
        raise ValueError("Unknown public research case.")
    current_freeze = freeze()
    output = app._new_output(args.output)
    recovery_kind = AUDIT_RECOVERY_KIND if args.retry_audit else RECOVERY_KIND
    retry_key = "audit_retry" if args.retry_audit else "provider_retry"
    run, lineage = restore_provider_failure(app, runner_type, args.resume_from, output / "role",
        case_id=args.case, current_freeze=current_freeze, recovery_kind=recovery_kind)
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "mode": "research", "case": args.case,
        "profile": PROFILE, "freeze": current_freeze, "freeze_status": "pending",
        "controller_recovery_origin": "explicit_audit_retry" if args.retry_audit else "explicit_provider_retry", retry_key: lineage,
        "max_action_recoveries": app.MAX_ACTION_RECOVERIES, "resume_from": lineage["checkpoint_path"],
        "roles": {"coordinator": "Codex-assisted", "researcher": "real-v4-repair"},
        "private_test_results_projected": False, "human_input_origin": None}
    app.old.write_json(output / "manifest.json", manifest)
    app.old.write_json(output / "ledger-before.json", _ledger(app))
    try:
        result = run.run()
        if current_freeze != freeze():
            raise RuntimeError("Current code/specification/image changed during provider continuation.")
        manifest["freeze_status"] = "verified_unchanged"
    finally:
        app.old.write_json(output / "manifest.json", manifest)
        app.old.write_json(output / "ledger-after.json", _ledger(app))
    print(json.dumps({"output": str(output), "terminal_status": result.get("terminal_status"),
        "usage": result.get("usage"), retry_key: lineage}), flush=True)
    return 0
