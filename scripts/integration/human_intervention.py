"""Exercise the public group, clarification, and private CLIs from separate OS processes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import errno
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid

from evo_ma.runtime.store import StateStore, atomic_json


def check(condition, message):
    if not condition:
        raise ValueError(message)


def now():
    return time.monotonic()


def submit():
    return {"kind": "submit", "payload": {"result_type": "answer", "summary": "$CURRENT_ACCEPTANCE_TEXT",
            "artifact_refs": [], "evidence_event_ids": []}}


def group_script():
    write = {"kind": "tool", "payload": {"tool_name": "files.write", "arguments": {
        "path": "scratch.txt", "mode": "create", "content": "Preparing a counter notice."}}}
    ask = {"kind": "ask_human", "payload": {"question_type": "clarification",
           "question": "Which dispatch label should appear in the counter notice?", "options": []}}
    return {"scripts": {"coordinator": [write, ask, submit()]}}


def stall_script():
    def assignment(key):
        return {"kind": "plan", "payload": {"items": [{"local_key": key, "proposed_agent": "coder",
                "goal": "Read the missing manifest to identify its dispatch bay.", "acceptance": ["Name its dispatch bay."]}],
                "updates": [], "wait_for": [{"local_key": key}]}}
    failed = {"kind": "fail", "payload": {"error_code": "TOOL_ERROR", "message": "Required manifest unavailable.",
                                          "recoverable": False}}
    return {"scripts": {"coordinator": [assignment("one"), assignment("two"), assignment("three"), submit()],
                        "coder": [failed]}}


class Exercise:
    def __init__(self, args):
        self.args = args
        self.session = args.session
        self.store = StateStore(args.data_dir)
        self.start = now()
        self.report = {"mode": args.mode, "session": self.session, "checks": {}, "processes": []}
        suffix = uuid.uuid4().hex[:8]
        self.label, self.footer, self.private_marker = ("LABEL-"+suffix, "FOOT-"+suffix, "PRIV-"+suffix)
        self.coder_marker = "DEV-"+uuid.uuid4().hex[:8]

    def launch(self, command, *params, session=None, input_pending=False):
        argv = [sys.executable, "-m", "evo_ma", "--data-dir", str(self.args.data_dir)]
        if self.args.env_file:
            argv.extend(["--env-file", str(self.args.env_file)])
        argv.extend(["team", command, "--session", session or self.session, *map(str, params)])
        if input_pending:
            argv.extend(["--message-file", "/dev/stdin"])
        process = subprocess.Popen(argv, stdin=subprocess.PIPE if input_pending else subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        row = {"command": command, "session": session or self.session, "pid": process.pid,
               "start_s": round(now()-self.start, 3)}
        self.report["processes"].append(row)
        return process, row

    def send(self, job, text):
        process, row = job
        row["message_sent_s"] = round(now()-self.start, 3)
        process.stdin.write(text)
        process.stdin.close()
        process.stdin = None

    def finish(self, job, *, negative=False, timeout=120):
        process, row = job
        try:
            stdout, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise ValueError(f"Timed out running team {row['command']}.") from None
        row.update(end_s=round(now()-self.start, 3), exit_code=process.returncode)
        response = json.loads(stdout)
        if negative:
            check(process.returncode != 0 and "error" in response, "Invalid outside-group request was accepted.")
        else:
            check(process.returncode == 0 or "run_id" in response,
                  f"team {row['command']} failed: {response.get('error', 'invalid response')}")
        return response

    def command(self, name, *args, **opts):
        negative = opts.pop("negative", False)
        return self.finish(self.launch(name, *args, **opts), negative=negative)

    def passed(self, label, condition):
        self.report["checks"][label] = bool(condition)
        check(condition, label)

    def fixture(self, name, spec):
        path = self.args.output.parent / f"{self.session}-{name}.offline.json"
        atomic_json(path, spec)
        return path

    def wait_running(self, run_id, job):
        deadline = now()+40
        while now() < deadline and job[0].poll() is None:
            try:
                state = self.store.load(run_id)
            except OSError as error:
                # A WSL-mounted Windows directory can report ENODATA during atomic replacement.
                if error.errno not in {errno.ENOENT, errno.ENODATA, errno.ESTALE}:
                    raise
                time.sleep(.05)
                continue
            if self.args.mode == "offline":
                ready = any(req["type"] == "tool" and req["status"] in {"PENDING", "RUNNING"}
                            for req in state["requests"].values())
            else:
                ready = any(t["status"] == "RUNNING" for t in state["tasks"].values())
            if ready:
                return {"state":state["status"], "task_states":{k:v["status"] for k,v in state["tasks"].items()},
                        "observed_s":round(now()-self.start, 3)}
            time.sleep(.05)
        raise ValueError("No active role step was observed before the group process exited or timed out.")

    def answer(self, pending, run, answer, session, other):
        check(pending["status"] == "WAITING_HUMAN" and len(pending["pending_requests"]) == 1,
              f"Expected one pending clarification, found {pending['status']}.")
        req = pending["pending_requests"][0]
        check(req["payload"]["question_type"] == "clarification", "Unexpected authorization request.")
        request_id = req["request_id"]
        self.command("reply", "--request-id", request_id, "--answer", "OUTSIDE", session=other, negative=True)
        receipt = self.command("reply", "--request-id", request_id, "--answer", answer,
                               "--provenance", "proxy-rehearsal", session=session)
        result = self.command("resume", session=session)
        state = self.store.load(run)
        reply = state["requests"][request_id]["answer"]
        root = state["tasks"][state["root_task_id"]]
        check(result["status"] == "DONE" and reply["reply_id"] == receipt["reply_id"]
              and receipt["reply_id"] in state["consumed_replies"], "Clarification did not resume the same run.")
        return {"run_id":run, "request_id":request_id, "reply_id":receipt["reply_id"],
                "slot":root["input"]["assigned_agent"], "question":req["payload"]["question"],
                "answer":answer, "summary":root["summary"], "status":result["status"]}, state

    def private(self, name, text, *, agent="reviewer"):
        return self.launch("private", "--agent", agent, "--thread", name, "--message", text)

    def group(self):
        group, other = self.session, self.session+"-other"
        for session in (group, other):
            self.command("create", "--mode", self.args.mode, "--source-mode", "local_only", session=session)
        run, update_id = group+"-active", "footer-"+uuid.uuid4().hex[:8]
        goal = ("Prepare a two-line plain-text counter notice for the dispatch desk. The supervisor has not yet "
                "provided the dispatch label. Ask the requester which label to print before issuing the notice. "
                "Once clarified, print the exact label and the latest requested footer. Use only this conversation. "
                "The desk lead can complete this short response directly.")
        options = ["--goal", goal, "--run-id", run, "--timeout-seconds", "420", "--provenance", "proxy-rehearsal"]
        if self.args.mode == "offline":
            options.extend(["--case", self.fixture("active", group_script())])
        with ExitStack() as stack:
            if self.args.mode == "offline":
                path = self.args.data_dir / "integration-tools" / "artifacts.lock"
                path.parent.mkdir(exist_ok=True)
                gate = stack.enter_context(path.open("a+"))
                fcntl.flock(gate, fcntl.LOCK_EX)
            # Start ordinary CLI clients first, as a user could with two open terminals.
            # Their input pipes remain empty until a persisted snapshot shows a running step.
            update_job = self.launch("update", "--run-id", run, "--update-id", update_id,
                                     "--provenance", "proxy-rehearsal", input_pending=True)
            private_jobs = [self.launch("private", "--thread", "margin", "--agent", agent, input_pending=True)
                            for agent in ("reviewer", "coder")]
            post = self.launch("post", *options)
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=2))
            try:
                self.report["in_flight"] = self.wait_running(run, post)
                extra = "Print the exact footer " + self.footer + " on the second line."
                qa_question = ("A page requires a title and a footer but its draft has only a title. "
                               "Which item is missing? Use its English name and include your private marker "+self.private_marker)
                dev_question = ("Compute 7 + 5. Answer with the numeric result and your private marker "+self.coder_marker)
                self.send(update_job, extra)
                for job, question in zip(private_jobs, (qa_question, dev_question)):
                    self.send(job, question)
                private_results = [pool.submit(self.finish, job) for job in private_jobs]
                update = self.finish(update_job)
                self.passed("update_accepted_while_post_process_active", post[0].poll() is None
                            and update["update_id"] == update_id and update["status"] in {"QUEUED", "APPLIED"})
                self.report["update"] = {**update, "text":extra}
                self.command("update", "--run-id", run, "--message", "OUTSIDE", session=other, negative=True)
                private_first, coder_answer = (future.result() for future in private_results)
                self.report["private"] = [{**self.private_metadata(row), "question":q} for row,q in
                                         ((private_first, qa_question), (coder_answer, dev_question))]
                windows = [job[1] for job in private_jobs]
                overlap = min(w["end_s"] for w in windows)-max(w["message_sent_s"] for w in windows)
                self.report["private_cli_overlap_s"] = round(overlap,3)
                self.passed("distinct_actors_private_commands_overlap", overlap > 0 and
                            private_first["slot"] == "reviewer" and coder_answer["slot"] == "coder")
                self.passed("other_actor_starts_separate_private_history", coder_answer["turn"] == 1
                            and private_first["scope_id"] != coder_answer["scope_id"])
                if self.args.mode == "live":
                    provider_overlap = min(row["finished_at_epoch"] for row in (private_first, coder_answer))-max(
                        row["started_at_epoch"] for row in (private_first, coder_answer))
                    self.report["private_provider_overlap_s"] = round(provider_overlap, 3)
                    self.passed("live_private_provider_calls_overlap", provider_overlap > 0)
                    self.passed("distinct_questions_received_correct_private_answers",
                                self.private_marker in private_first["answer"] and "footer" in private_first["answer"].lower()
                                and self.coder_marker in coder_answer["answer"] and "12" in coder_answer["answer"])
                self.report["private_answer_returned_during_post"] = post[0].poll() is None
                if self.args.mode == "offline":
                    self.passed("private_answer_while_group_post_active", post[0].poll() is None)
                    fcntl.flock(gate, fcntl.LOCK_UN)
                waiting = self.finish(post, timeout=120)
            finally:
                for job in [post, update_job, *private_jobs]:
                    if job[0].poll() is None:
                        job[0].kill()
                        job[0].wait(timeout=5)
        before_resume = self.store.load(run)
        applied = [e for e in before_resume["events"] if e["type"] == "human_update_applied"
                   and e["data"].get("update_id") == update_id]
        self.passed("update_applied_by_original_post_before_resume", len(applied) == 1)
        self.report["update"]["applied_event_id"] = applied[0]["event_id"]
        answer = "Use dispatch label " + self.label + "."
        record, state = self.answer(waiting, run, answer, group, other)
        self.report["clarification"] = record
        self.passed("final_response_uses_authenticated_label_and_footer",
                    self.label in record["summary"] and self.footer in record["summary"])
        self.report["update_visibility"] = [{
            "task_id":key, "slot":task["input"]["assigned_agent"],
            "in_acceptance":extra in task["input"]["acceptance"],
            "in_observations":any(extra in json.dumps(obs, ensure_ascii=False) for obs in task["observations"]),
            "later_role_steps":sum(e["type"] == "role_step" and e["task_id"] == key
                                   and e["seq"] > applied[0]["seq"] for e in state["events"]),
        } for key, task in state["tasks"].items()]
        # In live mode the second private request explicitly tests semantic recall.
        query = "What exact private rehearsal marker did I give you in our immediately preceding private turn?"
        recalled = self.finish(self.private("margin", query))
        self.report["private"].append({**self.private_metadata(recalled), "question":query})
        self.passed("private_thread_keeps_its_own_turns", private_first["turn"] == 1 and recalled["turn"] == 2
                    and private_first["scope_id"] == recalled["scope_id"])
        if self.args.mode == "live":
            self.passed("private_actor_recalls_exact_marker", self.private_marker in recalled["answer"])
        histories = {}
        for record in (private_first, coder_answer):
            path = self.args.data_dir / "private-conversations" / record["scope_id"].split(":")[-1] / "conversation.json"
            histories[record["slot"]] = path.read_text(encoding="utf-8")
        self.passed("private_histories_contain_only_their_own_questions",
                    self.private_marker in histories["reviewer"] and self.coder_marker not in histories["reviewer"]
                    and self.coder_marker in histories["coder"] and self.private_marker not in histories["coder"])
        primary = self.command("export")
        outside = self.command("export", session=other)
        self.passed("private_question_and_answers_absent_from_group_history",
                    all(text not in json.dumps(primary) and text not in json.dumps(state)
                        for text in (self.private_marker, self.coder_marker, qa_question, dev_question, query)))
        self.passed("other_group_has_no_run_or_intervention", not outside["runs"]
                    and all(text not in json.dumps(outside) for text in (self.label,self.private_marker,self.coder_marker)))
        usage = [e["data"]["usage"] for e in state["events"] if e["type"] == "role_step"]
        usage.extend(row["usage"] for row in self.report["private"])
        self.report["usage"] = {name:sum(u.get(name,0) for u in usage)
                                for name in ("calls","prompt_tokens","completion_tokens","total_tokens")}

    @staticmethod
    def private_metadata(row):
        return {k:row.get(k) for k in ("scope_id","slot","actor_id","turn","answer","mode","provider","model","usage",
                                       "started_at_epoch","finished_at_epoch")}

    def stall(self):
        if self.args.mode != "offline":
            return
        session = self.session+"-stall"
        run = session+"-run"
        self.command("create", "--mode", "offline", "--source-mode", "local_only", session=session)
        pending = self.command("post", "--goal", "Identify the dispatch bay needed for the manifest.", "--run-id", run,
                               "--on-stall", "ask", "--case", self.fixture("stall", stall_script()), session=session)
        record, state = self.answer(pending, run, "The signed manifest specifies BAY-74.", session, self.session+"-other")
        help_events = [e for e in state["events"] if e["type"] == "human_help_requested"
                       and e["data"]["request_id"] == record["request_id"]]
        self.report["controller_stall"] = record
        self.passed("repeated_failed_dependency_recovered_after_authenticated_answer",
                    len(help_events) == 1 and "BAY-74" in record["summary"] and
                    len([e for e in state["events"] if e["type"] == "repeated_assignment_rejected"]) >= 2)
        record["controller_event_id"] = help_events[0]["event_id"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--session", required=True)
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        parser.error("Use a new output path for each exercise.")
    exercise = Exercise(args)
    try:
        exercise.group()
        exercise.stall()
        exercise.report["passed"] = True
    except (KeyError, ValueError, RuntimeError, OSError) as error:
        exercise.report.update(passed=False, error=str(error))
    exercise.report["wall_seconds"] = round(now()-exercise.start,3)
    atomic_json(args.output, exercise.report)
    print(json.dumps(exercise.report, ensure_ascii=False))
    sys.exit(0 if exercise.report["passed"] else 1)
