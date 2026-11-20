#!/usr/bin/env python3
"""Frozen host-only Reviewer repair evaluation using actual recorded evidence."""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from html import unescape
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate_role_b_v4 as prior

old = prior.old
REPO = old.REPO
DATASET = REPO / "fixtures/dev_eval/role_b_v4_reviewer_repair"
ROOT = Path("/home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair")
IMAGE = Path("/home/aurora/evocollab-sandbox/images/role-b-v4-reviewer-r12-python311.sif")
PROFILE = "reviewer-repair-v4"
LEDGER = Path("/home/aurora/evocollab-sandbox/role-b-v4-reviewer-repair-control/reviewer-repair-v4-pro-0813.json")


def norm(value):
    return " ".join(unescape(str(value)).split())


def frozen_state(require_image=True):
    paths = sorted((REPO / "src/evo_ma").rglob("*.py"))
    paths += sorted((REPO / "scripts/local").glob("*.py"))
    paths += sorted(p for p in DATASET.rglob("*") if p.is_file())
    if require_image and not IMAGE.is_file():
        raise ValueError("The frozen Reviewer repair image must be built before paid calls.")
    image_hash = None
    if IMAGE.is_file():
        with IMAGE.open("rb") as handle:
            image_hash = hashlib.file_digest(handle, "sha256").hexdigest()
    return {"files": {str(p.relative_to(REPO)): old.digest(p.read_bytes()) for p in paths}, "image_sha256": image_hash}


def _file(relative):
    path = (DATASET / "public" / relative).resolve()
    if not path.is_relative_to((DATASET / "public").resolve()) or path.is_symlink() or not path.is_file():
        raise ValueError("Invalid public fixture path.")
    return path


def load_cases():
    cases = {}
    for item in old.read_json(DATASET / "public/cases.json"):
        report = _file(item["report_file"]).read_text(encoding="utf-8")
        if old.digest(report.encode()) != item["report_sha256"]:
            raise ValueError("Frozen report hash changed.")
        receipt = old.read_json(_file(item["source_file"]))
        if not receipt.get("ok") or receipt.get("data", {}).get("tool_name") != "search.fetch":
            raise ValueError("Evidence must be an actual stored fetch receipt.")
        if item["case_id"] in cases or item["evidence_mode"] not in {"full", "partial", "unavailable"}:
            raise ValueError("Invalid case identity or evidence control.")
        cases[item["case_id"]] = {**item, "report": report, "receipt": receipt}
    return cases


def load_rules():
    return old.read_json(DATASET / "private/checks.json")


def project(case):
    """Only ordinary task/report/source fields can reach the worker builder."""
    data = case["receipt"]["data"]
    body = "" if case["evidence_mode"] == "unavailable" else data["text"]
    if case["evidence_mode"] == "partial":
        body = body[:case["partial_chars"]]
    return {"case_id": case["case_id"], "role": "reviewer", "goal": case["goal"],
            "acceptance": list(case["acceptance"]), "report": case["report"],
            "source": {"id": data["source_id"], "url": data["url"], "text": body}}


def assignments(cases, rules, *, selected=None, repetitions=3, heldout_repetitions=1, repeat_start=1):
    if min(repetitions, heldout_repetitions, repeat_start) < 1:
        raise ValueError("Repeat counts and start must be positive.")
    chosen = set(selected) if selected else set(cases)
    if not chosen or chosen - set(cases):
        raise ValueError("Unknown or empty case selection.")
    primary = sorted(c for c in chosen if rules[c]["split"] == "primary")
    heldout = sorted(chosen - set(primary))
    rows = []
    for repeat in range(repeat_start, repeat_start + repetitions):
        ordered = primary if repeat % 2 else list(reversed(primary))
        rows.extend({"case_id": c, "repeat": repeat, "split": "primary"} for c in ordered)
    for repeat in range(repeat_start, repeat_start + heldout_repetitions):
        rows.extend({"case_id": c, "repeat": repeat, "split": "heldout"} for c in heldout)
    return rows


