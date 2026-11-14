#!/usr/bin/env python3
"""Bounded local Researcher -> artifact -> Reviewer smoke controller.

Uses only the Python standard library on the trusted host. Tool actions never
spawn children or receive credentials. Real decisions come from role workers;
the optional mock mode supplies visibly fixed responses for plumbing tests.
"""

from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

ROOT = Path("/home/aurora/evocollab-sandbox")
SOURCE_URL = "https://www.iana.org/help/example-domains"
REPORT_NAME = "research-report.md"
MAX_CALLS = 6
ACCEPTANCE = [
    "The report accurately states that example.com and example.org are maintained for documentation examples.",
    "The report accurately states that production applications must not depend on the example domains' HTTP service.",
    "The report cites https://www.iana.org/help/example-domains and distinguishes its source evidence from speculation.",
]


def load_source(path: Path) -> dict:
    if path.is_symlink() or path.stat().st_size > 65536:
        raise ValueError("Source receipt must be a bounded regular JSON file.")
    source = json.loads(path.read_text(encoding="utf-8"))
    data = source.get("data", {})
    if (source.get("ok") is not True or source.get("error") is not None
            or source.get("truncated", False) or data.get("truncated", False)
            or data.get("url") != SOURCE_URL or data.get("status") != "fetched"
            or not isinstance(data.get("source_id"), str)
            or not isinstance(data.get("text"), str) or not data["text"].strip()
            or not isinstance(source.get("request_id"), str)):
        raise ValueError("The original successful IANA fetch receipt is required.")
    return source


def observation(receipt: dict, event: str) -> dict:
    return {"request_id": receipt["request_id"], "type": "tool",
            "status": "success" if receipt["ok"] else "error",
            "payload": deepcopy(receipt), "evidence_event_ids": [event]}


def safe_json(path: Path, data: dict) -> None:
    # A fresh run directory is private, and output never contains the key.
    if path.is_symlink():
        raise ValueError("Output files cannot be symbolic links.")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    path.chmod(0o600)


def sanitized(value):
    """Defense in depth around launcher output before any case/result is saved."""
    if isinstance(value, str):
        key = os.environ.get("EVO_LLM_API_KEY", "")
        if key:
            value = value.replace(key, "[redacted]")
        return re.sub(r"(?i)(bearer\s+)[^\s\"']+", r"\1[redacted]", value)
    if isinstance(value, list):
        return [sanitized(item) for item in value]
    if isinstance(value, dict):
        return {key: ("[redacted]" if re.sub(r"[^a-z]", "", key.lower()) in
                     {"apikey", "authorization", "password", "secret", "credentials"} else sanitized(item))
                for key, item in value.items()}
    return value


