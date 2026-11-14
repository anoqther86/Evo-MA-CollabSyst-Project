#!/usr/bin/env python3
"""Trusted host runner for a bounded, paired Role B development evaluation.

Only this host process reads private checker configuration. Workers receive a
whitelisted public task, source snapshots and actual file receipts. No arbitrary
code or model-selected path is executed by this runner.
"""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
import time
import uuid

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from evo_ma.evaluation import evaluate, summarize

ROOT = Path("/home/aurora/evocollab-sandbox/reports/role-b-v2")
DATASET = REPO / "fixtures/dev_eval/role_b_v2"
BASELINE_COMMIT = "cc34ece"
MAX_FILE = 8192
MAX_JSON = 1024 * 1024
PROVIDERS = ("hkust-deepseek", "deepseek")
BUDGET_PROFILES = ("paired-v2", "repair-v2")
SOURCE_EVENT = "source-event"
READ_EVENT = "report-read"


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def image_digest(budget_profile="paired-v2"):
    filename = "role-b-v2-repair-python311.sif" if budget_profile == "repair-v2" else "role-b-v2-python311.sif"
    path = Path("/home/aurora/evocollab-sandbox/images") / filename
    if not path.is_file() or path.is_symlink():
        return None
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def source_fingerprints():
    paths = sorted((REPO / "src/evo_ma").rglob("*.py")) + [
        REPO / "scripts/local/evaluate_role_b_v2.py", REPO / "scripts/local/evaluate_role_b_campaign.py",
        REPO / "scripts/local/run_role_b.py", REPO / "pyproject.toml"]
    return {str(path.relative_to(REPO)): digest(path.read_bytes()) for path in paths}


def clean(value):
    if isinstance(value, str):
        key = os.environ.get("EVO_LLM_API_KEY", "")
        return value.replace(key, "[redacted]") if key else value
    if isinstance(value, list):
        return [clean(item) for item in value]
    if isinstance(value, dict):
        return {key: ("[redacted]" if re.sub(r"[^a-z]", "", key.lower()) in
                     {"apikey", "authorization", "credentials", "password", "secret"} else clean(item))
                for key, item in value.items()}
    return value


