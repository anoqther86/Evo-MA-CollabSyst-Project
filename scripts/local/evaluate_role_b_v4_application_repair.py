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
DATASET = REPO / "fixtures/dev_eval/role_b_v4_application_repair"
ROOT = Path("/home/aurora/evocollab-sandbox/reports/role-b-v4-application-repair")
IMAGE = Path("/home/aurora/evocollab-sandbox/images/role-b-application-repair-v4-r6-python311.sif")
PROFILE = "application-repair-v4"
LEDGER = Path("/home/aurora/evocollab-sandbox/role-b-application-repair-v4-control/application-repair-v4-pro.json")
SCOPE = "group:role-b-v4-application-repair"
MAX_ACTION_RECOVERIES = 3  # r4: one additional validation after deterministic report rendering; original task budget stays fixed.
IMPORT_ROOTS = (ROOT, Path("/home/aurora/evocollab-sandbox/reports/role-b-v4-application"))


def amendments():
    return {item["amendment_id"]: item for item in old.read_json(DATASET / "public/amendments.json")}


def cases():
    raw = old.read_json(DATASET / "public/cases.json")
    result = {item["case_id"]: item for item in raw}
    for item in amendments().values():
        for key in ("updated_case", "resolved_case"):
            if key in item:
                result[item[key]["case_id"]] = item[key]
    return result


def input_file(path, *, checkpoint=False, max_bytes=None):
    """Read only regular, bounded experiment files; never follow an alias."""
    path = Path(path)
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Symlink input is not authorized.")
    path = path.resolve()
    roots = (ROOT,) if checkpoint else (ROOT, *IMPORT_ROOTS[1:])
    if not any(path.is_relative_to(root.resolve()) for root in roots):
        raise ValueError("Input is outside the fixed experiment roots.")
    if not path.is_file() or path.stat().st_size > (max_bytes or old.MAX_FILE):
        raise ValueError("Input is absent or exceeds its byte limit.")
    return path


def role_requirements(public, role):
    if role == "researcher":
        goal = (public["research_goal"] + "\nApplication requirements: " + public["goal"]
                + "\nInterface: " + public["interface"]
                + "\nWrite a concise English report.md with at most six source-bound evidence claims, export it, then submit. "
                  "Provide resume_state.handoff with status, addressed_criteria, gaps, implementation_steps and test_ideas. "
                  "Cover each research acceptance criterion exactly once as addressed or a gap. Give concrete implementation "
                  "and test proposals, clearly labeled as unexecuted application design. A useful partial handoff is allowed: "
                  "preserve honest gaps and their next actions instead of claiming unsupported coverage.")
        return goal, deepcopy(public["research_acceptance"])
    return ("Review the current solution.py for this application. Inspect actual code and use code.test for "
            "the supplied public smoke tests. These tests are intentionally limited and passing them alone "
            "does not establish all requirements. Independently inspect edge cases. Return concrete issues "
            "and fixes for demonstrated defects. Application: " + public["goal"], deepcopy(public["acceptance"]))


def completed_action_failure(envelope, output):
    """The launcher exits 1 for a completed structured role fail, not just transport errors."""
    from evo_ma.contracts import AgentReply
    if (envelope.get("ok") is not False or envelope.get("status") != "FAILED"
            or type(envelope.get("exit_code")) is not int or envelope["exit_code"] != 1
            or envelope.get("truncated") or output.get("ok") is not True or output.get("error") is not None):
        return False
    try:
        reply = AgentReply.model_validate(output.get("reply"))
    except (ValueError, TypeError):
        return False
    return reply.kind == "fail" and reply.payload.error_code == "INVALID_REPLY"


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


