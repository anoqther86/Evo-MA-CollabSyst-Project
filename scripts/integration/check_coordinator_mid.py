"""Exercise the real group entry on one instructor scenario. Grade evidence separately."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from zipfile import ZipFile

from evo_ma.config import SETTING_NAMES, load_settings
from evo_ma.contracts import TERMINAL_STATUSES
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import TEACHER, build_archived_scenario
from evo_ma.integration.session import Sessions
from evo_ma.runtime.store import atomic_json, safe_id


def task_prompts(archive_path, profile):
    """Use the exact assignment text inside the teacher's Markdown fence."""
    tasks = []
    with ZipFile(archive_path) as archive:
        folder = re.escape(TEACHER[profile][0]) + r"(?: [0-9]+)?"
        for filename in ("02_task_1.md", "03_task_2.md"):
            entries = [m for m in archive.infolist() if re.fullmatch(folder + "/" + re.escape(filename), m.filename)]
            if len(entries) != 1 or entries[0].file_size > 128 * 1024:
                raise ValueError("Expected one bounded instructor assignment file")
            raw = archive.read(entries[0]).decode("utf-8-sig").replace("\r\n", "\n")
            parts = re.findall(r"^\x60{3}text\n(.+?)\n\x60{3}[ \t]*$", raw, re.M | re.S)
            if len(parts) != 1 or not parts[0].strip():
                raise ValueError("Expected a single nonempty instructor assignment")
            tasks.append(parts[0].strip())
    return tasks


def awaiting_reply(sessions, session_id, current, directory, wait_seconds):
    """Only queue an actual, request-bound answer from the observing proxy."""
    run_id = safe_id(current["run_id"])
    pending = current["pending_requests"]
    if not pending:
        raise RuntimeError("Paused team has no visible requester question")
    for request in pending:
        rid = safe_id(request["request_id"])
        record = {"session_id": session_id, "run_id": run_id, "request_id": rid,
                  "actor_id": request["actor_id"], "task_id": request["task_id"],
                  "payload": request["payload"], "deadline_epoch": request["deadline_epoch"]}
        atomic_json(directory / "requests" / run_id / (rid + ".json"), record)
        (directory / "answers" / run_id).mkdir(parents=True, exist_ok=True)
    stop = time.monotonic() + wait_seconds
    deadline = min(request["deadline_epoch"] for request in pending)
    while time.time() < deadline:
        for request in pending:
            rid = safe_id(request["request_id"])
            answer_path = directory / "answers" / run_id / (rid + ".json")
            if request["payload"]["question_type"] != "clarification" or not answer_path.is_file():
                continue
            if answer_path.is_symlink() or answer_path.stat().st_size > 65536:
                raise ValueError("Invalid requester answer file")
            answer = json.loads(answer_path.read_text(encoding="utf-8"))
            if (not isinstance(answer, dict) or set(answer) != {"session_id", "run_id", "request_id", "answer"}
                    or (answer["session_id"], answer["run_id"], answer["request_id"]) != (session_id, run_id, rid)
                    or not isinstance(answer["answer"], str) or not answer["answer"].strip()):
                raise ValueError("Answer must match this request and contain nonempty text")
            sessions.reply(session_id, rid, answer=answer["answer"], provenance="proxy-rehearsal")
            return True
        remaining = min(stop - time.monotonic(), deadline - time.time())
        if remaining <= 0:
            break
        time.sleep(min(2.0, remaining))
    # Let the framework record a real timeout; an earlier external cutoff leaves a resumable run.
    return time.time() >= deadline