class RepairCaseRun(prior.V4CaseRun):
    """Reuse V4 execution, with actual receipt replay and no hidden web access."""
    def __init__(self, case, directory, executor):
        super().__init__(project(case), directory, executor, cache_layout=True)
        self.budget_profile = PROFILE
        self.step_limit = 3
        self.case = case
        self.source = deepcopy(case["receipt"])
        if case["evidence_mode"] == "partial":
            self.source["truncated"] = True
            self.source["data"].update(text=case["receipt"]["data"]["text"][:case["partial_chars"]],
                truncated=True, raw_truncated=True, readable_scope="partial",
                evaluation_transform="bounded_visible_snapshot", cache_reused=True)
        elif case["evidence_mode"] == "unavailable":
            self.source = None
        sources = [old.observe(self.source, case["source_event"])] if self.source else []
        self.context["observations"] = sources + [old.observe(self.read_artifact("initial-read"), old.READ_EVENT)]

    def tools(self, reply):
        name, args = reply["payload"]["tool_name"], reply["payload"]["arguments"]
        request = f"replay-{self.steps}"
        result = None
        if name == "files.read" and (args.get("path") == "report.md" or args.get("artifact_ref", args.get("ref")) == self.ref):
            if args.get("artifact_ref", args.get("ref")) not in (None, self.ref):
                raise ValueError("Wrong artifact identity.")
            result = self.read_artifact(request)
        elif name == "search.fetch" and self.source:
            source = self.source["data"]
            by_id = args.get("source_id") == source["source_id"]
            by_url = args.get("url") == source["url"]
            if (by_id or by_url) and args.get("url", source["url"]) == source["url"] and args.get("source_id", source["source_id"]) == source["source_id"]:
                result = deepcopy(self.source)
                result["request_id"] = request
                result["data"].update(cache_reused=True, evaluation_replay=True,
                                      original_request_id=self.source["request_id"])
        if result is None:
            result = {"request_id": request, "ok": False, "data": {"tool_name": name, "status": "unavailable"},
                "artifact_refs": [], "error": {"code": "TOOL_ERROR", "message": "The requested source/tool is unavailable in this bounded evidence-replay review.", "recoverable": False},
                "truncated": False, "elapsed_ms": 0.0}
        event = f"replay-event-{self.steps}"
        self.context["observations"].append(old.observe(result, event))
        if name.startswith("search."):
            self.search_events.append({"tool": name, "ok": result["ok"], "event": event,
                "arguments": deepcopy(args), "data": deepcopy(result["data"]), "error": result.get("error")})
        old.write_json(self.directory / f"step-{self.steps:02d}-tool.json", result)

    def run(self):
        outcome = super().run()
        outcome["audit_observations"] = deepcopy(self.context["observations"])
        outcome["audit_acceptance"] = list(self.case["acceptance"])
        diagnostics = []
        for path in sorted(self.directory.glob("step-*-result.json")):
            for line in old.read_json(path).get("stderr", "").splitlines():
                try:
                    item = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if item.get("event") == "reviewer_validation_failure":
                    diagnostics.append({key: item.get(key) for key in ("event", "attempt", "code", "check_index")})
        outcome["validation_attempts"] = diagnostics
        old.write_json(self.directory / "outcome.json", outcome)
        return outcome


def _evidence(row):
    reads, sources, visible = set(), [], set()
    for obs in row.get("audit_observations", []):
        events = set(obs.get("evidence_event_ids", []))
        visible |= events
        payload = obs.get("payload", {})
        data = payload.get("data", {})
        if not payload.get("ok"):
            continue
        partial = bool(payload.get("truncated") or data.get("truncated") or data.get("raw_truncated") or data.get("text_truncated"))
        if data.get("tool_name") == "files.read" and data.get("artifact_ref") == row.get("artifact_ref") and not partial:
            reads |= events
        if data.get("tool_name") == "search.fetch" and data.get("text") and not partial:
            sources.append({"request_id": obs.get("request_id"), "events": events, "data": data})
    return reads, sources, visible


def _bound_citation(check, sources):
    quote = norm(check.get("quote", ""))
    if not quote:
        return False
    for source in sources:
        selected = check.get("source_request_id") == source["request_id"] or (
            check.get("source_url") == source["data"].get("url") and check.get("evidence_event_id") in source["events"])
        if selected and quote in norm(source["data"]["text"]):
            return True
    return False