def run_tests(source: Path, suite: Path, output: Path, *, regression_suite: Path | None = None) -> dict:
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
    if regression_suite is not None:
        regression_suite = input_file(regression_suite, checkpoint=True)
    before = {"source": old.digest(source.read_bytes()), "public": old.digest(suite.read_bytes())}
    if regression_suite is not None:
        before["regression"] = old.digest(regression_suite.read_bytes())
    output.mkdir(parents=True, mode=0o700, exist_ok=False)
    command = ["/usr/bin/apptainer", "exec", "--containall", "--cleanenv", "--no-eval", "--no-home",
        "--no-mount", "home,cwd,hostfs,bind-paths", "--net", "--network", "none",
        "--bind", f"{source}:/app/solution.py:ro", "--bind", f"{suite}:/app/test_suite.py:ro",
        "--bind", "/sys/fs/cgroup:/sys/fs/cgroup:ro", "--cpus", "1", "--memory", "512M",
        "--memory-swap", "512M", "--pids-limit", "64",
        "--pwd", "/app", str(IMAGE), "python", "-B", "-m", "unittest", "-v", "test_suite"]
    if regression_suite is not None:
        command[command.index("--pwd"):command.index("--pwd")] = ["--bind", f"{regression_suite}:/app/regression_suite.py:ro"]
        command.append("regression_suite")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("EVO_", "APPTAINERENV_", "SINGULARITYENV_"))
           and not re.search(r"(?i)(key|secret|token|credential|password)", k)}
    env["APPTAINERENV_PYTHONDONTWRITEBYTECODE"] = "1"
    result = capture_bounded(command, env, timeout=30.0)
    if (old.digest(source.read_bytes()) != before["source"] or old.digest(suite.read_bytes()) != before["public"]
            or (regression_suite is not None and old.digest(regression_suite.read_bytes()) != before["regression"])):
        raise ValueError("Code or test input bytes changed during execution.")
    text = result.get("stdout", "") + result.get("stderr", "")
    count = re.search(r"Ran (\d+) tests? in", text)
    data = {"tool_name": "code.test", "suite": suite.name, "exit_code": result["exit_code"],
        "tests_run": int(count.group(1)) if count else 0,
        "passed": bool(result["ok"] and count and int(count.group(1)) > 0),
        "stdout": result.get("stdout", ""), "stderr": result.get("stderr", ""),
        "truncated": result.get("truncated", False),
        "source_sha256": old.digest(source.read_bytes()), "suite_sha256": old.digest(suite.read_bytes()),
        "elapsed_seconds": result["elapsed_seconds"], "network": "none", "credential_environment": "removed"}
    if regression_suite is not None:
        data.update(regression_suite_sha256=before["regression"],
            test_suite_hashes={"test_suite": before["public"], "regression_suite": before["regression"]},
            test_suite_modules=["test_suite", "regression_suite"],
            supplementary_test_origin="adaptive_public_regression_from_coder_feedback")
    old.write_json(output / "result.json", data)
    return data


