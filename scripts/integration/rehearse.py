"""Run two original equipment-desk assignments through new CLI processes.

The requester is a labeled rehearsal proxy. Fixed actor responses are passed
only in offline mode. The evaluator below sees exported bytes and receipts,
never supplies expected outputs to live agents, and retains failed attempts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import sys
import time

from evo_ma.runtime.store import atomic_json

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures/dev/team_equipment"
TICKETS = {"T1": ("lamp", "issued"), "T2": ("lamp", "cancelled"),
           "T3": ("meter", "issued"), "T4": ("meter", "issued")}
BATCH = "workshop-17"
TERMINAL = {"DONE", "FAILED", "BLOCKED", "TIMED_OUT", "CANCELLED"}


def requester(question):
    """Answer actual clarification requests from a bounded, synthetic user brief."""
    text = question.casefold()
    if any(w in text for w in ("batch", "label", "identifier", "name", "tag", "批次", "标签")):
        return "Use workshop-17 for the batch label. Keep the cancelled ticket in the ledger."
    if any(w in text for w in ("cancel", "count", "policy", "取消", "计数")):
        return "Keep every ticket. Only issued tickets count towards each item's issued total."
    if any(w in text for w in ("format", "deliver", "file", "schema", "格式")):
        return "Please deliver the requested static UTF-8 JSON file using the field names in my assignment."
    return "I have no further preference. Use the stated ticket inputs and acceptance criteria."


def valid_ledger(value):
    if not isinstance(value, dict) or value.get("batch") != BATCH:
        return False
    rows = value.get("records")
    if not isinstance(rows, list) or len(rows) != len(TICKETS) or not all(isinstance(r, dict) for r in rows):
        return False
    return all(any(r.get("ticket") == t and r.get("item") == item and r.get("state") == state
                   for r in rows) for t, (item, state) in TICKETS.items())


def valid_counts(value):
    if not isinstance(value, dict) or value.get("batch") != BATCH:
        return False
    issued = value.get("issued")
    return (type(value.get("cancelled")) is int and value["cancelled"] == 1
            and isinstance(issued, dict) and all(type(n) is int for n in issued.values())
            and issued == {"lamp": 1, "meter": 2})


def read_exact_ref(ref, receipts):
    """Prove a full read of the assigned ref, directly or after importing it."""
    if not ref:
        return False
    imports = set()
    for event in sorted(receipts, key=lambda r: r["request_id"]):
        if event["tool"] == "artifacts.import" and event["ref"] == ref:
            imports.update((event["task_id"], path) for path in event["paths"])
        if event["tool"] == "files.read" and event["sha256"] == ref["sha256"] and not event["truncated"]:
            if event["ref"] == ref or (event["task_id"], event["path"]) in imports:
                return True
    return False


class Rehearsal:
    def __init__(self, args):
        self.args = args
        self.assignments = json.loads((FIXTURES / "assignments.json").read_text())["rounds"]
        self.output = Path(args.output)
        self.report = {"schema_version": 1, "session_id": args.session, "mode": args.mode,
                       "requester": "proxy-rehearsal", "official_course_test": False,
                       "assignments": self.assignments, "commands": [], "rounds": [], "artifacts": {}}
        self.first_ref = None
        self.failed_round_two = None

    def command(self, name, *arguments):
        cmd = [sys.executable, "-m", "evo_ma", "--data-dir", str(self.args.data_dir)]
        if self.args.env_file:
            cmd.extend(["--env-file", str(self.args.env_file)])
        cmd.extend(["team", name, "--session", self.args.session, *arguments])
        log = {"operation": name, "started_epoch": time.time()}
        self.report["commands"].append(log)
        atomic_json(self.output, self.report)
        proc = subprocess.run(cmd, capture_output=True, text=True)
        log.update(exit_code=proc.returncode, elapsed_s=time.time() - log["started_epoch"])
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            # Avoid echoing raw process or provider output. CLI errors normally use JSON.
            log["error"] = "CLI did not return JSON"
            atomic_json(self.output, self.report)
            raise RuntimeError(f"team {name}: exit {proc.returncode}, expected JSON") from None
        log["status"] = result.get("status")
        if proc.returncode and not result.get("run_id"):
            log["error"] = result.get("error", {"code": "CLI_FAILURE"})
            atomic_json(self.output, self.report)
            raise RuntimeError(f"team {name}: {log['error']}") from None
        atomic_json(self.output, self.report)
        return result

    def snapshot(self, run_id):
        return json.loads((self.args.data_dir / "runs" / run_id / "state.json").read_text(encoding="utf-8"))

    def recover_interactions(self, status, snapshot, row):
        scope = snapshot["scenario"]["scope_id"]
        actors = {t["task_id"]: t["actor_id"] for t in status["tasks"]}
        known = {r["reply_id"] for r in row["interactions"]}
        for request in snapshot["requests"].values():
            answer = request.get("answer") or {}
            if (request["type"] != "human" or request["status"] != "ANSWERED"
                    or request["scope_id"] != scope or request["payload"].get("question_type") != "clarification"
                    or answer.get("reply_id") not in snapshot["consumed_replies"] or answer["reply_id"] in known
                    or answer.get("request_id") != request["request_id"] or answer.get("scope_id") != scope
                    or answer.get("run_id") != snapshot["run_id"] or not isinstance(answer.get("answer"), str)):
                continue
            row["interactions"].append({"origin": "recovered_from_snapshot", "actor_id": actors[request["task_id"]],
                "task_id": request["task_id"], "request_id": request["request_id"], "reply_id": answer["reply_id"],
                "question": request["payload"]["question"], "answer": answer["answer"],
                "provenance": answer["provenance"]})

    def checked_original_round(self, index, current, scenario):
        run_id = f"{self.args.session}-r{index}"
        spec = self.assignments[index - 1]
        if (current["run_id"] != run_id or current["goal"] != spec["goal"]
                or current["provenance"] != "proxy-rehearsal"):
            raise ValueError("Stored assignment does not match the original rehearsal")
        snapshot = self.snapshot(run_id)
        if (snapshot["mode"] != "real" or snapshot["run_id"] != run_id or snapshot["scenario"] != scenario
                or snapshot["team_options"].get("acceptance") != spec["acceptance"]):
            raise ValueError("Stored run configuration does not match the original rehearsal")
        return snapshot

    def recover_round_one(self, *, retry_round_two=False):
        history = self.command("export")
        runs = history.get("runs", [])
        if (self.args.mode != "live" or history["mode"] != "live" or history["session_id"] != self.args.session
                or history["scenario"]["profile"] != "equipment" or len(runs) != (2 if retry_round_two else 1)):
            raise ValueError("Expected the original live equipment session with exactly the required assignments")
        current = runs[0]
        snapshot = self.checked_original_round(1, current, history["scenario"])
        if retry_round_two:
            failed = runs[1]
            if current["status"] != "DONE" or failed["status"] != "FAILED":
                raise ValueError("A round-two retry requires the completed original round one and failed original round two")
            prior_state = self.checked_original_round(2, failed, history["scenario"])
            self.failed_round_two = failed
            self.report["round_two_retry"] = {"prior_run_id": failed["run_id"], "prior_status": failed["status"],
                "prior_root_error": prior_state["tasks"][prior_state["root_task_id"]]["error"],
                "retry_run_id": f"{self.args.session}-r2-retry1", "retains_prior_session_history": True}
        elif current["status"] in TERMINAL:
            raise ValueError("Round-one continuation requires an interrupted nonterminal run")
        self.report["continuation"] = {"source_run_id": current["run_id"], "source_revision": snapshot["revision"],
                                       "initial_status": current["status"]}
        return current

    def run_round(self, index, existing=None, *, retry=False):
        spec = self.assignments[index - 1]
        run_id = f"{self.args.session}-r{index}" + ("-retry1" if retry else "")
        argv = ["--run-id", run_id, "--goal", spec["goal"], "--provenance", "proxy-rehearsal"]
        for criterion in spec["acceptance"]:
            argv.extend(["--accept", criterion])
        if self.args.mode == "offline":
            argv.extend(["--case", str(FIXTURES / f"round{index}.offline.json")])
        status = existing if existing is not None else self.command("post", *argv)
        round_record = {"run_id": run_id, "status": status.get("status"), "interactions": []}
        self.report["rounds"].append(round_record)
        if existing is not None:
            self.recover_interactions(status, self.snapshot(run_id), round_record)
        if existing is not None and existing["status"] not in TERMINAL:
            # Resume consumes any queued reply first. Only answer a request if the
            # controller still exposes it as pending after that process returns.
            status = self.command("resume")
            if status["run_id"] != run_id:
                raise ValueError("The active assignment changed during continuation")
            self.recover_interactions(status, self.snapshot(run_id), round_record)
        for _ in range(4):
            if status.get("status") in TERMINAL:
                break
            status = self.command("status")
            pending = status.get("pending_requests", [])
            if not pending:
                break
            for req in pending:
                detail = req["payload"]
                if detail.get("question_type") != "clarification":
                    # This data-only assignment requires no sharing or external publication.
                    raise ValueError("Unexpected authorization request during data-only rehearsal")
                answer = requester(detail["question"])
                confirmation = self.command("reply", "--request-id", req["request_id"], "--answer", answer,
                                            "--provenance", "proxy-rehearsal")
                round_record["interactions"].append({"actor_id": req["actor_id"], "task_id": req["task_id"],
                    "request_id": req["request_id"], "reply_id": confirmation["reply_id"],
                    "question": detail["question"], "answer": answer, "provenance": "proxy-rehearsal",
                    "origin": "sent_this_invocation"})
            status = self.command("resume")
        round_record.update(status=status["status"], execution_time_s=status.get("execution_time_s"))
        # These are public evidence and controlled tool receipts for this synthetic group alone.
        snapshot = self.snapshot(run_id)
        self.evaluate(index, status, snapshot, round_record)
        atomic_json(self.output, self.report)
        return round_record["independent_outcome"] == "passed"

    def evaluate(self, index, result, snapshot, row):
        tasks = result["tasks"]
        root = next(t for t in tasks if t["task_id"] == snapshot["root_task_id"])
        scope = snapshot["scenario"]["scope_id"]
        expected_path = "desk-events.json" if index == 1 else "desk-counts.json"
        ref = None
        output_valid = False
        matching = []
        for candidate in root.get("artifact_refs", []):
            if {"source_run_id": result["run_id"], "ref": candidate} not in result["artifacts"]:
                continue
            item = self.command("artifact", "--artifact-id", candidate["artifact_id"], "--version", str(candidate["version"]))
            contents = item["files"]
            self.report["artifacts"][f"{candidate['artifact_id']}:v{candidate['version']}"] = item
            for name in contents:
                path = PurePosixPath(name)
                if path.name == expected_path:
                    matching.append((candidate, item, path))
        row["matching_delivered_paths"] = [str(path) for _, _, path in matching]
        if len(matching) == 1:
            candidate, item, path = matching[0]
            raw = item["files"].get(str(path))
            if (len(item["files"]) == 1 and not path.is_absolute() and ".." not in path.parts
                    and item["ref"] == candidate and isinstance(raw, str)
                    and hashlib.sha256(raw.encode("utf-8")).hexdigest() == candidate["sha256"]):
                try:
                    content = json.loads(raw)
                except ValueError:
                    content = None
                if (valid_ledger if index == 1 else valid_counts)(content):
                    output_valid = True
                    ref = candidate

        receipts = []
        for request in snapshot["requests"].values():
            if request.get("type") != "tool" or request.get("scope_id") != scope:
                continue
            reply = request.get("result") or {}
            if not reply.get("ok"):
                continue
            data = reply["data"]
            receipts.append({"task_id": request["task_id"], "tool":request["payload"]["tool_name"],
                             "path":data.get("path"), "paths":data.get("paths", []), "ref":data.get("artifact_ref"),
                             "sha256":data.get("sha256"), "truncated":bool(reply.get("truncated") or data.get("truncated")),
                             "exported":reply.get("artifact_refs", []), "request_id":request["request_id"]})
        row["tool_receipts"] = receipts
        gates = {"finished": result["status"] == "DONE", "exported_json_bytes": output_valid}
        if index == 1:
            self.first_ref = ref
            gates["clarification_received"] = bool(row["interactions"])
            delivered_messages = []
            for interaction in row["interactions"]:
                request = snapshot["requests"][interaction["request_id"]]
                answer = request.get("answer") or {}
                actual = next((m for m in result["messages"]
                               if m["source_message_id"] == interaction["reply_id"]
                               and m["actor_id"] == "human" and m["provenance"] == "proxy-rehearsal"), None)
                if (request["status"] == "ANSWERED" and request["task_id"] == interaction["task_id"]
                        and request["scope_id"] == scope and request["payload"]["question"] == interaction["question"]
                        and answer.get("reply_id") == interaction["reply_id"] and answer.get("answer") == interaction["answer"]
                        and answer.get("provenance") == "proxy-rehearsal" and BATCH in interaction["answer"]
                        and actual and interaction["answer"] in actual["content"]):
                    delivered_messages.append(actual["message_id"])
            row["verified_reply_history_ids"] = delivered_messages
            gates["requester_reply_recorded"] = bool(delivered_messages)
        else:
            previous = self.report["rounds"][0]
            gates["received_exact_prior_ref"] = bool(self.first_ref and self.first_ref in root["inputs"] and
                {"source_run_id": previous["run_id"], "ref": self.first_ref} in snapshot.get("imported_artifacts", []))
            history_ids = {m["message_id"] for m in snapshot["messages"] if m["scope_id"] == scope and m["sender"]=="human"}
            expected_ids = previous.get("verified_reply_history_ids", [])
            gates["restored_requester_answer"] = bool(expected_ids and set(expected_ids) <= history_ids)
            gates["read_prior_bytes"] = read_exact_ref(self.first_ref, receipts)
        row["task_gates"], row["delivered_ref"] = gates, ref
        row["independent_outcome"] = "passed" if all(gates.values()) else (
            result["status"].lower() if result["status"] in {"TIMED_OUT","FAILED","CANCELLED","BLOCKED"} else "failed")
        row["subtasks"] = []
        for task in tasks:
            if task["task_id"] == root["task_id"]:
                continue
            events = [e for e in receipts if e["task_id"] == task["task_id"]]
            intended = task["goal"].casefold()
            measured = None
            if task["status"] != "DONE":
                outcome = task["status"].lower()
            elif (task["slot"] == "coder" and ref and ref in task["artifact_refs"]
                  and any(ref in e["exported"] for e in events)):
                measured = "Check the delivered JSON against the independent content rubric and this task's export receipt."
                outcome = "passed" if output_valid else "failed"
            elif (index == 1 and intended.startswith("check intake record count")):
                measured = "The analyst's submitted finding states four records and includes cancelled T2."
                summary = (task.get("summary") or "").casefold()
                outcome = "passed" if ("four" in summary or "4" in summary) and "t2" in summary and "cancel" in summary else "failed"
            elif (index == 1 and intended.startswith("independently read the exported ledger")):
                measured = "Check exact read receipt and the auditor's separate count/cancellation finding."
                summary = (task.get("summary") or "").casefold()
                outcome = "passed" if (read_exact_ref(ref, events)
                                       and ("four" in summary or "4" in summary) and "t2" in summary and "cancel" in summary) else "failed"
            else:
                outcome = "undetermined"
            row["subtasks"].append({"task_id": task["task_id"], "actor_id": task["actor_id"],
                                    "goal":task["goal"], "workflow_status":task["status"],
                                    "independent_check":measured, "outcome":outcome})

    def run(self):
        self.output.parent.mkdir(parents=True, exist_ok=True)
        with self.output.open("x", encoding="utf-8") as handle:
            json.dump(self.report, handle)
        try:
            existing = None
            if self.args.continue_session or self.args.retry_round_two:
                existing = self.recover_round_one(retry_round_two=self.args.retry_round_two)
            else:
                self.command("create", "--profile", "equipment", "--mode", self.args.mode)
            first = self.run_round(1, existing)
            if self.failed_round_two is not None:
                prior = self.failed_round_two
                prior_row = {"run_id": prior["run_id"], "status": prior["status"],
                             "execution_time_s": prior["execution_time_s"], "interactions": []}
                prior_state = self.snapshot(prior["run_id"])
                self.recover_interactions(prior, prior_state, prior_row)
                self.evaluate(2, prior, prior_state, prior_row)
                self.report["round_two_retry"]["prior_independent_evaluation"] = prior_row
            if first:
                self.run_round(2, retry=self.args.retry_round_two)
            else:
                self.report["rounds"].append({"status":"NOT_STARTED", "independent_outcome":"undetermined",
                                              "reason":"Round 2 requires a usable delivered ledger."})
            self.report["transcript"] = self.command("export")
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, StopIteration) as exc:
            self.report["error"] = str(exc)
            try:
                self.report["transcript"] = self.command("export")
            except (OSError, ValueError, RuntimeError):
                pass
        passed = sum(r.get("independent_outcome") == "passed" for r in self.report["rounds"])
        subtasks = [t for r in self.report["rounds"] for t in r.get("subtasks", [])]
        self.report["metrics"] = {"assigned_scenario_goals": 2, "goals_passed": passed, "goal_pass_rate": passed / 2,
            "observed_subtasks": len(subtasks), "subtasks_passed": sum(t["outcome"]=="passed" for t in subtasks),
            "subtasks_undetermined":sum(t["outcome"]=="undetermined" for t in subtasks)}
        self.report["metrics"]["subtask_pass_rate"] = (
            self.report["metrics"]["subtasks_passed"]/len(subtasks) if subtasks else None)
        if self.failed_round_two is not None:
            attempts = [r for r in self.report["rounds"] if r.get("run_id")]
            self.report["metrics"]["attempts_including_original_failed_round"] = len(attempts) + 1
            self.report["metrics"]["passing_attempts"] = passed
            self.report["metrics"]["attempt_pass_rate"] = passed / (len(attempts) + 1)
        atomic_json(self.output, self.report)
        print(json.dumps({"evidence":str(self.output), "mode":self.args.mode, **self.report["metrics"]}))
        return 0 if passed == 2 and "error" not in self.report else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("offline","live"), required=True)
    parser.add_argument("--session", required=True)
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument("--continue-session", action="store_true",
                          help="Resume the existing nonterminal live first round and preserve its consumed replies")
    recovery.add_argument("--retry-round-two", action="store_true",
                          help="Regrade completed round one and retry the original failed round two once under a new ID")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    return Rehearsal(parser.parse_args()).run()


if __name__ == "__main__":
    raise SystemExit(main())