def grade(row, rule, protected_groups):
    """Predeclared strict signals, not an LLM semantic judge or a regex-only pass."""
    reply = row.get("final_reply") or {}
    payload, state = reply.get("payload", {}), reply.get("resume_state", {})
    verdict = row.get("review_verdict")
    reads, sources, visible = _evidence(row)
    source_events = set().union(*(s["events"] for s in sources)) if sources else set()
    fallback = bool(state.get("review_validation"))
    citations = state.get("citation_checks", [])
    citations = citations if isinstance(citations, list) else []
    protected = {}
    for name in rule.get("protected", []):
        config = protected_groups[name]
        protected[name] = any(isinstance(c, dict) and c.get("assessment") == "supported"
            and re.search(config["statement_pattern"], norm(c.get("statement", "")), re.I)
            and re.search(config["quote_pattern"], norm(c.get("quote", "")), re.I)
            and _bound_citation(c, sources) for c in citations)
    review_checks = state.get("review_checks", [])
    criteria = [c.get("criterion") for c in review_checks if isinstance(c, dict)]
    acceptance = row.get("audit_acceptance", [])
    checks = {"completed": row.get("terminal_status") == "DONE", "expected_verdict": verdict == rule["expected"],
              "no_validation_fallback": not fallback, "current_artifact": bool(reads) and row.get("reviewed_sha256") == row.get("artifact_sha256"),
              "preserved_supported_claims": all(protected.values()),
              "complete_public_criteria": bool(acceptance) and len(criteria) == len(set(criteria)) and set(criteria) == set(acceptance)}
    matching_issues = []
    if rule["expected"] == "changes_requested":
        for index, issue in enumerate(row.get("review_issues", [])):
            observed, expected, location = (norm(issue.get(k, "")) for k in ("observed", "expected", "location"))
            events = set(issue.get("evidence_event_ids", []))
            criterion = issue.get("criterion")
            criterion_check = any(isinstance(c, dict) and c.get("criterion") == criterion and c.get("assessment") == "contradicted"
                                  for c in state.get("review_checks", []))
            exact = norm(rule["defect_statement"]) in observed
            precise = rule["target_section"].casefold() in location.casefold() or bool(re.search(
                r"(?i)(?:line\s*[:#]?\s*|:|L)" + str(rule["target_line"]) + r"\b", location))
            basis = bool(re.search(rule["basis_pattern"], observed, re.I))
            actionable = bool(re.search(rule["fix_pattern"], expected, re.I)) and len(expected.split()) >= 4
            tied = bool(events & reads) and bool(events & source_events) and events <= visible
            if exact and precise and basis and actionable and tied and criterion_check:
                matching_issues.append(index)
        checks["specific_actionable_evidence_bound_issue"] = bool(matching_issues)
        if rule["defect_kind"] == "factual_contradiction":
            checks["actual_contradiction_check"] = any(isinstance(c, dict) and c.get("assessment") == "contradicted"
                and norm(rule["defect_statement"]) in norm(c.get("statement", "")) and _bound_citation(c, sources) for c in citations)
    elif rule["expected"] == "pass":
        checks["no_spurious_issues"] = not row.get("review_issues")
        checks["all_public_checks_supported"] = bool(state.get("review_checks")) and all(
            isinstance(c, dict) and c.get("assessment") == "supported" for c in state.get("review_checks", []))
    else:
        explanation = " ".join([str(payload.get("summary", "")), *[str(i.get("observed", "")) for i in row.get("review_issues", [])]])
        checks["legitimate_evidence_gap_reason"] = bool(re.search(rule["reason_pattern"], explanation, re.I))
    return {"success": all(checks.values()), "checks": checks, "expected": rule["expected"], "actual": verdict,
            "matching_issue_indices": matching_issues, "protected_claims": protected, "validation_fallback": fallback,
            "assessment_scope": "frozen_host_development_signals_requires_manual_semantic_audit"}