class SmokeController:
    def __init__(self, source: dict, output: Path, *, real: bool, execute):
        self.source, self.output, self.real, self.execute = deepcopy(source), output, real, execute
        self.run_id = "live-b-" + uuid.uuid4().hex[:12]
        self.scope = "group:" + self.run_id
        self.steps = 0
        self.started = time.monotonic()
        self.usage = {name: 0 for name in ("calls", "prompt_tokens", "completion_tokens", "total_tokens")}
        self.ref = None
        self.snapshot = None
        self.version = 0
        self.contexts = {}
        self.output.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.work = self.output / "work"
        self.work.mkdir(mode=0o700)
        (self.output / "artifacts").mkdir(mode=0o700)
        safe_json(self.output / "source-receipt.json", sanitized(self.source))

    def context(self, role: str) -> dict:
        return self.contexts.setdefault(role, {"phase": "work", "messages": [], "memories": [],
            "observations": [observation(self.source, "source-fetched")], "resume_state": {},
            "remaining_budget": {"steps_remaining": MAX_CALLS, "remaining_seconds": 300.0}})

    def task(self, role: str) -> dict:
        goal = (f"Use the supplied successful IANA source receipt to write a short Markdown report at {REPORT_NAME}. "
                "Explain the two facts in the acceptance criteria, cite the exact source URL, and export the real report. "
                "This local smoke supports files.write(path,content,mode=create/update,expected_sha256 for updates), "
                "artifacts.export(paths), and cached search.fetch for that same URL. The source has already been fetched."
                if role == "researcher" else
                "Independently review the exact submitted report against all public acceptance criteria and the supplied IANA source. "
                "Read the exact input using files.read with arguments {artifact_ref: the complete task.inputs[0]}. "
                "Then choose pass, changes_requested, or blocked based on the actual read content. "
                "This document requires semantic/source checks, not executable tests. Record criterion checks and genuine evidence IDs.")
        return {"schema_version": "1", "run_id": self.run_id, "task_id": role + "-task",
                "assigned_agent": role, "scope_id": self.scope, "task_kind": "work" if role == "researcher" else "review",
                "goal": goal, "inputs": [] if role == "researcher" else [deepcopy(self.ref)], "acceptance": ACCEPTANCE}

    def mock_reply(self, role: str) -> dict:
        # Explicit test-only decisions; never consulted in real mode.
        events = [event for obs in self.context(role)["observations"] for event in obs["evidence_event_ids"]]
        if role == "researcher" and not (self.work / REPORT_NAME).exists():
            return {"kind": "tool", "payload": {"tool_name": "files.write", "arguments": {
                "path": REPORT_NAME, "mode": "create", "content": "# Example domains\n\n"
                "IANA maintains example.com and example.org for documentation examples. "
                "Production applications must not depend on their HTTP service.\n\nSource: " + SOURCE_URL}}}
        if role == "researcher" and self.ref is None:
            return {"kind": "tool", "payload": {"tool_name": "artifacts.export", "arguments": {"paths": [REPORT_NAME]}}}
        if role == "researcher":
            return {"kind": "submit", "payload": {"result_type": "research", "summary": "Mock model report ready.",
                    "artifact_refs": [self.ref], "evidence_event_ids": events}}
        if not any(obs["payload"].get("data", {}).get("tool_name") == "files.read" for obs in self.context(role)["observations"]):
            return {"kind": "tool", "payload": {"tool_name": "files.read", "arguments": {"artifact_ref": self.ref}}}
        return {"kind": "submit", "payload": {"result_type": "review", "summary": "Fixed mock review after actual file read.",
                "artifact_refs": [], "reviewed_artifacts": [self.ref], "evidence_event_ids": events,
                "verdict": "pass", "issues": []}, "resume_state": {"review_checks": [
                    {"criterion": criterion, "evidence_event_ids": events} for criterion in ACCEPTANCE]}}

    def tool(self, role: str, payload: dict) -> dict:
        name, args = payload["tool_name"], payload["arguments"]
        request_id = f"tool-{self.steps}"
        result = {"request_id": request_id, "ok": True, "data": {"tool_name": name},
                  "artifact_refs": [], "error": None, "elapsed_ms": 0.0, "truncated": False}
        report = self.work / REPORT_NAME
        if name == "search.fetch" and args.get("url") == SOURCE_URL:
            result = deepcopy(self.source)
            result["request_id"] = request_id
            result["data"].update(tool_name="search.fetch", cache_reused=True,
                                  original_request_id=self.source["request_id"])
        elif role == "researcher" and name == "files.write":
            text = args.get("content")
            if args.get("path") != REPORT_NAME or not isinstance(text, str) or not 0 < len(text.encode()) <= 8192:
                raise ValueError("Only the bounded research report may be written.")
            if report.is_symlink():
                raise ValueError("Report cannot be a symbolic link.")
            mode = args.get("mode", "create")
            if mode == "create":
                with report.open("x", encoding="utf-8") as handle:
                    handle.write(text)
            elif mode == "update" and report.is_file() and args.get("expected_sha256") == hashlib.sha256(report.read_bytes()).hexdigest():
                report.write_text(text, encoding="utf-8")
            else:
                raise ValueError("Write mode or expected report hash is invalid.")
            result["data"].update(path=REPORT_NAME, sha256=hashlib.sha256(report.read_bytes()).hexdigest(), bytes=report.stat().st_size)
        elif role == "researcher" and name == "artifacts.export":
            if args.get("paths") != [REPORT_NAME] or not report.is_file() or report.is_symlink():
                raise ValueError("Export requires the actual research report.")
            content = report.read_bytes()
            self.version += 1
            self.snapshot = self.output / "artifacts" / f"research-report.v{self.version}.md"
            with self.snapshot.open("xb") as handle:
                handle.write(content)
            self.snapshot.chmod(0o400)
            self.ref = {"artifact_id": self.run_id + "-report", "version": self.version,
                        "sha256": hashlib.sha256(content).hexdigest(), "media_type": "text/markdown"}
            result["artifact_refs"] = [deepcopy(self.ref)]
            result["data"].update(artifact_ref=deepcopy(self.ref), paths=[REPORT_NAME])
        elif role == "reviewer" and name == "files.read":
            if args.get("artifact_ref", args.get("ref")) != self.ref or self.snapshot is None or self.snapshot.is_symlink():
                raise ValueError("Reviewer must read the exact submitted artifact reference.")
            content = self.snapshot.read_bytes()
            if hashlib.sha256(content).hexdigest() != self.ref["sha256"]:
                raise ValueError("The submitted snapshot hash changed.")
            result["data"].update(artifact_ref=deepcopy(self.ref), text=content.decode("utf-8"))
        else:
            raise ValueError("The requested tool needs a controller continuation outside this bounded smoke.")
        self.context(role)["observations"].append(observation(result, f"event-{self.steps}"))
        safe_json(self.output / f"{self.steps:02d}-{role}-tool.json", sanitized(result))
        return result

    def summary(self, status: str, *, reason: str = "", pending=None, review=None) -> dict:
        value = {"status": status, "mode": "real" if self.real else "mock", "run_id": self.run_id,
                 "model_usage": self.usage, "steps": self.steps, "artifact_ref": self.ref,
                 "artifact_path": str(self.snapshot) if self.snapshot else None,
                 "review_verdict": review.get("verdict") if review else None, "review": review,
                 "reason": reason, "pending_action": pending, "output_directory": str(self.output),
                 "source_url": SOURCE_URL, "source_request_id": self.source["request_id"],
                 "budget_ledger_reset": False, "elapsed_seconds": round(time.monotonic() - self.started, 2)}
        value = sanitized(value)
        safe_json(self.output / "summary.json", value)
        return value

    def run(self) -> dict:
        role = "researcher"
        while self.steps < MAX_CALLS and self.usage["calls"] < MAX_CALLS:
            self.steps += 1
            context = self.context(role)
            context["remaining_budget"] = {"steps_remaining": MAX_CALLS - self.usage["calls"],
                                           "remaining_seconds": max(0.0, 300 - (time.monotonic() - self.started))}
            case = {"task": self.task(role), "context": deepcopy(context)}
            if not self.real:
                reply = self.mock_reply(role)
                reply["task_id"] = case["task"]["task_id"]
                case["model_responses"] = [reply]
            case_path = self.output / f"{self.steps:02d}-{role}-case.json"
            safe_json(case_path, sanitized(case))
            try:
                execution = sanitized(self.execute(case_path, real=self.real))
                safe_json(self.output / f"{self.steps:02d}-{role}-result.json", execution)
                result = json.loads(execution.get("stdout", "{}"))
                usage = result.get("usage", {})
                for name in self.usage:
                    value = usage.get(name, 0)
                    if type(value) is not int or value < 0:
                        raise ValueError("Worker usage is invalid.")
                    self.usage[name] += value
                if not execution.get("ok") or not result.get("ok"):
                    return self.summary("FAILED", reason="The role worker failed; inspect the sanitized step result.", pending=result.get("reply"))
                reply = result["reply"]
                if reply.get("task_id") != case["task"]["task_id"]:
                    raise ValueError("Worker task identity mismatch.")
                context["resume_state"] = deepcopy(reply.get("resume_state", {}))
                kind, payload = reply["kind"], reply["payload"]
                if kind == "tool":
                    try:
                        self.tool(role, payload)
                    except (ValueError, OSError, KeyError, TypeError):
                        return self.summary("NEEDS_CONTINUATION", reason="Tool action was not executed: unsupported action or failed file/ref validation.", pending=reply)
                elif kind == "submit" and role == "researcher":
                    if payload.get("result_type") != "research" or self.ref is None or payload.get("artifact_refs") != [self.ref]:
                        raise ValueError("Research submission does not match the exported artifact.")
                    role = "reviewer"
                elif kind == "submit" and role == "reviewer":
                    if payload.get("result_type") != "review" or payload.get("reviewed_artifacts") != [self.ref]:
                        raise ValueError("Review does not match the submitted artifact.")
                    return self.summary("REVIEWED", review=payload)
                elif kind == "fail":
                    return self.summary("FAILED", reason="The role returned a structured failure.", pending=reply)
                else:
                    return self.summary("NEEDS_CONTINUATION", reason="The model requested an action outside this smoke, such as clarification or delegation.", pending=reply)
            except (ValueError, OSError, TypeError, KeyError):
                return self.summary("FAILED", reason="Controller or worker envelope validation failed; no further model call was made.")
        return self.summary("BUDGET_EXHAUSTED", reason="The bounded smoke stopped without a completed review; the shared persistent API ledger is unchanged.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "reports/roleb-source.json")
    parser.add_argument("--output", type=Path)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--mock", action="store_true")
    modes.add_argument("--real", action="store_true")
    args = parser.parse_args(argv)
    try:
        from run_role_b import execute
        output = args.output or ROOT / "reports/live-role-b" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
        if args.real and not output.resolve().is_relative_to(ROOT / "reports/live-role-b"):
            raise ValueError("Live reports must remain in the designated Linux report directory.")
        for part in (output, *output.parents):
            if part.is_symlink():
                raise ValueError("Report directory cannot contain symbolic links.")
        summary = SmokeController(load_source(args.source), output, real=args.real, execute=execute).run()
    except (ValueError, OSError, KeyError, TypeError):
        summary = {"status": "STARTUP_FAILED", "reason": "Source, output, or launcher validation failed; no automatic retry was performed."}
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["status"] == "REVIEWED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
