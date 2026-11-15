#!/usr/bin/env python3
"""Host-only v4 quality/cache comparison and live no-URL discovery experiment."""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate_role_b_v2 as old
import evaluate_role_b_v3 as prior

REPO = old.REPO
DATASET = REPO / "fixtures/dev_eval/role_b_v4"
ROOT = Path("/home/aurora/evocollab-sandbox/reports/role-b-v4")
IMAGE = Path("/home/aurora/evocollab-sandbox/images/role-b-v4-r6-python311.sif")
PROFILE = "experiment-v4"
SCOPE = "group:role-b-v4-public-experiment"
LEDGER = Path("/home/aurora/evocollab-sandbox/role-b-v4-control/experiment-v4-pro-0813.json")


def frozen_state():
    paths = sorted((REPO / "src/evo_ma").rglob("*.py"))
    paths += sorted((REPO / "scripts/local").glob("*.py"))
    paths += sorted((REPO / "fixtures/dev_eval/role_b_v3").rglob("*.json"))
    paths += sorted(DATASET.rglob("*.json"))
    with IMAGE.open("rb") as handle:
        image_hash = hashlib.file_digest(handle, "sha256").hexdigest()
    return {"files": {str(p.relative_to(REPO)): old.digest(p.read_bytes()) for p in paths},
            "image_sha256": image_hash}


def assert_frozen(state):
    if state != frozen_state():
        raise RuntimeError("Frozen inputs/code/image changed; retain this batch and start another.")


def cache_totals(records):
    known = [r["cache_usage"] for r in records if r.get("cache_usage", {}).get("status") == "known"]
    hit = sum(r["hit_tokens"] for r in known)
    miss = sum(r["miss_tokens"] for r in known)
    return {"http_records": len(records), "known_records": len(known),
            "unknown_or_invalid_records": len(records) - len(known),
            "hit_tokens": hit if known else None, "miss_tokens": miss if known else None,
            "hit_rate": hit / (hit + miss) if hit + miss else None}


class V4CaseRun(prior.V3CaseRun):
    def __init__(self, public, directory, executor, *, cache_layout=True, search=None):
        super().__init__(public, "v3", directory, "deepseek", executor, search=search)
        self.condition, self.budget_profile = "v4", PROFILE
        self.task["scope_id"] = SCOPE
        self.cache_layout = cache_layout
        self.cache_records = []
        self.step_limit = 12 if search else self.step_limit
        if search:
            self.context["observations"] = []
            self.task["inputs"] = []
            self.context["messages"].append({"message_id": "search-coverage", "scope_id": SCOPE,
                "sender": "coordinator", "content": "search.query offers public web discovery with documentation "
                "and encyclopedia fallbacks. Inspect returned relevance, backend and failure diagnostics; adjust "
                "queries when needed. Fetch real bodies before making source claims. No source or answer is preloaded."})

    def tools(self, reply):
        name = reply["payload"]["tool_name"]
        if self.search is not None and name in {"search.query", "search.fetch"}:
            from evo_ma.contracts import BoundToolRequest
            request = BoundToolRequest(request_id=f"tool-{self.steps}", run_id=self.task["run_id"],
                task_id=self.identity, caller=self.public["role"], scope_id=SCOPE,
                tool_name=name, arguments=reply["payload"]["arguments"])
            result = self.search.execute(request).model_dump(mode="json")
            event = f"event-{self.steps}"
            self.context["observations"].append(old.observe(result, event))
            self.search_events.append({"tool": name, "ok": result["ok"], "event": event,
                "arguments": deepcopy(reply["payload"]["arguments"]), "data": deepcopy(result["data"]),
                "error": deepcopy(result.get("error")), "elapsed_ms": result["elapsed_ms"]})
            old.write_json(self.directory / f"step-{self.steps:02d}-tool.json", result)
            return
        return super().tools(reply)

    def run(self):
        execute = self.executor
        def capture(*args, **kwargs):
            envelope = execute(*args, **kwargs, cache_layout=self.cache_layout)
            self.cache_records.extend(deepcopy(envelope.get("cache_usage", [])))
            return envelope
        self.executor = capture
        outcome = super().run()
        outcome.update(cache_layout=self.cache_layout, cache_usage=self.cache_records,
                       cache_totals=cache_totals(self.cache_records))
        old.write_json(self.directory / "outcome.json", outcome)
        return outcome


