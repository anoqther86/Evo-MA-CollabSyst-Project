#!/usr/bin/env python3
"""Host-only v3 experiments: paired tasks, real revisions, discovery, frozen memory.

Private grading is never projected into worker inputs. The v2 runner remains
unchanged; its bounded file gateway and evidence checks are reused here.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate_role_b_v2 as old

REPO = old.REPO
DATASET = REPO / "fixtures/dev_eval/role_b_v3"
ROOT = Path("/home/aurora/evocollab-sandbox/reports/role-b-v3")
IMAGE = Path("/home/aurora/evocollab-sandbox/images/role-b-v3-quoterepair-python311.sif")
PROFILE = "experiment-v3"
SCOPE = "group:role-b-v3-public-experiment"


def fingerprints():
    files = sorted((REPO / "src/evo_ma").rglob("*.py"))
    files += sorted((REPO / "scripts/local").glob("*.py"))
    files += sorted(DATASET.rglob("*.json"))
    return {str(path.relative_to(REPO)): old.digest(path.read_bytes()) for path in files}


def frozen_state():
    image_hash = None
    if IMAGE.is_file():
        with IMAGE.open("rb") as handle:
            image_hash = hashlib.file_digest(handle, "sha256").hexdigest()
    return {"files": fingerprints(), "image_sha256": image_hash}


def assert_frozen(state):
    if frozen_state() != state:
        raise RuntimeError("Frozen code, data, checker or image changed; start a new batch.")


def public_cases(split="paired"):
    raw = old.read_json(DATASET / "public" / "cases.json")
    chosen = [item for item in raw if item.get("split") == split]
    # Discard split/family/evaluator metadata before worker construction.
    return old.selected_public_cases(chosen, None)


def private_checks():
    return old.read_json(DATASET / "private" / "checks.json")["cases"]


def grade(outcome, rule):
    result = old.evaluate(rule["checker_id"], rule["config"], outcome)
    # Generic v2 checker is reused, but this new protocol freezes its rule
    # before calls. Preserve the generic checker name; correct the outer scope.
    result.setdefault("metrics", {})["assessment_scope"] = "predeclared_v3_development"
    return result


def save_results(directory, assignments, results, **metadata):
    from evo_ma.evaluation import summarize
    (directory / "case_results.jsonl").write_text("".join(
        json.dumps(old.clean(row), ensure_ascii=False) + "\n" for row in results), encoding="utf-8")
    summary = summarize(assignments, results)
    summary.update(metadata)
    old.write_json(directory / "summary.json", summary)
    return summary


class V3CaseRun(old.CaseRun):
    def __init__(self, public, condition, directory, provider, executor, *, search=None):
        if condition not in {"v2", "v3"}:
            raise ValueError("Only frozen v2 and v3 are eligible in this campaign.")
        super().__init__(public, "v2", directory, provider, executor, budget_profile="repair-v2")
        self.condition, self.budget_profile = condition, PROFILE
        self.search = search
        self.task["scope_id"] = SCOPE
        self.step_limit = 10 if search else self.step_limit
        self.last_reply = None
        self.search_events = []
        self.stable_artifact_id = None

    def freeze(self):
        super().freeze()
        if getattr(self, "stable_artifact_id", None):
            self.ref["artifact_id"] = self.stable_artifact_id

    def validated_claims(self, raw, text):
        from evo_ma.agents.researcher.v2 import validate_claims
        from evo_ma.contracts import AgentContext
        return validate_claims(raw, text, AgentContext.model_validate(self.context))

    def tools(self, reply):
        name = reply["payload"]["tool_name"]
        args = reply["payload"]["arguments"]
        if (self.public["role"] == "researcher" and name == "files.write" and isinstance(args, dict)
                and args.get("path") == "report.md" and args.get("mode") == "update"
                and args.get("expected_sha256") != old.digest(self.report_bytes())):
            # A concurrent file change is a real failed tool result, not licence
            # to replace the supplied hash. Let the bounded role read and recover.
            result = {"request_id": f"tool-{self.steps}", "ok": False,
                "data": {"tool_name": name, "path": "report.md"}, "artifact_refs": [],
                "error": {"code": "TOOL_ERROR", "message": "Update rejected: stale expected hash. Read the current path before another update.",
                          "recoverable": True}, "truncated": False, "elapsed_ms": 0.0}
            self.context["observations"].append(old.observe(result, f"event-{self.steps}"))
            old.write_json(self.directory / f"step-{self.steps:02d}-tool.json", result)
            return
        if self.search is not None and name in {"search.query", "search.fetch"}:
            from evo_ma.contracts import BoundToolRequest
            request = BoundToolRequest(request_id=f"tool-{self.steps}", run_id=self.task["run_id"],
                task_id=self.identity, caller=self.public["role"], scope_id=SCOPE,
                tool_name=name, arguments=reply["payload"]["arguments"])
            result = self.search.execute(request).model_dump(mode="json")
            event = f"event-{self.steps}"
            self.context["observations"].append(old.observe(result, event))
            self.search_events.append({"tool": name, "ok": result["ok"], "event": event,
                "elapsed_ms": result["elapsed_ms"], "data": deepcopy(result["data"])})
            old.write_json(self.directory / f"step-{self.steps:02d}-tool.json", result)
            return
        # The old gateway enables claim metadata only for v2. Reuse that exact
        # verified path for v3; restore the actual experimental label afterward.
        original = self.condition
        try:
            self.condition = "v2"
            super().tools(reply)
        finally:
            self.condition = original

    def seed_revision(self, initial, feedback):
        if self.public["role"] != "researcher" or initial.get("review_verdict") != "changes_requested":
            raise ValueError("Revision requires a completed real review requesting changes.")
        ref = deepcopy(initial["artifact_ref"])
        text = initial["artifact_text"]
        if old.digest(text.encode()) != ref["sha256"] or initial.get("reviewed_sha256") != ref["sha256"]:
            raise ValueError("Feedback must match the exact seeded artifact.")
        self.report_path.write_text(text, encoding="utf-8")
        self.stable_artifact_id = ref["artifact_id"]
        self.version = ref["version"] - 1
        self.freeze()
        if self.ref != ref:
            raise ValueError("Seeded artifact identity changed.")
        self.task["inputs"] = [deepcopy(ref)]
        self.context["observations"].append(old.observe(self.read_artifact("revision-read"), "revision-read-event"))
        self.context["observations"].append({"request_id": "review-feedback", "type": "review",
            "status": "success", "payload": deepcopy(feedback), "evidence_event_ids": ["review-feedback-event"]})
        self.context["messages"].append({"message_id": "revision-instruction", "scope_id": SCOPE,
            "sender": "coordinator", "content": "This is one revision request, not a fresh request on each step. "
            "If the requested changes have not been written yet, revise report.md using the visible Reviewer issues, "
            "mode=update and its actual files.read sha256. Once that write succeeds, export the revised file and submit "
            "the new reference; the initial review and immutable input remaining visible do not request another rewrite. "
            "The review is feedback, not independent source evidence."})

    def bind_reviewed_artifact(self, exported):
        ref = deepcopy(exported["artifact_ref"])
        if self.public["role"] != "reviewer" or old.digest(self.report_bytes()) != ref["sha256"]:
            raise ValueError("Review input differs from actual exported revision.")
        self.ref, self.version = ref, ref["version"]
        self.task["inputs"] = [deepcopy(ref)]
        self.context["observations"] = [self.context["observations"][0],
            old.observe(self.read_artifact("initial-read"), old.READ_EVENT)]

    def run(self):
        executor = self.executor
        def capture(*args, **kwargs):
            envelope = executor(*args, **kwargs)
            try:
                self.last_reply = json.loads(envelope.get("stdout", "{}" )).get("reply")
            except (ValueError, TypeError):
                self.last_reply = None
            return envelope
        self.executor = capture
        outcome = super().run()
        outcome["final_reply"] = old.clean(self.last_reply)
        outcome["search_events"] = old.clean(self.search_events)
        outcome["report_bytes"] = len(outcome.get("artifact_text", "").encode())
        old.write_json(self.directory / "outcome.json", outcome)
        return outcome


def assignment(case, condition, rule):
    return {"case_id": case["case_id"], "condition": condition, "role": case["role"],
            "level": rule.get("level", "review" if case["role"] == "reviewer" else "top"),
            "review_label": rule.get("review_label")}


def run_paired(directory, executor, provider, repetitions=2, prepare=False, versions=("v2", "v3")):
    if not versions or len(set(versions)) != len(versions) or not set(versions) <= {"v2", "v3"}:
        raise ValueError("Versions must be a nonempty unique subset of v2/v3.")
    cases, rules = public_cases(), private_checks()
    assignments, results = [], []
    for repeat in range(repetitions):
        for index, case in enumerate(cases):
            for version in (versions if (index + repeat) % 2 == 0 else tuple(reversed(versions))):
                planned = assignment(case, version, rules[case["case_id"]])
                planned["case_id"] = f"r{repeat + 1}:{case['case_id']}"
                assignments.append(planned)
    old.write_json(directory / "assignments.json", assignments)
    state = frozen_state()
    manifest = {"stage": "paired", "provider": provider, "budget_profile": PROFILE,
        "versions": list(versions), "repetitions": repetitions, "unique_cases": len(cases),
        "scope": "synthetic_development_not_hidden_test", "memory": "off", "freeze": state,
        "prepare_only": prepare, "freeze_status": "pending", "created_at": datetime.now(timezone.utc).isoformat()}
    old.write_json(directory / "manifest.json", manifest)
    try:
        if not prepare:
            by_id = {case["case_id"]: case for case in cases}
            for planned in assignments:
                assert_frozen(state)
                repeat, case_id = planned["case_id"].split(":")
                run = V3CaseRun(by_id[case_id], planned["condition"],
                    directory / repeat / f"{case_id}-{planned['condition']}", provider, executor)
                row = run.run()
                row["independent"] = grade(row, rules[case_id])
                row["original_case_id"] = case_id
                row["case_id"] = planned["case_id"]
                results.append(row)
                save_results(directory, assignments, results, stage="paired", repetitions=repetitions, unique_cases=len(cases))
                assert_frozen(state)
        manifest["freeze_status"] = "prepared" if prepare else "verified_unchanged"
    finally:
        old.write_json(directory / "manifest.json", manifest)
    return save_results(directory, assignments, results, stage="paired", repetitions=repetitions,
        unique_cases=len(cases), prepare_only=prepare, currency_cost=None)


def run_feedback(directory, executor, provider):
    cases = {case["case_id"]: case for case in public_cases()}
    rules = private_checks()
    bad = cases["review-retry-bad"]
    first_run = V3CaseRun(bad, "v3", directory / "01-review", provider, executor)
    first = first_run.run()
    first["independent"] = grade(first, rules[bad["case_id"]])
    result = {"initial_review": first, "revision": None, "final_review": None, "success": False}
    old.write_json(directory / "feedback.json", result)
    if first["terminal_status"] != "DONE" or first["review_verdict"] != "changes_requested":
        return result, []
    public = {**deepcopy(bad), "role": "researcher", "case_id": "feedback-revision",
        "goal": "Revise the existing English report.md in response to the real Reviewer feedback. "
        "Keep one Retrying: bullet with the supported method restriction and limit, and one Exclusion: bullet. "
        "Put both the POST-request restriction and authentication-error exclusion in Exclusion. "
        "Keep the source URL. Use the actual existing file hash for update, export, then submit."}
    revision_run = V3CaseRun(public, "v3", directory / "02-revision", provider, executor)
    revision_run.seed_revision(first, first_run.last_reply["payload"])
    revised = revision_run.run()
    revised["independent"] = grade(revised, rules["feedback-revision"])
    result["revision"] = revised
    old.write_json(directory / "feedback.json", result)
    if revised["terminal_status"] != "DONE":
        return result, [first_run, revision_run]
    final_public = {**deepcopy(bad), "case_id": "feedback-rereview", "report": revised["artifact_text"]}
    last_run = V3CaseRun(final_public, "v3", directory / "03-rereview", provider, executor)
    last_run.bind_reviewed_artifact(revised)
    final = last_run.run()
    final["independent"] = grade(final, rules["feedback-rereview"])
    result["final_review"] = final
    result["version_chain_valid"] = (first["artifact_ref"]["artifact_id"] == revised["artifact_ref"]["artifact_id"]
        and revised["artifact_ref"]["version"] > first["artifact_ref"]["version"]
        and first["artifact_sha256"] != revised["artifact_sha256"]
        and final.get("reviewed_sha256") == revised["artifact_sha256"])
    result["success"] = bool(result["version_chain_valid"] and all(
        row["independent"]["success"] for row in (first, revised, final)))
    old.write_json(directory / "feedback.json", result)
    return result, [first_run, revision_run, last_run]


def run_discovery(directory, executor, provider):
    from evo_ma.tools.official_sources import OfficialSearchTools
    public = public_cases("discovery")[0]
    search = OfficialSearchTools()
    run = V3CaseRun(public, "v3", directory / "research", provider, executor, search=search)
    # No source bodies or discovery answers are preloaded. Only the public task
    # and trusted index coverage are visible; the role must query and fetch.
    run.context["observations"] = []
    run.context["messages"].append({"message_id": "index-coverage", "scope_id": SCOPE,
        "sender": "coordinator", "content": "search.query uses a curated official Python documentation index, "
        "not general web search. Coverage includes json, pathlib and asyncio-task. Query then fetch actual bodies; "
        "a search snippet is not evidence. Preserve the true live/cache origin and any truncation."})
    result = run.run()
    result["independent"] = grade(result, private_checks()[public["case_id"]])
    result["query_count"] = sum(event["tool"] == "search.query" for event in run.search_events)
    result["successful_fetches"] = sum(event["tool"] == "search.fetch" and event["ok"] for event in run.search_events)
    result["discovery_success"] = bool(result["independent"]["success"] and result["query_count"] and result["successful_fetches"])
    old.write_json(directory / "discovery.json", result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--real", action="store_true")
    parser.add_argument("--stage", choices=("paired", "feedback", "discovery", "memory"), default="paired")
    parser.add_argument("--provider", choices=("deepseek", "hkust-deepseek"), default="deepseek")
    parser.add_argument("--versions", choices=("v2", "v3"), nargs="+", default=["v2", "v3"])
    parser.add_argument("--repetitions", type=int, choices=range(1, 4), default=2)
    parser.add_argument("--training-run", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if len(set(args.versions)) != len(args.versions):
        parser.error("Duplicate version conditions are not allowed.")
    output = args.output.resolve()
    if not output.is_relative_to(ROOT.resolve()) or output.exists():
        parser.error("Use a new output directory within the fixed v3 report root.")
    output.mkdir(mode=0o700, parents=True)
    from run_role_b import execute
    if args.stage == "paired":
        summary = run_paired(output, execute, args.provider, args.repetitions, args.prepare_only, tuple(args.versions))
    elif args.prepare_only:
        summary = {"prepare_only": True, "stage": args.stage, "freeze": frozen_state()}
        old.write_json(output / "manifest.json", summary)
    else:
        state = frozen_state()
        old.write_json(output / "manifest.json", {"stage": args.stage, "freeze": state, "provider": args.provider,
            "scope": "development", "freeze_status": "pending"})
        if args.stage == "feedback":
            summary, _ = run_feedback(output, execute, args.provider)
        elif args.stage == "discovery":
            summary = run_discovery(output, execute, args.provider)
        else:
            from role_b_v3_memory import run_memory
            summary = run_memory(output, execute, args.provider, args.training_run)
        assert_frozen(state)
        old.write_json(output / "manifest.json", {"stage": args.stage, "freeze": state, "provider": args.provider,
            "scope": "development", "freeze_status": "verified_unchanged"})
    result_file = {"feedback": "feedback.json", "discovery": "discovery.json"}.get(args.stage, "summary.json")
    print(json.dumps({"stage": args.stage, "output": str(output), "result_file": str(output / result_file)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