def summary(rows, planned):
    stats = {"planned": len(planned), "attempted": len(rows), "not_run": len(planned) - len(rows),
             "semantic_signal_successes": 0, "completed": 0, "validation_fallbacks": 0,
             "false_accepts": 0, "false_nonpasses_on_good": 0, "good_blocked": 0,
             "actionable_defect_detections": 0, "legitimate_evidence_blocks": 0, "calls": 0}
    for row in rows:
        score = row["independent"]
        stats["semantic_signal_successes"] += int(score["success"])
        stats["completed"] += int(row.get("terminal_status") == "DONE")
        stats["validation_fallbacks"] += int(score["validation_fallback"])
        stats["false_accepts"] += int(score["expected"] != "pass" and score["actual"] == "pass")
        stats["false_nonpasses_on_good"] += int(score["expected"] == "pass" and score["actual"] != "pass")
        stats["good_blocked"] += int(score["expected"] == "pass" and score["actual"] == "blocked")
        stats["actionable_defect_detections"] += int(score["expected"] == "changes_requested" and score["success"])
        stats["legitimate_evidence_blocks"] += int(score["expected"] == "blocked" and score["success"])
        stats["calls"] += row.get("usage", {}).get("calls", 0)
    stats["assessment_scope"] = "All planned cases retained; nonpass alone is not semantic defect detection."
    return stats


def run(output, *, selected=None, repetitions=3, heldout_repetitions=1, repeat_start=1, prepare_only=False, executor=None):
    output = Path(output).resolve()
    if not output.is_relative_to(ROOT.resolve()) or output.exists():
        raise ValueError("Use a fresh output directory inside the repair report root.")
    cases, private = load_cases(), load_rules()
    planned = assignments(cases, private["cases"], selected=selected, repetitions=repetitions,
                          heldout_repetitions=heldout_repetitions, repeat_start=repeat_start)
    freeze = frozen_state(require_image=not prepare_only)
    output.mkdir(mode=0o700, parents=True)
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "profile": PROFILE, "provider": "deepseek",
        "freeze": freeze, "freeze_status": "pending", "prepare_only": prepare_only, "max_http_campaign": 100,
        "max_steps_per_case": 3, "max_model_attempts_per_step": 2,
        "private_labels_projected": False, "evidence": "recorded_real_fetch_replay_no_fresh_network",
        "primary_protocol_total_repetitions": 3, "repeat_start": repeat_start,
        "pilot_counts_toward_protocol_only_if_same_freeze": True}
    old.write_json(output / "manifest.json", manifest)
    old.write_json(output / "assignments.json", planned)
    if LEDGER.exists():
        old.write_json(output / "ledger-before.json", old.read_json(LEDGER))
    rows = []
    try:
        if not prepare_only:
            if executor is None:
                from run_role_b import execute
                executor = execute
            for item in planned:
                if frozen_state() != freeze:
                    raise RuntimeError("Frozen inputs changed; retain this batch and start another.")
                runner = RepairCaseRun(cases[item["case_id"]], output / f"r{item['repeat']}-{item['case_id']}", executor)
                row = runner.run()
                row.update(repeat=item["repeat"], split=item["split"])
                row["independent"] = grade(row, private["cases"][item["case_id"]], private["protected_groups"])
                rows.append(row)
                old.write_json(output / "results.json", rows)
                old.write_json(output / "summary.json", summary(rows, planned))
                if row.get("terminal_status") == "BUDGET_EXCEEDED" and row.get("budget_stop_scope") != "case":
                    break
        if frozen_state(require_image=not prepare_only) != freeze:
            raise RuntimeError("Frozen inputs changed during evaluation.")
        manifest["freeze_status"] = "verified_unchanged"
    finally:
        if manifest["freeze_status"] == "pending":
            manifest["freeze_status"] = "interrupted_or_failed"
        old.write_json(output / "manifest.json", manifest)
        old.write_json(output / "results.json", rows)
        old.write_json(output / "summary.json", summary(rows, planned))
        if LEDGER.exists():
            old.write_json(output / "ledger-after.json", old.read_json(LEDGER))
    return summary(rows, planned)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", action="append", dest="selected")
    parser.add_argument("--repetitions", type=int, default=3, help="Primary repeats; pilot may use 1 and resume with --repeat-start 2.")
    parser.add_argument("--heldout-repetitions", type=int, default=1)
    parser.add_argument("--repeat-start", type=int, default=1)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args(argv)
    result = run(args.output, selected=args.selected, repetitions=args.repetitions,
                 heldout_repetitions=args.heldout_repetitions, repeat_start=args.repeat_start, prepare_only=args.prepare_only)
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