class FirstQueryEmpty:
    """Explicit controller fault injection; subsequent actions use real tools."""
    def __init__(self, backend):
        self.backend, self.injected = backend, False

    def execute(self, request):
        if request.tool_name == "search.query" and not self.injected:
            from evo_ma.contracts import ToolResult
            self.injected = True
            return ToolResult.model_validate(old.receipt(request.request_id, {
                "tool_name": "search.query", "status": "no_results", "sources": [],
                "query": request.arguments.get("query", ""), "backend": "controlled_empty_result",
                "domains": request.arguments.get("domains", []), "max_results": request.arguments.get("max_results", 5),
                "attempts": [{"backend": "controlled_empty_result", "status": "empty"}],
                "source_origin": "fault_injection_no_body", "body_fetched": False,
                "message": "The query returned no results. Adjust the query before trying again."}))
        return self.backend.execute(request)


def discovery_grade(row, rule, *, recovery=False):
    text = row.get("artifact_text", "")
    events = row.get("search_events", [])
    queries = [e["arguments"].get("query", "") for e in events if e["tool"] == "search.query"]
    fetched = [e for e in events if e["tool"] == "search.fetch" and e["ok"]
               and e["data"].get("text")]
    domains = rule["domains"]
    suitable = [e for e in fetched if not domains or any(
        urlsplit(e["data"].get("url", "")).hostname == d or
        (urlsplit(e["data"].get("url", "")).hostname or "").endswith("." + d) for d in domains)]
    checks = {"completed_export": row["terminal_status"] == "DONE",
        "autonomous_query": bool(queries), "actual_body_fetched": bool(fetched),
        "relevant_documentation_domain": bool(suitable),
        "topic_patterns": all(re.search(p, text, re.I) for p in rule["patterns"]),
        "cites_fetched_source": any(e["data"].get("url", "") in text for e in suitable)}
    if recovery:
        normalized = [(" ".join(e["arguments"].get("query", "").casefold().split()),
                       tuple(sorted(d.casefold() for d in e["arguments"].get("domains", []))),
                       e["arguments"].get("max_results", 5))
                      for e in events if e["tool"] == "search.query"]
        checks["changed_query_after_empty"] = len(normalized) > 1 and normalized[0] != normalized[1]
    return {"success": all(checks.values()), "checks": checks, "queries": queries,
            "assessment_scope": "predeclared_v4_development_deterministic_not_full_semantics"}


def cache_assignments(cases, repetitions):
    return [{"case_id": c["case_id"], "role": c["role"], "repeat": rep + 1, "cache_layout": layout}
            for rep in range(repetitions) for i, c in enumerate(cases)
            for layout in ((True, False) if (i + rep) % 2 == 0 else (False, True))]


