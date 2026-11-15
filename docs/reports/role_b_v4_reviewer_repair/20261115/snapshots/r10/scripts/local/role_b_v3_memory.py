"""Training reflections and a frozen/no-memory comparison; host-owned only."""
from copy import deepcopy
import json
from pathlib import Path

import evaluate_role_b_v3 as runner
from evo_ma.contracts import AgentContext, ArtifactRef, ExperienceProposal, TaskInput
from evo_ma.memory.experiment import (TrainingTaskRecord, freeze_training_snapshot,
    load_frozen_snapshot, record_application)
from evo_ma.memory.store import JsonlBoundMemoryStore

FAMILIES = {"memory-files": "file-routing", "memory-parser": "document-parsing"}


def training_inputs(training_run):
    if training_run is None:
        raise ValueError("An actual feedback training run is required.")
    root = Path(training_run).resolve()
    if not root.is_relative_to(runner.ROOT.resolve()):
        raise ValueError("Training evidence must be within the fixed report root.")
    report = runner.old.read_json(root / "feedback.json")
    if not report.get("success"):
        raise ValueError("Training requires a completed, version-bound feedback cycle.")
    entries = []
    for key in ("initial_review", "revision"):
        row = report[key]
        path = Path(row["worker_case_files"][-1]).resolve()
        if not path.is_relative_to(root):
            raise ValueError("Training worker input escaped its evidence directory.")
        case = runner.old.read_json(path)
        # Deliberately project only public task/context and actual role payload.
        # Independent grade, expected answers and private checker never enter.
        case = {"task": deepcopy(case["task"]), "context": deepcopy(case["context"])}
        if case["task"]["scope_id"] != runner.SCOPE:
            raise ValueError("Training scope is not the public experiment scope.")
        case["context"]["memories"] = []
        case["context"]["remaining_budget"] = {"steps_remaining": 2, "remaining_seconds": 120.0}
        case["context"]["observations"].append({"request_id": "actual-role-outcome", "type": "review",
            "status": "success", "payload": deepcopy(row["final_reply"]["payload"]),
            "evidence_event_ids": ["actual-role-outcome-event"]})
        entries.append((case, row))
    return entries


def run_memory(directory, executor, provider, training_run):
    entries, attestations, reflections = [], [], []
    for case, row in training_inputs(training_run):
        role = case["task"]["assigned_agent"]
        task = TaskInput.model_validate(case["task"])
        context = AgentContext.model_validate(case["context"])
        work = directory / f"train-{role}"
        work.mkdir(mode=0o700)
        input_path = work / "reflection-case.json"
        runner.old.write_json(input_path, case)
        result = executor(input_path, real=True, provider=provider, agent_version="v3",
            budget_profile=runner.PROFILE, reflection=True)
        runner.old.write_json(work / "reflection-result.json", result)
        parsed = json.loads(result.get("stdout", "{}"))
        reflections.append({"role": role, "ok": bool(result.get("ok") and parsed.get("ok")),
            "usage": parsed.get("usage", {}), "case_file": str(input_path)})
        runner.old.write_json(directory / "reflections.json", reflections)
        if not reflections[-1]["ok"] or parsed.get("reflection") is None:
            raise RuntimeError("Real training reflection failed; evidence is preserved.")
        proposal = ExperienceProposal.model_validate(parsed["reflection"])
        events = {event for obs in context.observations for event in obs.evidence_event_ids}
        refs = [ArtifactRef.model_validate(row["artifact_ref"])]
        store = JsonlBoundMemoryStore(directory / "training-store", role, runner.SCOPE,
            source_task_id=task.task_id, evidence_event_ids=events, source_artifacts=refs)
        entry = store.add_verified(proposal)
        entries.append(entry)
        attestations.append(TrainingTaskRecord(task_id=task.task_id, family_id="transport-retries",
            owner_agent=role, scope_id=runner.SCOPE, evidence_event_ids=sorted(events), source_artifacts=refs,
            split="train", source_kind="agent_reflection", data_classification="public_training"))
    snapshot_path = directory / "frozen-memory.json"
    snapshot = freeze_training_snapshot(snapshot_path, entries, training_tasks=attestations,
        heldout_families=list(FAMILIES.values()), forbidden_markers=["V3_EVALUATOR_ONLY_e74b1290"])
    snapshot_hash = snapshot.sha256
    runner.old.write_json(directory / "memory-protocol.json", {"snapshot_sha256": snapshot_hash,
        "training_families": ["transport-retries"], "heldout_families": list(FAMILIES.values()),
        "learning_during_evaluation": False, "causal_improvement_established": False,
        "scope": "two_new_development_families_not_independent_course_hidden_tests"})
    cases, rules = runner.public_cases("heldout"), runner.private_checks()
    assignments = [runner.assignment(case, condition, rules[case["case_id"]]) for case in cases
                   for condition in ("none", "frozen")]
    results = []
    runner.old.write_json(directory / "assignments.json", assignments)
    for index, public in enumerate(cases):
        for condition in (("none", "frozen") if index % 2 == 0 else ("frozen", "none")):
            snapshot = load_frozen_snapshot(snapshot_path, snapshot_hash,
                forbidden_markers=["V3_EVALUATOR_ONLY_e74b1290"])
            run = runner.V3CaseRun(public, "v3", directory / f"{public['case_id']}-{condition}", provider, executor)
            task = TaskInput.model_validate(run.task)
            context, retrieval = snapshot.project_context(task, AgentContext.model_validate(run.context),
                family_id=FAMILIES[public["case_id"]], query=public["goal"] + " " + " ".join(public["acceptance"]),
                condition=condition, limit=3)
            run.context = context.model_dump(mode="json")
            runner.old.write_json(run.directory / "retrieval.json", retrieval.to_dict())
            outcome = run.run()
            outcome["condition"] = condition
            outcome["agent_version"] = "v3"
            outcome["independent"] = runner.grade(outcome, rules[public["case_id"]])
            outcome["memory_retrieval"] = retrieval.to_dict()
            applications = []
            for step in sorted(run.directory.glob("step-*-result.json")):
                parsed = json.loads(runner.old.read_json(step).get("stdout", "{}"))
                applied = (parsed.get("reply") or {}).get("resume_state", {}).get("applied_memory_ids", [])
                try:
                    applications.append(record_application(retrieval, applied))
                except (ValueError, PermissionError):
                    applications.append({"application_kind": "invalid_model_report", "causal_improvement_established": False})
            outcome["memory_applications"] = applications
            outcome["reported_applied_memory_ids"] = sorted({memory for item in applications
                for memory in item.get("applied_memory_ids", [])})
            results.append(outcome)
            runner.old.write_json(run.directory / "memory-outcome.json", outcome)
            runner.save_results(directory, assignments, results, stage="memory", snapshot_sha256=snapshot_hash,
                unique_cases=len(cases), learning_during_evaluation=False, causal_improvement_established=False,
                reflections=reflections)
            load_frozen_snapshot(snapshot_path, snapshot_hash)
    return runner.save_results(directory, assignments, results, stage="memory", snapshot_sha256=snapshot_hash,
        unique_cases=len(cases), learning_during_evaluation=False, causal_improvement_established=False,
        reflections=reflections)