def read_json(path: Path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_JSON:
        raise ValueError("Expected a bounded regular JSON file.")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, value):
    if path.is_symlink():
        raise ValueError("Cannot write through a symbolic link.")
    path.write_text(json.dumps(clean(value), ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    path.chmod(0o600)


def observe(receipt, event):
    return {"request_id": receipt["request_id"], "type": "tool", "status": "success" if receipt["ok"] else "error",
            "payload": deepcopy(receipt), "evidence_event_ids": [event]}


def receipt(request_id, data, refs=()):
    return {"request_id": request_id, "ok": True, "data": data, "artifact_refs": list(refs),
            "error": None, "truncated": False, "elapsed_ms": 0.0}


def selected_public_cases(raw, selected):
    if not isinstance(raw, list) or not raw:
        raise ValueError("A nonempty public case list is required.")
    selected = set(selected) if selected is not None else None
    result, seen = [], set()
    for item in raw:
        identifier = item.get("case_id")
        if not isinstance(identifier, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", identifier) is None or identifier in seen:
            raise ValueError("Invalid or duplicate case identity.")
        seen.add(identifier)
        if selected is not None and identifier not in selected:
            continue
        role, source = item.get("role"), item.get("source", {})
        if role not in {"researcher", "reviewer"} or not isinstance(item.get("goal"), str):
            raise ValueError("Invalid public role or goal.")
        if not isinstance(item.get("acceptance"), list) or not all(isinstance(x, str) and x.strip() for x in item["acceptance"]):
            raise ValueError("Invalid public acceptance criteria.")
        if not isinstance(source, dict) or not all(isinstance(source.get(k), str) and source[k] for k in ("id", "url", "text")):
            raise ValueError("Invalid public source snapshot.")
        if len(source["text"].encode()) > 32768 or not source["url"].startswith("https://"):
            raise ValueError("Source snapshot exceeds the bounded public format.")
        # Explicit projection: arbitrary public-file metadata cannot enter workers.
        case = {"case_id": identifier, "role": role, "goal": item["goal"], "acceptance": list(item["acceptance"]),
                "source": {key: source[key] for key in ("id", "url", "text")}}
        if role == "reviewer":
            if not isinstance(item.get("report"), str) or len(item["report"].encode()) > MAX_FILE:
                raise ValueError("Reviewer needs a bounded public report.")
            case["report"] = item["report"]
        result.append(case)
    if selected is not None and (selected - seen or not selected):
        raise ValueError("Unknown or empty case selection.")
    return result


def normalized(text):
    return " ".join(text.split())


class CaseRun:
    def __init__(self, public, condition, directory, provider, executor, budget_profile="paired-v2"):
        if budget_profile not in BUDGET_PROFILES or condition not in {"v1", "v2"}:
            raise ValueError("Unsupported trusted run configuration.")
        self.public, self.condition, self.directory = public, condition, directory
        self.provider, self.executor = provider, executor
        self.budget_profile = budget_profile
        self.step_limit = 3 if public["role"] == "reviewer" else (8 if budget_profile == "repair-v2" else 6)
        self.time_limit = 600.0 if budget_profile == "repair-v2" else 300.0
        self.started = time.monotonic()
        self.steps = 0
        self.usage = {key: 0 for key in ("calls", "prompt_tokens", "completion_tokens", "total_tokens")}
        self.version, self.ref, self.snapshot = 0, None, None
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.work = directory / "work"
        self.work.mkdir(mode=0o700)
        self.report_path = self.work / "report.md"
        self.identity = "task-" + uuid.uuid4().hex[:16]
        src = public["source"]
        source = receipt("source-snapshot", {"tool_name": "search.fetch", "status": "fetched", "source_id": src["id"],
            "url": src["url"], "text": src["text"], "sha256": digest(src["text"].encode()),
            "retrieved_at": datetime.now(timezone.utc).isoformat(), "source_origin": "synthetic_fixture_snapshot",
            "cache_reused": True, "truncated": False})
        self.source = source
        self.context = {"phase": "work", "messages": [], "memories": [], "resume_state": {},
                        "observations": [observe(source, SOURCE_EVENT)],
                        "remaining_budget": {"steps_remaining": self.step_limit, "remaining_seconds": self.time_limit}}
        if public["role"] == "reviewer":
            self.report_path.write_text(public["report"], encoding="utf-8")
            self.freeze()
            self.context["observations"].append(observe(self.read_artifact("initial-read"), READ_EVENT))
        self.task = {"schema_version": "1", "run_id": "run-" + uuid.uuid4().hex[:16], "task_id": self.identity,
                     "assigned_agent": public["role"], "scope_id": "group:" + uuid.uuid4().hex[:16],
                     "task_kind": "review" if public["role"] == "reviewer" else "work",
                     "goal": public["goal"], "acceptance": public["acceptance"],
                     "inputs": [deepcopy(self.ref)] if self.ref else []}
        self.worker_cases = []

    def freeze(self):
        raw = self.report_bytes()
        self.version += 1
        self.snapshot = self.directory / f"artifact-v{self.version}.md"
        with self.snapshot.open("xb") as handle:
            handle.write(raw)
        self.snapshot.chmod(0o400)
        self.ref = {"artifact_id": self.identity + "-report", "version": self.version,
                    "sha256": digest(raw), "media_type": "text/markdown"}

    def report_bytes(self):
        if not self.report_path.is_file() or self.report_path.is_symlink() or self.report_path.stat().st_size > MAX_FILE:
            raise ValueError("Report is absent, oversized or not a regular file.")
        return self.report_path.read_bytes()

    def read_artifact(self, request_id):
        if self.snapshot is None or self.snapshot.is_symlink():
            raise ValueError("No authorized immutable artifact.")
        raw = self.snapshot.read_bytes()
        if len(raw) > MAX_FILE or digest(raw) != self.ref["sha256"]:
            raise ValueError("Artifact hash or byte limit failed.")
        return receipt(request_id, {"tool_name": "files.read", "artifact_ref": deepcopy(self.ref),
                                   "text": raw.decode("utf-8"), "sha256": digest(raw), "path": "report.md"})

    def save_case(self):
        self.context["remaining_budget"] = {"steps_remaining": max(1, self.step_limit - self.steps + 1),
            "remaining_seconds": max(0.0, self.time_limit - (time.monotonic() - self.started))}
        case = {"task": deepcopy(self.task), "context": deepcopy(self.context)}
        path = self.directory / f"step-{self.steps:02d}-case.json"
        write_json(path, case)
        self.worker_cases.append(str(path))
        return path

    def validated_claims(self, raw, text):
        if not isinstance(raw, list) or not 1 <= len(raw) <= 6:
            raise ValueError("v2 write requires the role's validated claim records.")
        seen = set()
        for claim in raw:
            if not isinstance(claim, dict) or set(claim) != {"claim_id", "statement", "source_url", "quote", "evidence_event_id", "limitations"}:
                raise ValueError("Malformed claim fields.")
            if not all(isinstance(value, str) and value.strip() for value in claim.values()):
                raise ValueError("Claim fields must contain text.")
            if claim["claim_id"] in seen or claim["source_url"] != self.public["source"]["url"]:
                raise ValueError("Claim identity or source does not match.")
            seen.add(claim["claim_id"])
            sources = [obs for obs in self.context["observations"] if claim["evidence_event_id"] in obs["evidence_event_ids"]
                       and obs["payload"].get("data", {}).get("tool_name") == "search.fetch"
                       and obs["payload"]["data"].get("url") == claim["source_url"]]
            if (normalized(claim["statement"]) not in normalized(text) or not any(
                normalized(claim["quote"]) in normalized(obs["payload"]["data"]["text"]) for obs in sources)):
                raise ValueError("Claim statement, quote or event does not match actual evidence.")
        return deepcopy(raw)

    def tools(self, reply):
        payload = reply["payload"]
        name, args = payload["tool_name"], payload["arguments"]
        request = f"tool-{self.steps}"
        if not isinstance(args, dict):
            raise ValueError("Tool arguments must be an object.")
        if name == "search.fetch" and args.get("url") == self.public["source"]["url"]:
            result = deepcopy(self.source)
            result["request_id"] = request
            result["data"].update(original_request_id=self.source["request_id"], cache_reused=True)
        elif self.public["role"] == "reviewer" and name == "files.read":
            if args.get("artifact_ref", args.get("ref")) not in (None, self.ref):
                raise ValueError("Wrong artifact reference.")
            if not (args.get("artifact_ref", args.get("ref")) == self.ref or args.get("path") == "report.md"):
                raise ValueError("Only the exact current report can be read.")
            result = self.read_artifact(request)
        elif self.public["role"] == "researcher" and name == "files.read" and args.get("path") == "report.md":
            raw = self.report_bytes()
            result = receipt(request, {"tool_name": name, "path": "report.md", "text": raw.decode(), "sha256": digest(raw)})
        elif self.public["role"] == "researcher" and name == "files.write":
            path, content = args.get("path"), args.get("content")
            if path != "report.md" or PurePosixPath(path).is_absolute() or not isinstance(content, str) or not 0 < len(content.encode()) <= MAX_FILE:
                raise ValueError("Only bounded report.md writes are available.")
            if set(args) - {"path", "content", "mode", "expected_sha256"} or self.report_path.is_symlink():
                raise ValueError("Untrusted write metadata or symlink.")
            claims = self.validated_claims(reply.get("resume_state", {}).get("claims"), content) if self.condition == "v2" else None
            if args.get("mode", "create") == "create":
                with self.report_path.open("x", encoding="utf-8") as handle:
                    handle.write(content)
            elif args.get("mode") == "update" and args.get("expected_sha256") == digest(self.report_bytes()):
                self.report_path.write_text(content, encoding="utf-8")
            else:
                raise ValueError("Unsafe write mode or stale expected hash.")
            result = receipt(request, {"tool_name": name, "path": "report.md", "sha256": digest(self.report_bytes())})
            if claims is not None:
                result["data"]["validated_claims"] = claims
        elif self.public["role"] == "researcher" and name == "artifacts.export" and args.get("paths") == ["report.md"]:
            self.freeze()
            result = receipt(request, {"tool_name": name, "paths": ["report.md"],
                "file_sha256": {"report.md": self.ref["sha256"]}, "artifact_ref": deepcopy(self.ref)}, [deepcopy(self.ref)])
        else:
            raise ValueError("Requested tool is outside the bounded evaluation gateway.")
        self.context["observations"].append(observe(result, f"event-{self.steps}"))
        write_json(self.directory / f"step-{self.steps:02d}-tool.json", result)

    def finish(self, status, *, payload=None, reason=""):
        result = {"condition": self.condition, "case_id": self.public["case_id"], "role": self.public["role"],
            "attempt": 1, "terminal_status": status, "reason": reason, "steps": self.steps,
            "execution_time_s": time.monotonic() - self.started, "usage": dict(self.usage),
            "currency_cost": None, "currency_cost_status": "not_queried", "artifact_ref": self.ref,
            "worker_case_files": self.worker_cases, "review_verdict": None, "review_issues": []}
        if self.ref:
            result["artifact_sha256"] = self.ref["sha256"]
        if self.snapshot:
            try:
                result["artifact_text"] = self.read_artifact("final-hash-check")["data"]["text"]
            except (OSError, ValueError, UnicodeError):
                result["terminal_status"] = "ARTIFACT_INVALID"
                result["reason"] = "Final exported artifact failed hash verification."
        elif self.report_path.exists():
            try:
                result["artifact_text"] = self.report_bytes().decode()
            except (OSError, ValueError, UnicodeError):
                pass
        if payload and self.public["role"] == "reviewer":
            result["review_verdict"] = payload.get("verdict")
            result["review_issues"] = payload.get("issues", [])
            reviewed = payload.get("reviewed_artifacts", [])
            result["reviewed_sha256"] = reviewed[0].get("sha256") if isinstance(reviewed, list) and len(reviewed) == 1 and isinstance(reviewed[0], dict) else None
        return clean(result)

    def run(self):
        for _ in range(self.step_limit):
            self.steps += 1
            path = self.save_case()
            try:
                envelope = clean(self.executor(path, real=True, provider=self.provider,
                                                agent_version=self.condition, budget_profile=self.budget_profile))
                write_json(self.directory / f"step-{self.steps:02d}-result.json", envelope)
                output = json.loads(envelope.get("stdout", "{}"))
                usage = output.get("usage", {})
                for key in self.usage:
                    count = usage.get(key, 0)
                    if type(count) is not int or count < 0:
                        raise ValueError("Invalid worker usage.")
                    self.usage[key] += count
                reply = output.get("reply")
                error = output.get("error") or {}
                reply_error = reply.get("payload", {}).get("error_code") if isinstance(reply, dict) and reply.get("kind") == "fail" else None
                code = reply_error or error.get("code")
                if code == "BUDGET_EXCEEDED":
                    message = (reply.get("payload", {}).get("message", "") if isinstance(reply, dict) else "") or error.get("message", "")
                    outcome = self.finish("BUDGET_EXCEEDED", reason="Worker budget rejected this request.")
                    outcome["budget_stop_scope"] = "case" if any(word in message.lower() for word in
                        ("input", "context", "deadline", "step budget", "time budget", "role budget")) else "condition"
                    return outcome
                if not envelope.get("ok") or not output.get("ok"):
                    status = "TIMED_OUT" if envelope.get("status") == "TIMEOUT" or code == "TIMEOUT" else "FAILED"
                    return self.finish(status, reason="Worker failed; see sanitized result.")
                if not isinstance(reply, dict) or reply.get("task_id") != self.identity:
                    raise ValueError("Worker reply identity mismatch.")
                payload, kind = reply["payload"], reply["kind"]
                self.context["resume_state"] = deepcopy(reply.get("resume_state", {}))
                if kind == "tool":
                    try:
                        self.tools(reply)
                    except (ValueError, TypeError, KeyError, OSError, UnicodeError):
                        return self.finish("TOOL_REJECTED", reason="Requested action failed path, evidence, size or hash validation.")
                elif kind == "submit":
                    if self.public["role"] == "reviewer":
                        if payload.get("result_type") != "review" or payload.get("reviewed_artifacts") != [self.ref]:
                            return self.finish("INVALID_REPLY", payload=payload, reason="Review does not match the submitted artifact.")
                    elif payload.get("result_type") != "research" or self.ref is None or payload.get("artifact_refs") != [self.ref]:
                        return self.finish("INVALID_REPLY", reason="Submission does not match the actual export.")
                    return self.finish("DONE", payload=payload)
                elif kind == "ask_human":
                    return self.finish("WAITING_HUMAN", reason="Model requested clarification; no automatic response was invented.")
                elif kind == "fail":
                    return self.finish("FAILED", reason="Role returned a structured failure.")
                else:
                    return self.finish("NEEDS_CONTINUATION", reason="Action is outside this bounded development runner.")
            except Exception:
                # Never echo arbitrary exception strings: they may contain a key.
                return self.finish("FAILED", reason="Host/launcher error or invalid response; no automatic retry.")
        return self.finish("STEP_LIMIT", reason="Per-case bounded step limit reached.")


def render_report(summary):
    lines = ["# Role B v1/v2 development evaluation", "", "Synthetic public source snapshots; independent host-only grading.", "",
             "Preparation only: no workers or models were invoked." if summary.get("prepare_only") else "Executed conditions are recorded below; inspect all failure states in summary.json.", "",
             "| Condition | Assigned | Successful | Completion | False accepts | False rejects | Calls | Tokens | Time (s) |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for condition, stats in summary["conditions"].items():
        lines.append(f"| {condition} | {stats['assigned']} | {stats['successful']} | {stats['completion_rate']:.3f} | "
                     f"{stats['false_accepts']} | {stats['false_rejects']} | {stats['calls']} | {stats['total_tokens']} | {stats['execution_time_s']['total']:.3f} |")
    lines += ["", "All assigned cases, failures, ungraded outcomes and budget-skipped cases remain in denominators.",
              "Usage is reported by workers. Monetary cost was not queried or inferred from tokens.",
              "This small development set does not establish statistical improvement or hidden-test performance.", ""]
    return "\n".join(lines)


def run(public_path, private_path, output, *, provider="hkust-deepseek", selected_cases=None,
        prepare_only=False, executor=None, budget_profile="paired-v2", versions=("v1", "v2"), order_offset=0):
    preparation_started = time.monotonic()
    public_path, private_path, output = Path(public_path), Path(private_path), Path(output)
    if provider not in PROVIDERS:
        raise ValueError("Unsupported provider.")
    if budget_profile not in BUDGET_PROFILES or not versions or len(set(versions)) != len(versions) or not set(versions) <= {"v1", "v2"}:
        raise ValueError("Unsupported trusted versions or budget profile.")
    public = selected_public_cases(read_json(public_path), selected_cases)
    private = read_json(private_path)
    if not isinstance(private, dict) or not isinstance(private.get("cases"), dict):
        raise ValueError("Invalid host checker configuration.")
    dataset_load_time_s = time.monotonic() - preparation_started
    for path in (output, *output.parents):
        if path.is_symlink():
            raise ValueError("Output cannot contain symlinks.")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    if executor is None and not prepare_only:
        from run_role_b import execute
        executor = execute
    assignments, order = [], []
    for index, case in enumerate(public):
        for condition in (("v1", "v2") if (index + order_offset) % 2 == 0 else ("v2", "v1")):
            if condition not in versions:
                continue
            check = private["cases"].get(case["case_id"], {})
            assignment = {"condition": condition, "case_id": case["case_id"], "role": case["role"],
                          "level": check.get("level", "review" if case["role"] == "reviewer" else "top")}
            if case["role"] == "reviewer":
                assignment["review_label"] = check.get("review_label")
            assignments.append(assignment)
            order.append((case, condition))
    manifest = {"schema_version": "1", "created_at": datetime.now(timezone.utc).isoformat(),
        "worker_image_sha256": image_digest(budget_profile), "dataset_load_time_s": dataset_load_time_s,
        "checker_configuration_filename": private_path.name,
        "source_network_fetch_time_s": 0.0,
        "public_dataset_sha256": digest(public_path.read_bytes()), "private_checker_sha256": digest(private_path.read_bytes()),
        "variant_sources": {"v1": BASELINE_COMMIT, "v2": "local-working-tree"},
        "host_source_sha256": source_fingerprints(),
        "settings": {"provider": provider, "agent_versions": list(versions), "budget_profile": budget_profile,
                     "requested_model": "deepseek/deepseek-v4-pro-0813" if provider == "hkust-deepseek" else "deepseek-v4-pro",
                     "max_output_tokens": 4096 if budget_profile == "repair-v2" else 2048,
                     "model_timeout_s": 60 if budget_profile == "repair-v2" else 30,
                     "prepare_only": prepare_only, "max_reviewer_steps": 3,
                     "max_researcher_steps": 8 if budget_profile == "repair-v2" else 6,
                     "task_timeout_s": 600 if budget_profile == "repair-v2" else 300,
                     "max_report_bytes": MAX_FILE, "condition_order": "alternating_within_case",
                     "source_origin": "synthetic_fixture_snapshot", "memory": "disabled",
                     "order_offset": order_offset,
                     "provider_call_cap": (20 if provider == "deepseek" else 200) if budget_profile == "repair-v2" else (24 if provider == "hkust-deepseek" else 2),
                     "cross_provider_per_version_call_cap": 100 if budget_profile == "repair-v2" else None},
        "assignments": assignments, "budget_ledger_reset": False}
    write_json(output / "run_manifest.json", manifest)
    results, budget_exhausted, cancelled = [], set(), False
    for case, condition in order:
        started = time.monotonic()
        runner = None
        try:
            runner = CaseRun(case, condition, output / f"{case['case_id']}-{condition}", provider, executor, budget_profile)
            if prepare_only:
                runner.save_case()
                outcome = runner.finish("PREPARED", reason="No worker or model call was made.")
            elif condition in budget_exhausted or cancelled:
                outcome = runner.finish("NOT_RUN_BUDGET" if condition in budget_exhausted else "NOT_RUN_CANCELLED",
                    reason="A prior case exhausted the shared provider budget or the run was interrupted.")
            else:
                outcome = runner.run()
                if outcome["terminal_status"] == "BUDGET_EXCEEDED":
                    if budget_profile == "paired-v2":
                        budget_exhausted.update(versions)
                    elif outcome.get("budget_stop_scope") != "case":
                        budget_exhausted.add(condition)
        except (Exception, KeyboardInterrupt) as error:
            interrupted = isinstance(error, KeyboardInterrupt)
            cancelled = cancelled or interrupted
            outcome = {"condition": condition, "case_id": case["case_id"], "role": case["role"], "attempt": 1,
                       "terminal_status": "CANCELLED" if interrupted else "FAILED",
                       "reason": "Host preparation/persistence failed or execution was interrupted; the task remains assigned.",
                       "execution_time_s": time.monotonic() - started,
                       "usage": dict(runner.usage) if runner is not None else {"calls": 0, "total_tokens": 0},
                       "usage_may_be_incomplete": True}
        checker = private["cases"].get(case["case_id"], {})
        outcome["independent"] = evaluate(checker.get("checker_id"), checker.get("config", {}), outcome)
        results.append(outcome)
        with (output / "case_results.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(clean(outcome), ensure_ascii=False, allow_nan=False) + "\n")
        (output / "case_results.jsonl").chmod(0o600)
    summary = summarize(assignments, results)
    summary.update({"prepare_only": prepare_only, "output_directory": str(output), "provider": provider,
                    "currency_cost": None, "currency_cost_status": "not_queried", "budget_ledger_reset": False})
    write_json(output / "summary.json", summary)
    (output / "report.md").write_text(render_report(summary), encoding="utf-8")
    (output / "report.md").chmod(0o600)
    return clean(summary)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--real", action="store_true")
    mode.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--provider", choices=PROVIDERS, default="hkust-deepseek")
    parser.add_argument("--budget-profile", choices=BUDGET_PROFILES, default="paired-v2")
    parser.add_argument("--versions", default="v1,v2", help="Trusted agent versions: v1, v2, or v1,v2.")
    parser.add_argument("--checker-revision", choices=("original", "contract-v2", "contract-v3"), default="contract-v3",
                        help="Original reproduces the first pilot's overly strict issue-field rule.")
    parser.add_argument("--cases", help="Comma-separated public case IDs; both conditions run for each.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    output = args.output or ROOT / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
    try:
        if not output.resolve().is_relative_to(ROOT.resolve()) or output.resolve().is_relative_to(REPO.resolve()):
            raise ValueError("CLI outputs must remain in the external Linux report root.")
        private_name = {"original": "checks.json", "contract-v2": "checks-v2.json", "contract-v3": "checks-v3.json"}[args.checker_revision]
        summary = run(DATASET / "public/cases.json", DATASET / "private" / private_name, output,
                      provider=args.provider, selected_cases=args.cases.split(",") if args.cases else None,
                      prepare_only=args.prepare_only, budget_profile=args.budget_profile,
                      versions=tuple(args.versions.split(",")))
    except (OSError, ValueError, TypeError, KeyError):
        print(json.dumps({"status": "STARTUP_FAILED", "reason": "Dataset, selection, output or startup validation failed."}))
        return 1
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