class ApplicationRun(prior.V4CaseRun):
    def __init__(self, public, directory, *, research=None, source=None, version=1, feedback=None,
                 amendment=None, inject_after=None, coder_response=None, regression_suite=None):
        from evo_ma.tools.research_search import ResearchSearchTools
        research_role = source is None
        if research_role and (coder_response is not None or regression_suite is not None):
            raise ValueError("Coder response and regression inputs are only authorized for code review.")
        role = "researcher" if research_role else "reviewer"
        report = "" if research_role else input_file(source).read_text(encoding="utf-8")
        goal, acceptance = role_requirements(public, role)
        projected = {"case_id": public["case_id"], "role": role,
            "source": {"id": "empty", "url": "https://example.org/unused", "text": ""},
            "report": report,
            "goal": goal, "acceptance": acceptance}
        super().__init__(projected, directory, execute, cache_layout=True,
                         search=ResearchSearchTools() if research_role else None)
        self.budget_profile, self.task["scope_id"] = PROFILE, SCOPE
        self.step_limit, self.time_limit = (16, 1200.0) if research_role else (6, 480.0)
        self.spec = deepcopy(public)
        self.amendment, self.inject_after = deepcopy(amendment), inject_after
        self.amendment_applied, self.human_updates = False, []
        self.action_recovery_count, self.action_failure_history, self.checkpoint_history = 0, [], []
        self.resume_from = None
        self.supplementary_inputs = {}
        if amendment and (amendment["base_case_id"] != public["case_id"]
                          or type(inject_after) is not int or not 1 <= inject_after < self.step_limit):
            raise ValueError("Amendment must target this base case at a valid tool boundary.")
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
            report_data = old.read_json(input_file(Path(research) / "outcome.json", max_bytes=2_000_000))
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
            if coder_response is not None:
                value = self.copy_supplementary("coder_response", coder_response)
                self.context["messages"].append({"message_id": "actual-coder-response", "scope_id": SCOPE,
                    "sender": "coder", "content": "Actual Coder response to the prior review; this is fallible author context, "
                    "not independent proof or a test result. Verify it against the current code and actual tests.\n" + value.decode("utf-8")})
            if regression_suite is not None:
                raw = self.copy_supplementary("regression_suite", regression_suite)
                self.supplementary_inputs["regression_suite"]["requirements_fingerprint"] = self.fingerprint()
                receipt = old.receipt("supplementary-regression-read", {"tool_name": "files.read",
                    "path": "regression_suite.py", "text": raw.decode("utf-8"), "sha256": old.digest(raw),
                    "controller_authorized_supplement": True,
                    "purpose": "adaptive_public_regression_from_coder_feedback",
                    "requirements_fingerprint": self.fingerprint()})
                self.context["observations"].append(old.observe(receipt, "supplementary-regression-read-event"))
                self.context["messages"].append({"message_id": "supplementary-test-interface", "scope_id": SCOPE,
                    "sender": "coordinator", "content": "The actual supplemental regression_suite.py read above is "
                    "controller-authorized test code derived from public requirements and review feedback. It is fallible "
                    "and not an independent private oracle. It is not another task.inputs implementation. code.test with "
                    "the unchanged suite='public' runs BOTH the original public smoke suite and this fixed regression "
                    "module in isolation, reporting their hashes and the combined real test count. No model-selected "
                    "test commands or paths are accepted. Inspect test coverage as well as the implementation."})

    def copy_supplementary(self, kind, path):
        raw = input_file(path, checkpoint=True).read_bytes()
        raw.decode("utf-8")
        target = self.directory / ("coder-response.md" if kind == "coder_response" else "regression-suite.py")
        with target.open("xb") as handle:
            handle.write(raw)
        target.chmod(0o400)
        self.supplementary_inputs[kind] = {"path": str(target), "sha256": old.digest(raw),
            "origin": "coder_public_spec_and_actual_review_feedback", "private_oracle": False}
        return raw

    def active_regression(self):
        item = self.supplementary_inputs.get("regression_suite")
        if item is None or item.get("requirements_fingerprint") != self.fingerprint():
            return None
        path = input_file(item["path"], checkpoint=True)
        if old.digest(path.read_bytes()) != item["sha256"]:
            raise ValueError("Supplemental regression bytes no longer match the supplied read/hash.")
        return path

    @staticmethod
    def research_sources(directory):
        result = []
        outcome = old.read_json(input_file(directory / "outcome.json", max_bytes=2_000_000))
        if "audit_observations" in outcome:
            # A resumed research run carries source receipts from its prior checkpoint.
            return [deepcopy(obs) for obs in outcome["audit_observations"]
                    if obs.get("type") == "tool" and obs.get("status") in {"ok", "success"}
                    and obs.get("payload", {}).get("ok")
                    and obs["payload"].get("data", {}).get("tool_name") == "search.fetch"]
        for path in sorted(directory.glob("step-*-tool.json")):
            receipt = old.read_json(input_file(path, max_bytes=2_000_000))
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
        from evo_ma.agents.requirements import requirement_fingerprint
        from evo_ma.agents.researcher.handoff import validate_handoff
        from evo_ma.contracts import TaskInput, AgentContext
        request_task, request_context = TaskInput.model_validate(self.task), AgentContext.model_validate(self.context)
        fingerprint = requirement_fingerprint(request_task, request_context)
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
            regression = self.active_regression()
            extra = {"regression_suite": regression} if regression is not None else {}
            data = run_tests(self.snapshot, suite, self.directory / f"public-test-{self.steps}", **extra)
            self.read_artifact("post-test-hash-check")
            if data["source_sha256"] != self.ref["sha256"]:
                raise ValueError("Tested bytes differ from the current artifact.")
            if regression is not None:
                if data.get("regression_suite_sha256") != self.supplementary_inputs["regression_suite"]["sha256"]:
                    raise ValueError("Tested regression bytes differ from the actual supplied read.")
            elif "regression_suite" in self.supplementary_inputs:
                data["supplementary_regression_omitted"] = "requirements_changed_since_regression_was_supplied"
            data["checked_artifacts"] = [deepcopy(self.ref)]
            result, event = old.receipt(request, data), f"public-test-{self.steps}"
        elif self.public["role"] == "researcher":
            handoff = validate_handoff(reply.get("resume_state", {}).get("handoff"), request_task) if name == "files.write" else None
            super().tools(reply)
            result = self.context["observations"][-1]["payload"]
            if name in {"files.write", "artifacts.export"}:
                result["data"]["requirements_fingerprint"] = fingerprint
            if name == "files.write" and result["ok"] and handoff is not None:
                result["data"]["validated_handoff"] = handoff
            old.write_json(self.directory / f"step-{self.steps:02d}-tool.json", result)
            return
        else:
            raise ValueError("Tool not supported by this application gateway.")
        if name == "code.test":
            result["data"]["requirements_fingerprint"] = fingerprint
        self.context["observations"].append(old.observe(result, event))
        old.write_json(self.directory / f"step-{self.steps:02d}-tool.json", result)

    def apply_amendment(self, *, resolve=False):
        from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
        from evo_ma.contracts import TaskInput, AgentContext
        if not self.amendment:
            raise ValueError("No scripted amendment is configured.")
        if resolve:
            if (not self.amendment_applied or not self.last_reply or self.last_reply.get("kind") != "ask_human"
                    or self.last_reply.get("payload", {}).get("question_type") != "clarification"
                    or not self.amendment.get("clarification_reply") or not self.amendment.get("resolved_case")):
                raise ValueError("Resolution requires an actual clarification request and its scripted reply.")
            selected, content = self.amendment["resolved_case"], self.amendment["clarification_reply"]
        else:
            if self.amendment_applied:
                raise ValueError("Amendment has already been delivered.")
            selected, content = self.amendment.get("updated_case"), self.amendment["message"]
        task, context = TaskInput.model_validate(self.task), AgentContext.model_validate(self.context)
        before = requirement_fingerprint(task, context)
        goal, acceptance = role_requirements(selected, self.public["role"]) if selected else (None, None)
        message_id = "simulated-" + self.amendment["amendment_id"] + ("-clarification" if resolve else "-update")
        task, context = apply_human_update(task, context, message_id=message_id, content=content,
            expected_fingerprint=before, goal=goal, acceptance=acceptance,
            resolved_message_ids=["simulated-" + self.amendment["amendment_id"] + "-update"] if resolve else None)
        self.task, self.context = task.model_dump(mode="json"), context.model_dump(mode="json")
        if "regression_suite" in self.supplementary_inputs:
            self.context["messages"].append({"message_id": message_id + "-regression-scope", "scope_id": task.scope_id,
                "sender": "coordinator", "content": "Requirements changed after the supplemental regression was supplied. "
                "That old regression source remains historical context but will not run or establish coverage for the "
                "new requirements. code.test now uses only the current fixed public suite; fresh supplemental tests "
                "require a separate controller-authorized review input."})
        if selected:
            self.spec = deepcopy(selected)
        self.amendment_applied = True
        self.human_updates.append({"message_id": message_id, "message_origin": "simulated_user_update_for_development_test",
            "real_user_message": False, "content": content, "after_step": self.steps, "resolution": resolve,
            "previous_fingerprint": before, "requirements_fingerprint": requirement_fingerprint(task, context),
            "effective_case_id": self.spec["case_id"]})
        old.write_json(self.directory / "human-updates.json", self.human_updates)

    def recover_action_failure(self, *, historical_migration=False):
        """Continue a rejected role action, never a failed provider/transport call."""
        reply = self.last_reply or {}
        payload = reply.get("payload", {})
        if reply.get("kind") != "fail" or payload.get("error_code") != "INVALID_REPLY":
            return False
        permitted = payload.get("recoverable") is True or historical_migration
        available = (self.action_recovery_count < MAX_ACTION_RECOVERIES and self.steps < self.step_limit
                     and time.monotonic() - self.started < self.time_limit)
        continued = bool(permitted and available)
        record = {"step": self.steps, "error_code": "INVALID_REPLY",
            "original_recoverable": payload.get("recoverable") is True, "continued": continued,
            "historical_recoverability_override": bool(historical_migration and not payload.get("recoverable")),
            "message_origin": "controller_recovery", "real_user_message": False,
            "prior_checkpoint": self.resume_from,
            "cumulative_usage": deepcopy(self.usage)}
        if continued:
            self.action_recovery_count += 1
            message_id = f"controller-action-recovery-{self.steps}-{self.action_recovery_count}"
            record["controller_message_id"] = message_id
            self.context["messages"].append({"message_id": message_id, "scope_id": self.task["scope_id"],
                "sender": "coordinator", "content":
                f"Controller recovery: the actual role action at step {self.steps} failed validation with INVALID_REPLY. "
                "No action from that failed reply was executed or accepted. This is controller feedback, not human input "
                "and not new source evidence. Reassess the current task and actual observations, then choose a valid next "
                "action; do not repeat an unchanged invalid action. Preserve useful supported findings, report unresolved "
                "gaps honestly, and ask_human only for material ambiguity. Prior elapsed time, steps, calls and tool "
                f"results remain charged and retained. Action-failure continuation {self.action_recovery_count} of at most {MAX_ACTION_RECOVERIES}."})
        else:
            record["stop_reason"] = "not_recoverable" if not permitted else "cumulative_recovery_or_role_budget_exhausted"
        self.action_failure_history.append(record)
        old.write_json(self.directory / "action-failure-history.json", self.action_failure_history)
        return continued

    def checkpoint(self, status):
        attrs = ("public", "spec", "task", "context", "identity", "condition", "provider", "budget_profile",
            "step_limit", "time_limit", "steps", "usage", "version", "ref", "worker_cases", "last_reply",
            "search_events", "stable_artifact_id", "cache_layout", "cache_records", "amendment", "inject_after",
            "amendment_applied", "human_updates", "action_recovery_count", "action_failure_history", "checkpoint_history", "supplementary_inputs")
        result = {"schema_version": 1, "terminal_status": status,
            "elapsed_seconds": time.monotonic() - self.started,
            "state": {key: deepcopy(getattr(self, key)) for key in attrs},
            "report_path": str(self.report_path) if self.report_path.is_file() else None,
            "report_sha256": old.digest(self.report_bytes()) if self.report_path.is_file() else None,
            "snapshot_path": str(self.snapshot) if self.snapshot else None,
            "resume_from": self.resume_from,
            "human_input_origin": "scripted_development_test" if self.human_updates else None}
        old.write_json(self.directory / "checkpoint.json", result)

    @classmethod
    def restore(cls, checkpoint_path, directory, *, resolve=False, continue_failure=False, case_id=None):
        from evo_ma.tools.research_search import ResearchSearchTools
        from evo_ma.contracts import TaskInput, AgentContext, AgentReply
        from evo_ma.agents.requirements import reply_is_current
        checkpoint_path = Path(checkpoint_path)
        if checkpoint_path.is_dir():
            checkpoint_path = checkpoint_path / "checkpoint.json"
        checkpoint_path = input_file(checkpoint_path, checkpoint=True, max_bytes=2_000_000)
        checkpoint = old.read_json(checkpoint_path)
        state = checkpoint.get("state", {})
        if checkpoint.get("schema_version") != 1 or bool(resolve) == bool(continue_failure):
            raise ValueError("Resume requires exactly one explicit clarification or action-failure mode.")
        raw_last = state.get("last_reply") or {}
        if resolve and (checkpoint.get("terminal_status") != "WAITING_HUMAN" or raw_last.get("kind") != "ask_human"):
            raise ValueError("Clarification resume requires a saved actual ask_human.")
        if continue_failure and (checkpoint.get("terminal_status") != "FAILED" or raw_last.get("kind") != "fail"
                or raw_last.get("payload", {}).get("error_code") != "INVALID_REPLY"):
            raise ValueError("Action-failure resume requires a saved FAILED INVALID_REPLY; provider errors are not retried.")
        task, context = TaskInput.model_validate(state["task"]), AgentContext.model_validate(state["context"])
        last = AgentReply.model_validate(state["last_reply"])
        if not reply_is_current(last, task, context):
            raise ValueError("Checkpoint final reply is stale for the preserved requirements.")
        if continue_failure:
            witness = old.read_json(input_file(checkpoint_path.parent / f"step-{state['steps']:02d}-result.json",
                checkpoint=True, max_bytes=2_000_000))
            worker_output = json.loads(witness.get("stdout", "{}"))
            if ((not witness.get("ok") and not completed_action_failure(witness, worker_output))
                    or not worker_output.get("ok") or worker_output.get("reply") != raw_last):
                raise ValueError("Recovery needs the actual successful worker envelope containing this rejected role action.")
        role = state["public"]["role"]
        if (task.task_id != state["identity"] or last.task_id != task.task_id or task.scope_id != SCOPE
                or task.assigned_agent != role or role not in {"researcher", "reviewer"}
                or state["condition"] != "v4" or state["provider"] != "deepseek" or state["budget_profile"] != PROFILE
                or (case_id is not None and state["public"]["case_id"] != case_id)):
            raise ValueError("Checkpoint identity, role, case or trusted profile changed.")
        limit, seconds = (16, 1200.0) if role == "researcher" else (6, 480.0)
        elapsed = checkpoint["elapsed_seconds"]
        if (state["step_limit"] != limit or state["time_limit"] != seconds
                or type(state["steps"]) is not int or not 0 < state["steps"] <= limit
                or not isinstance(elapsed, (float, int)) or not 0 <= elapsed <= seconds):
            raise ValueError("Checkpoint budget is invalid or exhausted.")
        recoveries, history = state.get("action_recovery_count", 0), state.get("action_failure_history", [])
        if (type(recoveries) is not int or not 0 <= recoveries <= MAX_ACTION_RECOVERIES or not isinstance(history, list)
                or any(not isinstance(row, dict) or type(row.get("continued")) is not bool for row in history)
                or sum(row["continued"] for row in history) != recoveries):
            raise ValueError("Checkpoint action-recovery history is inconsistent.")
        if continue_failure and (recoveries >= MAX_ACTION_RECOVERIES or state["steps"] >= limit or elapsed >= seconds):
            raise ValueError("Cumulative action-recovery or role budget is exhausted.")
        directory = _new_output(directory)
        obj = cls.__new__(cls)
        for key, value in state.items():
            if key.startswith("_") or key not in {
                    "public", "spec", "task", "context", "identity", "condition", "provider", "budget_profile",
                    "step_limit", "time_limit", "steps", "usage", "version", "ref", "worker_cases", "last_reply",
                    "search_events", "stable_artifact_id", "cache_layout", "cache_records", "amendment", "inject_after",
                    "amendment_applied", "human_updates", "action_recovery_count", "action_failure_history", "checkpoint_history", "supplementary_inputs"}:
                raise ValueError("Unexpected checkpoint state field.")
            setattr(obj, key, deepcopy(value))
        obj.directory, obj.work = directory, directory / "work"
        obj.work.mkdir(mode=0o700)
        obj.report_path, obj.snapshot = obj.work / "report.md", None
        supplements = deepcopy(state.get("supplementary_inputs", {}))
        obj.supplementary_inputs = {}
        if not isinstance(supplements, dict) or set(supplements) - {"coder_response", "regression_suite"}:
            raise ValueError("Unknown supplemental checkpoint input.")
        for kind, item in supplements.items():
            path = input_file(item["path"], checkpoint=True)
            if old.digest(path.read_bytes()) != item["sha256"]:
                raise ValueError("Checkpoint supplemental input bytes changed.")
            obj.copy_supplementary(kind, path)
            if "requirements_fingerprint" in item:
                obj.supplementary_inputs[kind]["requirements_fingerprint"] = item["requirements_fingerprint"]
        if checkpoint.get("report_path"):
            report = input_file(checkpoint["report_path"], checkpoint=True).read_bytes()
            if old.digest(report) != checkpoint["report_sha256"]:
                raise ValueError("Checkpoint report bytes changed.")
            obj.report_path.write_bytes(report)
        if checkpoint.get("snapshot_path"):
            raw = input_file(checkpoint["snapshot_path"], checkpoint=True).read_bytes()
            if not obj.ref or old.digest(raw) != obj.ref["sha256"]:
                raise ValueError("Checkpoint artifact bytes changed.")
            obj.snapshot = directory / f"artifact-v{obj.version}.md"
            obj.snapshot.write_bytes(raw)
            obj.snapshot.chmod(0o400)
        if role == "reviewer" and (obj.snapshot is None or task.inputs[0].model_dump(mode="json") != obj.ref):
            raise ValueError("Checkpoint does not preserve the reviewed artifact.")
        obj.executor, obj.search = execute, ResearchSearchTools()
        obj.started = time.monotonic() - elapsed
        obj.resume_from = str(checkpoint_path)
        obj.action_recovery_count, obj.action_failure_history = recoveries, deepcopy(history)
        obj.checkpoint_history = [*state.get("checkpoint_history", []), str(checkpoint_path)]
        # Human waiting time is paused, while all previously consumed time/steps/calls remain charged.
        if resolve:
            obj.apply_amendment(resolve=True)
            obj.checkpoint("READY_AFTER_CLARIFICATION")
        else:
            if not obj.recover_action_failure(historical_migration=True):
                raise ValueError("Checkpoint failure is not eligible for bounded controller continuation.")
            obj.checkpoint("READY_AFTER_ACTION_RECOVERY")
        return obj

    def finish(self, status, *, payload=None, reason=""):
        result = super().finish(status, payload=payload, reason=reason)
        result.update(final_reply=old.clean(self.last_reply), search_events=old.clean(self.search_events),
            report_bytes=len(result.get("artifact_text", "").encode()), cache_layout=self.cache_layout,
            cache_usage=self.cache_records, cache_totals=prior.cache_totals(self.cache_records),
            audit_observations=deepcopy(self.context["observations"]), audit_acceptance=deepcopy(self.task["acceptance"]),
            effective_case_id=self.spec["case_id"], human_updates=deepcopy(self.human_updates),
            private_tests_projected=False, resume_from=self.resume_from,
            requirements_fingerprint=self.fingerprint(), action_recovery_count=self.action_recovery_count,
            action_failure_history=deepcopy(self.action_failure_history), checkpoint_history=list(self.checkpoint_history),
            supplementary_inputs=deepcopy(self.supplementary_inputs))
        if getattr(self, "failure_diagnostic", None):
            result["failure_diagnostic"] = deepcopy(self.failure_diagnostic)
        self.checkpoint(status)
        old.write_json(self.directory / "outcome.json", result)
        old.write_json(self.directory / "human-updates.json", self.human_updates)
        old.write_json(self.directory / "action-failure-history.json", self.action_failure_history)
        return result

    def fingerprint(self):
        from evo_ma.agents.requirements import requirement_fingerprint
        from evo_ma.contracts import TaskInput, AgentContext
        return requirement_fingerprint(TaskInput.model_validate(self.task), AgentContext.model_validate(self.context))

    def run(self):
        from evo_ma.agents.requirements import reply_is_current
        from evo_ma.contracts import TaskInput, AgentContext, AgentReply
        while self.steps < self.step_limit:
            if time.monotonic() - self.started >= self.time_limit:
                return self.finish("TIMED_OUT", reason="Cumulative role time budget exhausted.")
            self.steps += 1
            path = self.save_case()
            stage = "worker_execution"
            try:
                envelope = old.clean(self.executor(path, real=True, provider=self.provider,
                    agent_version=self.condition, budget_profile=self.budget_profile, cache_layout=self.cache_layout))
                self.cache_records.extend(deepcopy(envelope.get("cache_usage", [])))
                old.write_json(self.directory / f"step-{self.steps:02d}-result.json", envelope)
                stage = "worker_response_validation"
                output = json.loads(envelope.get("stdout", "{}"))
                for key in self.usage:
                    count = output.get("usage", {}).get(key, 0)
                    if type(count) is not int or count < 0:
                        raise ValueError("Invalid worker usage.")
                    self.usage[key] += count
                reply = output.get("reply")
                self.last_reply = deepcopy(reply)
                code = (reply.get("payload", {}).get("error_code") if isinstance(reply, dict) else None) or (output.get("error") or {}).get("code")
                if code == "BUDGET_EXCEEDED":
                    return self.finish("BUDGET_EXCEEDED", reason="Worker budget rejected this request.")
                if ((not envelope.get("ok") and not completed_action_failure(envelope, output))
                        or not output.get("ok")):
                    return self.finish("TIMED_OUT" if code == "TIMEOUT" or envelope.get("status") == "TIMEOUT" else "FAILED",
                        reason="Worker failed; see sanitized result.")
                bound = AgentReply.model_validate(reply)
                if not reply_is_current(bound, TaskInput.model_validate(self.task), AgentContext.model_validate(self.context)):
                    return self.finish("STALE_REPLY", reason="Worker reply predates current requirements; no action was accepted.")
                self.context["resume_state"] = deepcopy(reply.get("resume_state", {}))
                kind, payload = reply["kind"], reply["payload"]
                if kind == "tool":
                    try:
                        self.tools(reply)
                    except (ValueError, TypeError, KeyError, OSError, UnicodeError) as exc:
                        self.failure_diagnostic = {"stage": "tool_gateway", "exception_type": type(exc).__name__}
                        return self.finish("TOOL_REJECTED", reason="Tool failed path, evidence, size or hash validation.")
                    stage = "human_update_and_checkpoint"
                    if self.amendment and not self.amendment_applied and self.steps == self.inject_after:
                        self.apply_amendment()
                    self.checkpoint("RUNNING")
                elif kind == "submit":
                    if self.public["role"] == "reviewer":
                        valid = payload.get("result_type") == "review" and payload.get("reviewed_artifacts") == [self.ref]
                    else:
                        valid = payload.get("result_type") == "research" and self.ref is not None and payload.get("artifact_refs") == [self.ref]
                    return self.finish("DONE" if valid else "INVALID_REPLY", payload=payload,
                        reason="" if valid else "Submission does not match the exact artifact.")
                elif kind == "ask_human":
                    return self.finish("WAITING_HUMAN", reason="Actual role clarification request; scripted reply requires a separate --resolve resume.")
                elif kind == "fail":
                    if self.recover_action_failure():
                        self.checkpoint("RUNNING_AFTER_ACTION_RECOVERY")
                        continue
                    return self.finish("FAILED", reason="Role returned a structured failure.")
                else:
                    return self.finish("NEEDS_CONTINUATION", reason="Action is outside this bounded development runner.")
            except Exception as exc:
                self.failure_diagnostic = {"stage": stage, "exception_type": type(exc).__name__}
                return self.finish("FAILED", reason="Host/launcher error or invalid response; no automatic retry.")
        return self.finish("STEP_LIMIT", reason="Cumulative role step limit reached.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("research", "review", "audit"), required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--research", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--version", type=int, default=1)
    parser.add_argument("--feedback", type=Path)
    parser.add_argument("--coder-response", type=Path, help="Bounded actual Coder response under the fixed report root.")
    parser.add_argument("--regression-suite", type=Path, help="Bounded supplemental public regression Python module under the fixed report root.")
    parser.add_argument("--amendment", choices=sorted(amendments()))
    parser.add_argument("--inject-after", type=int, help="Inject the scripted update after this completed tool step.")
    parser.add_argument("--resume-from", type=Path, help="Previous role checkpoint.json or role directory.")
    parser.add_argument("--resolve", action="store_true", help="Supply fixture clarification only after actual ask_human.")
    parser.add_argument("--continue-failure", action="store_true",
        help="Continue an actual saved INVALID_REPLY with at most three cumulative controller recoveries and unchanged task budget.")
    args = parser.parse_args(argv)
    if bool(args.amendment) != (args.inject_after is not None):
        parser.error("--amendment and --inject-after are required together.")
    if args.resolve and args.continue_failure:
        parser.error("Choose either --resolve or --continue-failure, not both.")
    if bool(args.resume_from) != bool(args.resolve or args.continue_failure):
        parser.error("--resume-from requires exactly one of --resolve or --continue-failure.")
    if args.resume_from and (args.amendment or args.source or args.feedback or args.research
                            or args.coder_response or args.regression_suite or args.mode == "audit"):
        parser.error("Resume preserves original inputs and amendment; do not supply replacements.")
    if args.mode == "review" and not args.resume_from and (args.source is None or args.research is None):
        parser.error("Initial review requires --source and --research.")
    if args.mode == "audit" and (args.source is None or args.amendment):
        parser.error("Audit requires a source and cannot inject human updates.")
    if args.mode == "research" and args.source:
        parser.error("Research does not take a source implementation.")
    if args.mode != "review" and (args.coder_response or args.regression_suite):
        parser.error("Coder response and supplemental regression are only accepted for review.")
    public = cases()[args.case]
    output = _new_output(args.output)
    freeze = frozen_state()
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "mode": args.mode, "case": args.case,
        "profile": PROFILE, "freeze": freeze, "freeze_status": "pending", "max_action_recoveries": MAX_ACTION_RECOVERIES,
        "roles": {"coordinator": "Codex-assisted", "coder": "Codex-assisted",
                  "researcher": "real-v4-repair", "reviewer": "real-v4-code-review"},
        "private_test_results_projected": False,
        "human_input_origin": "scripted_development_test" if args.amendment or args.resolve else None,
        "controller_recovery_origin": "explicit_saved_action_failure" if args.continue_failure else None,
        "amendment": args.amendment, "inject_after": args.inject_after,
        "resume_from": str(args.resume_from) if args.resume_from else None, "resolve": args.resolve,
        "continue_failure": args.continue_failure}
    if args.coder_response or args.regression_suite:
        manifest["adaptive_public_regression"] = {"origin": "coder_public_spec_and_actual_review_feedback",
            "private_oracle": False, "original_public_suite_retained": True,
            "inputs": {key: {"path": str(input_file(value, checkpoint=True)),
                             "sha256": old.digest(input_file(value, checkpoint=True).read_bytes())}
                       for key, value in (("coder_response", args.coder_response), ("regression_suite", args.regression_suite)) if value}}
    if args.source:
        args.source = input_file(args.source)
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
            feedback = old.read_json(input_file(args.feedback, max_bytes=2_000_000))["final_reply"]["payload"] if args.feedback else None
            if args.resume_from:
                run = ApplicationRun.restore(args.resume_from, output / "role", resolve=args.resolve,
                    continue_failure=args.continue_failure, case_id=args.case)
                expected_role = "researcher" if args.mode == "research" else "reviewer"
                if run.public["role"] != expected_role:
                    raise ValueError("Resume mode must preserve the assigned role.")
            else:
                run = ApplicationRun(public, output / "role", research=args.research, source=args.source,
                    version=args.version, feedback=feedback,
                    amendment=amendments()[args.amendment] if args.amendment else None, inject_after=args.inject_after,
                    coder_response=args.coder_response, regression_suite=args.regression_suite)
            if run.supplementary_inputs:
                manifest["supplementary_inputs"] = deepcopy(run.supplementary_inputs)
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