def run(args, directory):
    profile = build_archived_scenario(args.session, args.profile, roster=args.archive)
    goals = task_prompts(args.archive, args.profile)
    manifest = {"session_id": args.session, "profile": args.profile, "mode": "live",
                "entry": "Sessions/TeamEngine", "requester": "proxy-rehearsal",
                "role_source_sha256": profile["source_sha256"], "round_seconds": args.round_seconds,
                "goals_sha256": [hashlib.sha256(goal.encode()).hexdigest() for goal in goals]}
    manifest_path = directory / "manifest.json"
    if manifest_path.exists() and json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
        raise ValueError("Resume parameters or teacher source differ from the original run")
    if not manifest_path.exists():
        atomic_json(manifest_path, manifest)

    # Only the explicitly selected project configuration may supply model credentials.
    for name in SETTING_NAMES:
        os.environ.pop(name, None)
    settings = load_settings(data_dir=args.data_dir, env_file=args.env_file)
    engine = TeamEngine(settings)
    sessions = Sessions(settings.data_dir, engine)
    # Validate the selected provider before a fresh assignment can become registered.
    if not settings.api_key.strip() or not settings.model.strip():
        raise ValueError("Project model configuration is incomplete")

    try:
        transcript = sessions.export(args.session)
    except FileNotFoundError:
        raise ValueError("This diagnostic reads archived fixed-worker sessions. For a new instructor run use "
                         "team create --session ID --mode live --roster SCENARIO --task-pack SCENARIO, then team start.") from None
    if transcript.get("runtime") == "prompt-native":
        raise ValueError("Use team status or team export for this instructor-defined group")
    previous = transcript["runs"]
    if (transcript["mode"] != "live" or transcript["scenario"] != profile or len(previous) > 2 or
            any(run["run_id"] != f"{args.session}-r{i}" or run["goal"] != goals[i-1]
                or run["provenance"] != "proxy-rehearsal" for i, run in enumerate(previous, 1))):
        raise ValueError("Existing team or assignments do not match the fixed scenario")

    def progress(run_id, state, **fields):
        atomic_json(directory / "progress.json", {"session_id": args.session, "run_id": run_id,
                    "state": state, "observed_epoch": time.time(), **fields})
        print(json.dumps({"session": args.session, "run": run_id, "state": state}), flush=True)

    for i, goal in enumerate(goals, 1):
        run_id = f"{args.session}-r{i}"
        if i > len(previous):
            progress(run_id, "POSTING")
            current = sessions.post(args.session, goal, run_id=run_id, provenance="proxy-rehearsal",
                                    options={"budget": {"timeout_s": args.round_seconds}})
        elif previous[i-1]["status"] in TERMINAL_STATUSES:
            current = previous[i-1]
        else:
            if i != len(previous):
                raise ValueError("Only the most recent assignment can resume")
            progress(run_id, "RESUMING")
            # Consume any previously queued answer before examining pending request IDs.
            current = sessions.resume(args.session)
        while current["status"] not in TERMINAL_STATUSES:
            if current["status"] != "WAITING_HUMAN":
                raise RuntimeError("Unexpected nonterminal team state")
            progress(run_id, "WAITING_HUMAN", pending_request_ids=[r["request_id"] for r in current["pending_requests"]])
            if not awaiting_reply(sessions, args.session, current, directory, args.reply_wait_seconds):
                return 3
            progress(run_id, "RESUMING")
            current = sessions.resume(args.session)
        progress(run_id, current["status"])
        atomic_json(directory / "transcript.json", sessions.export(args.session))
        if i < len(goals) and i >= len(previous):
            review = current.get("delivery_review")
            if current["status"] != "DONE" or (review and review["status"] != "APPROVED"):
                progress(run_id, review["status"] if review else current["status"],
                         delivery_id=review.get("delivery_id") if review else None)
                return 3
    progress(run_id, "BOTH_ROUNDS_RECORDED")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--profile", required=True, choices=list(TEACHER))
    parser.add_argument("--session", required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--round-seconds", type=int, default=390)
    parser.add_argument("--reply-wait-seconds", type=int, default=390)
    args = parser.parse_args()
    if args.round_seconds <= 0 or args.reply_wait_seconds < 0:
        parser.error("Round duration must be positive and reply waiting time nonnegative")
    os.umask(0o077)
    args.data_dir = args.data_dir.resolve()
    if args.data_dir.is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error("Choose an external evidence directory")
    directory = args.data_dir / "mid-checks" / safe_id(args.session)
    directory.mkdir(parents=True, exist_ok=True)
    # One operator process owns posting and consumption across both rounds.
    with (directory / "driver.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return run(args, directory)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        # A provider/validation exception can include model or task input. Keep it off batch logs.
        print("Coordinator scenario driver stopped: " + type(exc).__name__, file=sys.stderr)
        sys.exit(2)
