"""Optional new research attempt using witnessed historical public fetches.

This condition measures recommendation and delivery, not fresh autonomous search.
It never resumes an old task or imports an old report, approval or evaluation key.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

from evo_ma.agents.evidence import source_evidence
from evo_ma.contracts import AgentContext, Observation, TaskInput, ToolResult, canonical_json
from provider_recovery_v42 import PROFILE, _hash, _ledger


CONDITION = "historical_source_assisted"
MIN_REMAINING_CALLS = 8
CONDITION_NOTE = (
    "Controlled historical-source-assisted experiment: inspect the supplied historical successful search.fetch bodies. "
    "For this condition only, initial independent discovery is replaced by inspection of those supplied records; "
    "all application requirements and research acceptance criteria remain binding. This run does not demonstrate "
    "fresh autonomous search or a new network retrieval of those sources. Their original dates, versions and partial "
    "windows remain limitations. Decide whether the sources support each claim and recommendation, and use search "
    "or fetch for genuine gaps. No earlier report, approval or evaluator answer is supplied. Produce your own "
    "current handoff and complete its audited write, export and submission."
)


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _read(app, path):
    path = app.input_file(path, checkpoint=True, max_bytes=2_000_000)
    raw = path.read_bytes()
    return path, json.loads(raw), _digest(raw)


def load_seed_sources(app, directory, public):
    """Read only an unchanged public case and independently witnessed fetches."""
    directory = Path(directory)
    checkpoint_path, saved, checkpoint_hash = _read(app, directory / "checkpoint.json")
    manifest_path, manifest, manifest_hash = _read(app, directory.parent / "manifest.json")
    state = saved.get("state", {})
    task, context = TaskInput.model_validate(state["task"]), AgentContext.model_validate(state["context"])
    goal, acceptance = app.role_requirements(public, "researcher")
    if (saved.get("schema_version") != 1 or manifest.get("freeze_status") != "verified_unchanged"
            or manifest.get("profile") != PROFILE or manifest.get("mode") != "research"
            or manifest.get("case") != public["case_id"] or not _hash(manifest.get("freeze", {}).get("image_sha256"))
            or state.get("spec") != public or state.get("public", {}).get("case_id") != public["case_id"]
            or state.get("public", {}).get("role") != "researcher" or state.get("budget_profile") != PROFILE
            or state.get("condition") != "v4" or state.get("provider") != "deepseek"
            or task.assigned_agent != "researcher" or task.task_id != state.get("identity") or task.scope_id != app.SCOPE
            or task.goal != goal or task.acceptance != acceptance or state.get("amendment") is not None
            or state.get("amendment_applied") or state.get("human_updates")
            or any(message.sender == "human" or message.scope_id != task.scope_id for message in context.messages)
            or any(ob.type == "human" for ob in context.observations)):
        raise ValueError("Historical sources require a verified original Researcher run for the same unchanged public case.")
    eligible = {item.request_id for item in source_evidence(context)}
    sources, provenance, seen_requests, seen_events = [], [], set(), set()
    for observation in context.observations:
        if observation.request_id not in eligible:
            continue
        result = ToolResult.model_validate(observation.payload)
        match = re.fullmatch(r"application-researcher-tool-([1-9][0-9]*)", result.request_id)
        if (not match or result.artifact_refs or result.error is not None
                or result.data.get("source_origin") != "public_web_fetch" or result.data.get("body_fetched") is not True
                or observation.request_id in seen_requests or seen_events.intersection(observation.evidence_event_ids)
                or len(observation.evidence_event_ids) != len(set(observation.evidence_event_ids))
                or any(key in result.data for key in ("validated_proposal_audit", "validated_handoff", "validated_claims", "review_checks"))):
            raise ValueError("Historical evidence must be original fetches with unique IDs, not imported completion state.")
        step = int(match[1])
        if type(state.get("steps")) is not int or not 1 <= step <= state["steps"] <= 16:
            raise ValueError("Historical source step is outside its actual original task.")
        receipt_path, receipt, receipt_hash = _read(app, directory / f"step-{step:02d}-tool.json")
        case_path, case, case_hash = _read(app, directory / f"step-{step:02d}-case.json")
        result_path, envelope, result_hash = _read(app, directory / f"step-{step:02d}-result.json")
        output = json.loads(envelope.get("stdout", "{}"))
        action = output.get("reply", {})
        if (receipt != observation.payload or case.get("task") != state["task"]
                or envelope.get("ok") is not True or envelope.get("truncated") is not False
                or output.get("ok") is not True or output.get("mode") != "real"
                or envelope.get("provider") != "deepseek" or envelope.get("agent_version") != "v4"
                or envelope.get("budget_profile") != PROFILE
                or action.get("task_id") != task.task_id or action.get("kind") != "tool"
                or action.get("payload", {}).get("tool_name") != "search.fetch"):
            raise ValueError("Historical fetch must match its actual accepted action, original input and tool receipt.")
        # Actual tool receipts are authoritative for redirects/body windows; no
        # evaluator-written source excerpt or interpretation is introduced here.
        sources.append(observation.model_dump(mode="json"))
        provenance.append({"original_request_id": observation.request_id,
            "original_evidence_event_ids": list(observation.evidence_event_ids),
            "original_receipt_path": str(receipt_path), "original_receipt_sha256": receipt_hash,
            "original_case_sha256": case_hash, "original_worker_sha256": result_hash,
            "source_body_sha256": _digest(result.data["text"].encode()), "source_url": result.data["url"],
            "original_source_origin": result.data.get("source_origin"), "original_cache_reused": result.data.get("cache_reused")})
        seen_requests.add(observation.request_id)
        seen_events.update(observation.evidence_event_ids)
    if not sources:
        raise ValueError("No actual successful public fetch body is available for this condition.")
    lineage = {"condition": CONDITION, "same_public_case": public["case_id"],
        "original_task_id": task.task_id, "original_run_id": task.run_id,
        "original_checkpoint_path": str(checkpoint_path), "original_checkpoint_sha256": checkpoint_hash,
        "original_manifest_path": str(manifest_path), "original_manifest_sha256": manifest_hash,
        "original_image_sha256": manifest["freeze"]["image_sha256"],
        "original_task_usage": deepcopy(state.get("usage")), "fetches": provenance}
    return sources, lineage


def create_seeded_run(app, runner_type, public, directory, seed_directory):
    sources, lineage = load_seed_sources(app, seed_directory, public)
    ledger = _ledger(app)
    if 50 - len(ledger["calls"]) < MIN_REMAINING_CALLS:
        raise ValueError("Optional source-assisted research needs at least eight remaining shared campaign calls.")
    run = runner_type(public, directory)
    if run.task["task_id"] == lineage["original_task_id"] or run.task["run_id"] == lineage["original_run_id"]:
        raise ValueError("Source-assisted research must create a new task and run identity.")
    run.task["goal"] += "\n\n" + CONDITION_NOTE
    run.context["remaining_budget"] = {"steps_remaining": run.step_limit, "remaining_seconds": run.time_limit}
    run.context["messages"].append({"message_id": "historical-source-condition", "scope_id": run.task["scope_id"],
        "sender": "coordinator", "content": CONDITION_NOTE + " Cite only the namespaced imported evidence IDs. "
        "Imported observations are prior actual tool results, not tools executed in this task."})
    imported = []
    for observation, entry in zip(sources, lineage["fetches"], strict=True):
        seed = canonical_json([run.task["run_id"], run.identity, lineage["original_run_id"], entry["original_request_id"]])
        request_id = "seed-fetch-" + _digest(seed.encode())[:24]
        events = ["seed-event-" + _digest((seed + ":" + event).encode())[:24] for event in entry["original_evidence_event_ids"]]
        result = observation["payload"]
        observation["request_id"] = result["request_id"] = request_id
        observation["evidence_event_ids"] = events
        data = result["data"]
        data["source_origin"], data["cache_reused"] = "historical_successful_fetch", True
        data["historical_import"] = {"condition": CONDITION, "network_fetch_performed": False,
            "original_run_id": lineage["original_run_id"], "original_task_id": lineage["original_task_id"],
            **deepcopy(entry)}
        entry.update(imported_request_id=request_id, imported_evidence_event_ids=events)
        imported.append(Observation.model_validate(observation).model_dump(mode="json"))
    run.context["observations"] = imported
    lineage.update(new_task_id=run.identity, new_run_id=run.task["run_id"], imported_source_count=len(imported),
        fresh_autonomous_discovery=False, old_completion_imported=False, shared_calls_before=len(ledger["calls"]))
    app.old.write_json(run.directory / "source-seed-provenance.json", lineage)
    return run, lineage


def main(argv, *, app, runner_type, freeze):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("research",), required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed-research-from", type=Path, required=True)
    args = parser.parse_args(argv)
    public = app.cases()[args.case]
    current_freeze = freeze()
    output = app._new_output(args.output)
    run, lineage = create_seeded_run(app, runner_type, public, output / "role", args.seed_research_from)
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "mode": "research", "case": args.case,
        "profile": PROFILE, "condition": CONDITION, "source_assisted": True, "fresh_autonomous_discovery": False,
        "new_attempt": True, "old_task_continuation": False, "source_seed": lineage,
        "freeze": current_freeze, "freeze_status": "pending", "private_answers_projected": False,
        "evaluation_scope": "Recommendation correctness and actual audited write/export/submit; historical sources supplied.",
        "task_budget": {"step_limit": run.step_limit, "time_limit": run.time_limit},
        "shared_call_limit": 50, "minimum_remaining_calls_at_start": MIN_REMAINING_CALLS}
    app.old.write_json(output / "manifest.json", manifest)
    app.old.write_json(output / "ledger-before.json", _ledger(app))
    try:
        result = run.run()
        result.update(condition=CONDITION, source_assisted=True, fresh_autonomous_discovery=False,
            new_attempt=True, old_task_continuation=False, source_seed=lineage)
        app.old.write_json(run.directory / "outcome.json", result)
        if current_freeze != freeze():
            raise RuntimeError("Source-assisted experiment code/specification/image changed during execution.")
        manifest["freeze_status"] = "verified_unchanged"
    finally:
        app.old.write_json(output / "manifest.json", manifest)
        app.old.write_json(output / "ledger-after.json", _ledger(app))
    print(json.dumps({"output": str(output), "condition": CONDITION, "fresh_autonomous_discovery": False,
        "terminal_status": result.get("terminal_status"), "usage": result.get("usage")}))
    return 0