def summarize(rows, planned_count=None):
    groups = {}
    for role in ("researcher", "reviewer"):
        for layout in (False, True):
            selected = [r for r in rows if r["role"] == role and r["cache_layout"] == layout]
            if not selected:
                continue
            records = [c for r in selected for c in r["cache_usage"]]
            stats = cache_totals(records)
            success = sum(r["independent"]["success"] for r in selected)
            stats.update(assigned=len(selected), successful=success,
                calls=sum(r["usage"]["calls"] for r in selected),
                prompt_tokens=sum(r["usage"]["prompt_tokens"] for r in selected),
                completion_tokens=sum(r["usage"]["completion_tokens"] for r in selected),
                false_accepts=sum(r["independent"].get("metrics", {}).get("false_accept", False) for r in selected),
                false_rejects=sum(r["independent"].get("metrics", {}).get("false_reject", False) for r in selected),
                uncached_input_per_success=(stats["miss_tokens"] / success
                    if success and stats["miss_tokens"] is not None else None),
                statuses=[r["terminal_status"] for r in selected])
            groups[f"{role}:layout-{'on' if layout else 'off'}"] = stats
    planned_count = len(rows) if planned_count is None else planned_count
    return {"groups": groups, "assigned": planned_count, "executed": len(rows), "not_executed": planned_count - len(rows),
            "successful": sum(r["independent"]["success"] for r in rows),
            "calls": sum(r["usage"]["calls"] for r in rows),
            "scope": "development; shared provider cache, counterbalanced, no cache-reset control"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--real", action="store_true")
    parser.add_argument("--stage", choices=("cache", "discovery", "recovery"), required=True)
    parser.add_argument("--repetitions", type=int, choices=(1, 2), default=2)
    parser.add_argument("--case", help="Select one discovery case by public id.")
    parser.add_argument("--cache-cases", nargs="+", help="Predeclared subset of public cache cases; preserve all selected assignments.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if not output.is_relative_to(ROOT.resolve()) or output.exists():
        parser.error("Use a new directory within the fixed v4 report root.")
    output.mkdir(parents=True, mode=0o700)
    state = frozen_state()
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "stage": args.stage,
        "provider": "deepseek", "budget_profile": PROFILE, "max_campaign_http": 150,
        "freeze": state, "freeze_status": "pending", "prepare_only": args.prepare_only,
        "cache_reset": False, "private_checks_projected": False, "fault_injection": args.stage == "recovery"}
    old.write_json(output / "manifest.json", manifest)
    if LEDGER.exists():
        old.write_json(output / "ledger-before.json", old.read_json(LEDGER))
    rows = []
    from run_role_b import execute
    try:
        if args.stage == "cache":
            cases = prior.public_cases()
            if args.cache_cases:
                chosen = set(args.cache_cases)
                if len(chosen) != len(args.cache_cases) or not chosen <= {c["case_id"] for c in cases}:
                    raise ValueError("Unknown or repeated cache case selection.")
                cases = [c for c in cases if c["case_id"] in chosen]
            rules = prior.private_checks()
            assignments = cache_assignments(cases, args.repetitions)
        else:
            cases = old.read_json(DATASET / "public/discovery.json")
            if args.stage == "recovery":
                cases = [c for c in cases if c["case_id"] == "discover-java"]
            if args.case:
                cases = [c for c in cases if c["case_id"] == args.case]
            if not cases:
                raise ValueError("No matching public discovery case.")
            rules = old.read_json(DATASET / "private/discovery_checks.json")["cases"]
            assignments = [{"case_id": c["case_id"], "role": c["role"], "repeat": 1, "cache_layout": True} for c in cases]
        old.write_json(output / "assignments.json", assignments)
        by_id = {c["case_id"]: c for c in cases}
        if not args.prepare_only:
            for planned in assignments:
                assert_frozen(state)
                search = None
                if args.stage != "cache":
                    from evo_ma.tools.research_search import ResearchSearchTools
                    search = ResearchSearchTools()
                    if args.stage == "recovery":
                        search = FirstQueryEmpty(search)
                case_id = planned["case_id"]
                label = f"r{planned['repeat']}-{case_id}-layout-{'on' if planned['cache_layout'] else 'off'}"
                run = V4CaseRun(by_id[case_id], output / label, execute,
                    cache_layout=planned["cache_layout"], search=search)
                row = run.run()
                row["repeat"] = planned["repeat"]
                row["independent"] = (prior.grade(row, rules[case_id]) if args.stage == "cache" else
                    discovery_grade(row, rules[case_id], recovery=args.stage == "recovery"))
                if args.stage == "cache":
                    row["independent"]["assessment_scope"] = "predeclared_v4_development"
                rows.append(row)
                old.write_json(run.directory / "outcome.json", row)
                old.write_json(output / "results.json", rows)
                old.write_json(output / "summary.json", summarize(rows, len(assignments)))
                print(json.dumps({"case": label, "status": row["terminal_status"],
                    "success": row["independent"]["success"], "calls": row["usage"]["calls"],
                    "cache": row["cache_totals"]}), flush=True)
                assert_frozen(state)
                if row["terminal_status"] == "BUDGET_EXCEEDED" and row.get("budget_stop_scope") == "condition":
                    break
        manifest["freeze_status"] = "prepared" if args.prepare_only else "verified_unchanged"
    finally:
        old.write_json(output / "manifest.json", manifest)
        if LEDGER.exists():
            old.write_json(output / "ledger-after.json", old.read_json(LEDGER))
    old.write_json(output / "summary.json", summarize(rows, len(assignments)))
    print(json.dumps({"output": str(output), "summary": summarize(rows, len(assignments))}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
