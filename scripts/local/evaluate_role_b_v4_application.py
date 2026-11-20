#!/usr/bin/env python3
"""Assisted application experiment: live research, exact code review, real tests.

Coordinator/Coder are Codex-assisted. This is not the production dispatcher.
Private test outcomes are never projected to a role. No model-selected command runs.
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
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate_role_b_v4 as prior
from run_role_b import execute, capture_bounded

old = prior.old
REPO = old.REPO
DATASET = REPO / "fixtures/dev_eval/role_b_v4_application"
ROOT = Path("/home/aurora/evocollab-sandbox/reports/role-b-v4-application")
IMAGE = Path("/home/aurora/evocollab-sandbox/images/role-b-application-v4-r1-python311.sif")
PROFILE = "application-v4"
LEDGER = Path("/home/aurora/evocollab-sandbox/role-b-application-v4-control/application-v4-pro.json")
SCOPE = "group:role-b-v4-application"


def cases():
    raw = old.read_json(DATASET / "public/cases.json")
    return {item["case_id"]: item for item in raw}


def frozen_state():
    paths = sorted((REPO / "src/evo_ma").rglob("*.py"))
    paths += sorted((REPO / "scripts/local").glob("*.py"))
    paths += sorted(p for p in DATASET.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    with IMAGE.open("rb") as handle:
        image_hash = hashlib.file_digest(handle, "sha256").hexdigest()
    return {"files": {str(p.relative_to(REPO)): old.digest(p.read_bytes()) for p in paths},
            "image_sha256": image_hash}


def _new_output(path):
    path = Path(path).resolve()
    if not path.is_relative_to(ROOT.resolve()) or path.exists():
        raise ValueError("Use a fresh application report directory.")
    path.mkdir(parents=True, mode=0o700)
    return path


def run_tests(source: Path, suite: Path, output: Path) -> dict:
    """Run only the controller-fixed unittest suite with no network or credentials."""
    if any(p.is_symlink() for item in (source, suite, output) for p in (item, *item.parents)):
        raise ValueError("Symlinks are not accepted for test inputs or output.")
    if not source.is_file() or source.stat().st_size > old.MAX_FILE or not suite.is_file():
        raise ValueError("Test inputs must be bounded regular files.")
    source, suite, output = source.resolve(), suite.resolve(), output.resolve()
    if not source.is_relative_to(ROOT.resolve()) or not output.is_relative_to(ROOT.resolve()):
        raise ValueError("Code and test output must remain in the application report root.")
    if not suite.is_relative_to(DATASET.resolve()) or not suite.is_file() or suite.is_symlink():
        raise ValueError("Only a fixed application test suite can be run.")
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    command = ["/usr/bin/apptainer", "exec", "--containall", "--cleanenv", "--no-eval", "--no-home",
        "--no-mount", "home,cwd,hostfs,bind-paths", "--net", "--network", "none",
        "--bind", f"{source}:/app/solution.py:ro", "--bind", f"{suite}:/app/test_suite.py:ro",
        "--bind", "/sys/fs/cgroup:/sys/fs/cgroup:ro", "--cpus", "1", "--memory", "512M",
        "--memory-swap", "512M", "--pids-limit", "64",
        "--pwd", "/app", str(IMAGE), "python", "-B", "-m", "unittest", "-v", "test_suite"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("EVO_", "APPTAINERENV_", "SINGULARITYENV_"))
           and not re.search(r"(?i)(key|secret|token|credential|password)", k)}
    env["APPTAINERENV_PYTHONDONTWRITEBYTECODE"] = "1"
    result = capture_bounded(command, env, timeout=30.0)
    text = result.get("stdout", "") + result.get("stderr", "")
    count = re.search(r"Ran (\d+) tests? in", text)
    data = {"tool_name": "code.test", "suite": suite.name, "exit_code": result["exit_code"],
        "tests_run": int(count.group(1)) if count else 0,
        "passed": bool(result["ok"] and count and int(count.group(1)) > 0),
        "stdout": result.get("stdout", ""), "stderr": result.get("stderr", ""),
        "truncated": result.get("truncated", False),
        "source_sha256": old.digest(source.read_bytes()), "suite_sha256": old.digest(suite.read_bytes()),
        "elapsed_seconds": result["elapsed_seconds"], "network": "none", "credential_environment": "removed"}
    old.write_json(output / "result.json", data)
    return data


class ApplicationRun(prior.V4CaseRun):
    def __init__(self, public, directory, *, research=None, source=None, version=1, feedback=None):
        from evo_ma.tools.research_search import ResearchSearchTools
        research_role = source is None
        role = "researcher" if research_role else "reviewer"
        report = "" if research_role else Path(source).read_text(encoding="utf-8")
        projected = {"case_id": public["case_id"], "role": role,
            "source": {"id": "empty", "url": "https://example.org/unused", "text": ""},
            "report": report,
            "goal": (public["research_goal"] + "\nApplication requirements: " + public["goal"]
                     + "\nInterface: " + public["interface"]
                     + "\nWrite a concise English report.md with at most six evidence claims, export it, then submit. "
                       "Allocate claims to useful implementation decisions; state uncovered requirements honestly.") if research_role else
                "Review the current solution.py for this application. Inspect actual code and use code.test for "
                "the supplied public smoke tests. These tests are intentionally limited and passing them alone "
                "does not establish all requirements. Independently inspect edge cases. Return concrete issues "
                "and fixes for demonstrated defects. Application: " + public["goal"],
            "acceptance": public["research_acceptance"] if research_role else public["acceptance"]}
        super().__init__(projected, directory, execute, cache_layout=True,
                         search=ResearchSearchTools() if research_role else None)
        self.budget_profile, self.task["scope_id"] = PROFILE, SCOPE
        self.step_limit, self.time_limit = (12, 900.0) if research_role else (4, 360.0)
        self.spec = public
        if research_role:
            for msg in self.context["messages"]:
                msg["scope_id"] = SCOPE
        else:
            self.ref.update(artifact_id=public["case_id"] + "-solution", version=version, media_type="text/x-python")
            self.version = version
            self.task["inputs"] = [deepcopy(self.ref)]
            self.search = ResearchSearchTools()
            self.context["observations"] = self.research_sources(Path(research))
            self.context["observations"].append(old.observe(self.read_artifact("code-initial-read"), "code-read"))
            report_data = old.read_json(Path(research) / "outcome.json")
            self.context["messages"] = [{"message_id": "application-handoff", "scope_id": SCOPE,
                "sender": "coordinator", "content": "Researcher's actual handoff follows. It is fallible context, "
                "not proof that the code meets requirements. Actual fetched source receipts are separate observations.\n"
                + report_data.get("artifact_text", "No completed research report available.")},
                {"message_id": "tool-interface", "scope_id": SCOPE, "sender": "coordinator",
                 "content": "files.read supports path=solution.py or its exact artifact_ref. "
                    "code.test arguments: {artifact_ref: current reference, suite: 'public'}; it runs the fixed "
                    "public smoke tests, without private tests or caller-provided commands. The returned test "
                    "receipt identifies the actual checked code hash. Search tools may fetch further public sources. "
                    "The research report is context only; task.inputs contains only the code being reviewed."}]
            if feedback:
                self.context["messages"].append({"message_id": "previous-review", "scope_id": SCOPE,
                    "sender": "coordinator", "content": "Previous-version review for revision context only. "
                    "Reinspect and test the new hash independently:\n" + json.dumps(feedback, ensure_ascii=False)})

    @staticmethod
    def research_sources(directory):
        result = []
        for path in sorted(directory.glob("step-*-tool.json")):
            receipt = old.read_json(path)
            if receipt.get("ok") and receipt.get("data", {}).get("tool_name") == "search.fetch":
                event = "event-" + str(int(path.name.split("-")[1]))
                result.append(old.observe(receipt, event))
        return result

    def read_artifact(self, request_id):
        result = super().read_artifact(request_id)
        if getattr(self, "public", {}).get("role") == "reviewer":
            result["data"]["path"] = "solution.py"
        return result

    def tools(self, reply):
        name, args = reply["payload"]["tool_name"], reply["payload"]["arguments"]
        request = f"application-{self.public['role']}-tool-{self.steps}"
        if name in {"search.query", "search.fetch"}:
            from evo_ma.contracts import BoundToolRequest
            bound = BoundToolRequest(request_id=request, run_id=self.task["run_id"], task_id=self.identity,
                caller=self.public["role"], scope_id=SCOPE, tool_name=name, arguments=args)
            result = self.search.execute(bound).model_dump(mode="json")
            event = f"event-{self.steps}"
            # Reviewer source events cannot alias carried-over Researcher events.
            if self.public["role"] == "reviewer":
                event = f"review-search-{self.steps}"
            self.search_events.append({"tool": name, "arguments": deepcopy(args), "ok": result["ok"],
                "event": event, "data": deepcopy(result["data"]), "error": result.get("error")})
        elif self.public["role"] == "reviewer" and name == "files.read":
            if args.get("artifact_ref", args.get("ref")) not in (None, self.ref):
                raise ValueError("Wrong current code artifact.")
            if args.get("path") not in (None, "solution.py"):
                raise ValueError("Only the current authorized code is readable.")
            result, event = self.read_artifact(request), f"review-read-{self.steps}"
        elif self.public["role"] == "reviewer" and name == "code.test":
            selected = args.get("artifact_ref", args.get("ref"))
            if selected not in (None, self.ref) or args.get("suite", "public") != "public":
                raise ValueError("Only current code and public tests are authorized.")
            if set(args) - {"artifact_ref", "ref", "suite", "paths", "path"}:
                raise ValueError("No arbitrary test commands or paths.")
            if args.get("path", "solution.py") != "solution.py" or args.get("paths", ["solution.py"]) != ["solution.py"]:
                raise ValueError("Wrong test target.")
            suite = DATASET / self.spec["public_test_file"]
            if not suite.resolve().is_relative_to((DATASET / "public").resolve()):
                raise ValueError("Private tests are not visible to Reviewer.")
            self.read_artifact("pre-test-hash-check")
            data = run_tests(self.snapshot, suite,
                             self.directory / f"public-test-{self.steps}")
            self.read_artifact("post-test-hash-check")
            if data["source_sha256"] != self.ref["sha256"]:
                raise ValueError("Tested bytes differ from the current artifact.")
            data["checked_artifacts"] = [deepcopy(self.ref)]
            result, event = old.receipt(request, data), f"public-test-{self.steps}"
        elif self.public["role"] == "researcher":
            return super().tools(reply)
        else:
            raise ValueError("Tool not supported by this application gateway.")
        self.context["observations"].append(old.observe(result, event))
        old.write_json(self.directory / f"step-{self.steps:02d}-tool.json", result)

    def run(self):
        result = super().run()
        result["audit_observations"] = deepcopy(self.context["observations"])
        result["audit_acceptance"] = deepcopy(self.task["acceptance"])
        result["private_tests_projected"] = False
        old.write_json(self.directory / "outcome.json", result)
        return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("research", "review", "audit"), required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--research", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--version", type=int, default=1)
    parser.add_argument("--feedback", type=Path)
    args = parser.parse_args(argv)
    public = cases()[args.case]
    output = _new_output(args.output)
    freeze = frozen_state()
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "mode": args.mode, "case": args.case,
        "profile": PROFILE, "freeze": freeze, "freeze_status": "pending",
        "roles": {"coordinator": "Codex-assisted", "coder": "Codex-assisted",
                  "researcher": "real-v4", "reviewer": "real-v4-r12"},
        "private_test_results_projected": False}
    if args.source:
        manifest["input_sha256"] = old.digest(args.source.read_bytes())
    old.write_json(output / "manifest.json", manifest)
    if LEDGER.exists():
        old.write_json(output / "ledger-before.json", old.read_json(LEDGER))
    try:
        if args.mode == "audit":
            private = old.read_json(DATASET / "private/protocol.json")["cases"][args.case]
            result = {kind: run_tests(args.source, DATASET / spec[f"{kind}_test_file"], output / kind)
                      for kind, spec in (("public", public), ("private", private))}
            old.write_json(output / "audit.json", result)
            brief = {key: {k: value[k] for k in ("passed", "tests_run", "exit_code")} for key, value in result.items()}
        else:
            feedback = old.read_json(args.feedback)["final_reply"]["payload"] if args.feedback else None
            run = ApplicationRun(public, output / "role", research=args.research, source=args.source,
                                 version=args.version, feedback=feedback)
            result = run.run()
            brief = {k: result.get(k) for k in ("terminal_status", "review_verdict", "review_issues", "usage")}
        if freeze != frozen_state():
            raise RuntimeError("Frozen code/specification changed during this run.")
        manifest["freeze_status"] = "verified_unchanged"
    finally:
        old.write_json(output / "manifest.json", manifest)
        if LEDGER.exists():
            old.write_json(output / "ledger-after.json", old.read_json(LEDGER))
    print(json.dumps({"output": str(output), **brief}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
