"""CLI commands for trusted scene initialization and sequential group assignments."""
from __future__ import annotations
import argparse
import json
from contextlib import contextmanager
import sys
import threading
import time
from pathlib import Path

from evo_ma.contracts import ROLES, TERMINAL_STATUSES
from .scenarios import TEACHER, build_scenario
from .session import SessionBusyError, Sessions
from evo_ma.runtime.store import RunBusyError
from .role_process import verified_role_launcher


def add_team_commands(subs, common):
    team = subs.add_parser("team", parents=[common], help="Create a scenario team and post sequential assignments")
    commands = team.add_subparsers(dest="team_command", required=True)
    actions = {}
    for command, help_text in {
        "create":"Create the roster members with stable identities",
        "start":"Start the first assignment from the group's task list",
        "post":"Post and execute the next group assignment",
        "status":"Show current group assignment",
        "reply":"Queue a real or proxy-rehearsal human answer",
        "update":"Add a requester instruction to an active group assignment",
        "compose":"Hold team actions while drafting feedback. New instructor group clocks keep running",
        "resume":"Continue the last assignment and consume pending replies",
        "export":"Export the group transcript, deliveries and timings as JSON",
        "artifact":"Read a verified version delivered to this group",
        "review-delivery":"Approve the current delivery or return it for revision before the next assignment",
        "git":"Preview or decide a separately authorized Git operation for a signed delivery",
        "private":"Ask one roster member a private question while the group works",
        "chat":"Ask the leader a public group question while the group works",
    }.items():
        parser = commands.add_parser(command, parents=[common], help=help_text)
        parser.add_argument("--session", required=True)
        actions[command] = parser
    create = actions["create"]
    actions["start"].add_argument("--case",type=Path,help="Offline case for the queued assignment")
    actions["start"].add_argument("--no-web-search", action="store_true",
                                  help="Disable public search and fetching for this assignment")
    actions["start"].add_argument("--delegate-routine", action="store_true", help="Delegate routine choices, retaining final sign-off")
    chat = actions["chat"].add_mutually_exclusive_group(required=True)
    chat.add_argument("--message")
    chat.add_argument("--message-file",type=Path)
    actions["start"].add_argument("--material", type=Path, action="append", default=[],
                                  help="Supply a UTF-8 file to this queued assignment")
    actions["status"].add_argument("--watch", action="store_true",
                                  help="Refresh clocks and responsible actors; close an expired assignment and show its partial result")
    tasks = create.add_mutually_exclusive_group()
    tasks.add_argument("--task-file", action="append", type=Path, help="One ordered task prompt per file; repeat for each task")
    tasks.add_argument("--task-pack", type=Path, help="Ordered tasks from a teacher scenario directory or ZIP")
    create.add_argument("--task-count", type=int, help="Announced number of tasks when prompts arrive later")
    create.add_argument("--session-seconds", type=int, help="New instructor teams have up to 600 seconds from the first task, including waits and retries. Larger values are capped at 600")
    create.add_argument("--max-revisions", type=int, default=2, help="Additional requester revision rounds per assignment")
    create.add_argument("--max-recoveries", type=int, help="Separate limit on retries of incomplete work per assignment (defaults to --max-revisions)")
    create.add_argument("--max-clarifications", type=int, default=2, help="Explanation rounds per assignment")
    private = actions["private"]
    private.add_argument("--agent", required=True, help="Classroom actor ID or protocol slot")
    private.add_argument("--thread", default="main", help="Private conversation name for this actor")
    question = private.add_mutually_exclusive_group(required=True)
    question.add_argument("--message")
    question.add_argument("--message-file", type=Path)
    private.add_argument("--run-id", help="Current assignment for a grounded question or change")
    private.add_argument("--work-order", help="Own order to inspect or amend")
    amendment = private.add_mutually_exclusive_group()
    amendment.add_argument("--work-change", help="Exact amendment authorized for the group; other DM text remains private")
    amendment.add_argument("--work-change-file", type=_text_option, dest="work_change", metavar="FILE",
                           help="Read the authorized amendment from a UTF-8 file")
    private.add_argument("--include-status", action="store_true",
                         help="Include only this actor's public task IDs, kinds and current statuses")
    create.add_argument("--private-agent", choices=ROLES,
                        help="Open a private conversation between the requester and this role")
    profiles = create.add_mutually_exclusive_group()
    profiles.add_argument("--profile", default="equipment", choices=("equipment", *TEACHER))
    profiles.add_argument("--profile-file", type=Path, help="Trusted JSON actor definitions")
    create.add_argument("--roster", type=Path, help="Teacher role initialization Markdown or original ZIP")
    create.add_argument("--leader-id", help="Resolve a genuinely ambiguous teacher prompt by classroom actor ID")
    create.add_argument("--require-delivery-approval", action="store_true", default=None,
                        help="Require human sign-off between assignments (default for new live groups)")
    create.add_argument("--researcher-implementation", choices=("researcher",),
                        help="The research slot uses its fixed Researcher (compatibility option)")
    create.add_argument("--mode", choices=("offline","live"), default="offline",
                        help="live enables the configured provider and counts real requests")
    create.add_argument("--source-mode", choices=("web", "local_only"), default=None,
                        help="local_only allows the model to use only the task and supplied materials")
    post = actions["post"]
    update = actions["update"]
    compose = actions["compose"]
    compose.add_argument("--run-id", required=True)
    compose.add_argument("--action", required=True, choices=["begin","submit","cancel"])
    compose.add_argument("--draft-id")
    compose.add_argument("--base-ref", help="Exact ID@VERSION selected when opening feedback")
    feedback = compose.add_mutually_exclusive_group()
    feedback.add_argument("--message")
    feedback.add_argument("--message-file", type=Path)
    update.add_argument("--run-id", required=True)
    update.add_argument("--base-ref", help="Exact ID@VERSION returned on this task")
    update.add_argument("--update-id", help="Deduplication ID; defaults to a hash of this message and provenance")
    update.add_argument("--provenance", choices=("human", "proxy-rehearsal"), default="human")
    body = update.add_mutually_exclusive_group(required=True)
    body.add_argument("--message")
    body.add_argument("--message-file", type=Path)
    post.add_argument("--run-id", help="Unique assignment ID (generated if omitted)")
    post.add_argument("--revision-of", help="Retry the same failed or returned assignment in this group")
    goal = post.add_mutually_exclusive_group(required=True)
    goal.add_argument("--goal")
    goal.add_argument("--goal-file", type=Path)
    post.add_argument("--accept", action="append", help="Public acceptance criterion (repeatable)")
    post.add_argument("--review", action="store_true", help="Require the framework's artifact review workflow")
    post.add_argument("--require-reviewed-code", action="store_true",
                      help="Require a delivered executable version with independent tests and formal approval")
    post.add_argument("--code-accept", action="append",
                      help="Public requirement for every reviewed code version in this release (repeatable)")
    post.add_argument("--run-entry", help="Run this Python entry point on each code release candidate")
    post.add_argument("--timeout-seconds", type=int, help="Further limit this assignment's budget in seconds")
    post.add_argument("--on-stall", choices=("ask", "stop"), default=None,
                      help="Ask for a human hint at a recoverable coordinator stall (default), or stop unattended")
    post.add_argument("--material", type=Path, action="append", default=[],
                      help="Supply a UTF-8 assignment file in a local_only team (repeatable)")
    target = post.add_mutually_exclusive_group()
    target.add_argument("--author", choices=("researcher",), help="Assign the report directly to the Researcher")
    target.add_argument("--report", type=Path, help="Send these exact report bytes to the formal Reviewer")
    post.add_argument("--source-run", help="Reuse the source evidence from a completed report in this team")
    post.add_argument("--no-web-search", action="store_true", help="Disable both web search and page fetching for this run")
    memory = post.add_mutually_exclusive_group()
    memory.add_argument("--learn-memory", dest="learn_memory", action="store_true", help="Keep each member's evidence-backed experience")
    memory.add_argument("--frozen-memory", dest="learn_memory", action="store_false", help="Retrieve existing experience without writing new entries")
    post.set_defaults(learn_memory=None)
    post.add_argument("--case", type=Path, help="Required offline: JSON with scripts keyed by internal role; optional acceptance, review, budget")
    reply = actions["reply"]
    reply.add_argument("--run-id", help="Require the question to belong to this current assignment")
    reply.add_argument("--request-id", required=True)
    response = reply.add_mutually_exclusive_group(required=True)
    response.add_argument("--answer")
    response.add_argument("--answer-file", type=Path)
    response.add_argument("--explain", metavar="TEXT", help="Ask the author to explain the pending question")
    response.add_argument("--explain-file", type=_text_option, dest="explain", metavar="FILE",
                          help="Read the question about the pending choice from a UTF-8 file")
    response.add_argument("--confirm-answer", metavar="CONFIRMATION_ID", help="Confirm the displayed interpretation of your answer")
    response.add_argument("--decision", choices=("approve","deny"))
    reply.add_argument("--action-hash")
    git = actions["git"]
    git.allow_abbrev = False
    git.add_argument("--run-id", required=True)
    git.add_argument("--decision", required=True, choices=("prepare", "approve", "deny"))
    git.add_argument("--action-hash", help="Full action hash from prepare, required for approve and deny")
    git.add_argument("--provenance", choices=("human", "proxy-rehearsal"), default="human",
                     help="Only human decisions are accepted for Git operations")
    review = actions["review-delivery"]
    review.add_argument("--run-id", required=True)
    review.add_argument("--delivery-id", required=True)
    review.add_argument("--decision", choices=("approve", "revise", "reject", "accept-current", "acknowledge",
                                               "continue-unsigned"), required=True,
                        help="Use continue-unsigned to advance the task sequence while withholding signoff")
    feedback = review.add_mutually_exclusive_group()
    feedback.add_argument("--feedback", help="Changes requested from the same team")
    feedback.add_argument("--feedback-file", type=_text_option, dest="feedback", metavar="FILE",
                          help="Read the requested changes from a UTF-8 file")
    review.add_argument("--target-ref", help="Displayed ID@VERSION or versioned download name for a file-specific revision")
    for action in (post, reply):
        action.add_argument("--provenance", choices=("human","proxy-rehearsal"), default="human")
    actions["artifact"].add_argument("--artifact-id", required=True)
    actions["artifact"].add_argument("--version", required=True, type=int)
    actions["artifact"].add_argument("--download-dir", type=Path, help="Save a verified copy under its versioned download name")
    actions["export"].add_argument("--evidence-dir", type=Path, help="Save local team evidence and metrics, excluding private conversations")
    actions["export"].add_argument("--delivery-id", help="Select a file delivery to download as a ZIP")
    actions["export"].add_argument("--download-dir", type=Path, help="Save the selected delivery with original paths inside the ZIP")


def _read(path):
    if path.stat().st_size > 65536:
        raise ValueError("Human input exceeds 64 KiB")
    return path.read_text(encoding="utf-8").strip()


def _read_attachment(path):
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Expected a regular UTF-8 assignment file of at most 64 KiB")
    return path.read_bytes().decode("utf-8")


def _text_option(filename):
    """Read literal text for flags whose contents may include spaces or option-like tokens."""
    try:
        return _read_attachment(Path(filename))
    except (OSError, ValueError) as exc:
        raise argparse.ArgumentTypeError("Choose a readable UTF-8 text file of at most 64 KiB") from exc


@contextmanager
def _live_display(store, session):
    """Show real progress during blocking interactive commands; stdout remains the CLI protocol."""
    if not sys.stderr.isatty():
        yield
        return
    from .team_clock import status_line
    stopped = threading.Event()
    def refresh():
        previous = ""
        while not stopped.wait(1):
            try:
                line = status_line(store.status(session))
            except (FileNotFoundError, ValueError, RuntimeError):
                continue
            if line != previous:
                print(line, file=sys.stderr, flush=True)
                previous = line
    worker = threading.Thread(target=refresh, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stopped.set()
        worker.join(timeout=1)


def dispatch_team(args, settings):
    from evo_ma.cli import load_json, run_exit_code
    from .engine import TeamEngine

    command = args.team_command
    session = args.session
    from evo_ma.runtime.store import safe_id
    path = settings.data_dir / "sessions" / safe_id(session) / "session.json"
    if ((command == "create" and (args.roster or args.profile_file)) or
            (command != "create" and path.is_file() and json.loads(path.read_bytes()).get("runtime")=="prompt-native")):
        from .native_cli import dispatch
        return dispatch(args, settings)
    if command == "export" and args.evidence_dir:
        raise ValueError("Use an instructor-defined group for an evidence export.")
    if command == "git":
        raise ValueError("Git approval requires an instructor-defined group.")
    store = Sessions(settings.data_dir, TeamEngine(settings))
    if command == "compose":
        raise ValueError("Feedback drafting requires an instructor-defined group.")
    if command == "update" and getattr(args, "base_ref", None):
        raise ValueError("Version-specific feedback requires an instructor-defined group.")
    if command == "private":
        from .private_chat import ask_private
        question = _read(args.message_file) if args.message_file else args.message
        return ask_private(store, session, args.agent, args.thread, question, include_status=args.include_status,
                           run_id=args.run_id, work_order=args.work_order, work_change=args.work_change), 0
    if command == "create":
        from .task_intake import read_task_pack, read_task_prompt
        queue = ([read_task_prompt(p) for p in args.task_file] if args.task_file else
                 read_task_pack(args.task_pack, args.profile) if args.task_pack else [])
        digest = verified_role_launcher(settings.team_role_launcher) if args.mode == "live" else None
        scenario = build_scenario(session, args.profile, roster=args.roster, profile_file=args.profile_file,
                                  researcher_implementation=args.researcher_implementation)
        return store.create(scenario, args.mode, source_mode=args.source_mode or "web", private_agent=args.private_agent,
                            require_delivery_approval=args.require_delivery_approval, role_launcher_digest=digest,
                            task_queue=queue, task_count=args.task_count, session_seconds=args.session_seconds,
                            max_revisions=args.max_revisions,max_clarifications=args.max_clarifications,
                            max_recoveries=args.max_recoveries), 0
    if command == "start":
        if args.case is not None and store.status(session)["mode"] != "offline":
            raise ValueError("--case is available only for an offline session")
        with _live_display(store, session):
            options = load_json(args.case) if args.case else {}
            if args.no_web_search:
                options["web_search"] = False
            result = store.start(session,options=options)
        return result, run_exit_code(result)
    if command == "review-delivery":
        with _live_display(store, session):
            return store.review_delivery(session, args.run_id, args.delivery_id, args.decision,
                                         feedback=args.feedback, target_ref=args.target_ref), 0
    if command == "post":
        if args.case is not None and store.status(session)["mode"] != "offline":
            raise ValueError("--case is available only for an offline session")
        options = load_json(args.case) if args.case is not None else {}
        options["on_stall"] = args.on_stall or options.get("on_stall", "ask")
        if args.no_web_search:
            options["web_search"] = False
        if args.learn_memory is not None:
            options["learn_memory"] = args.learn_memory
        if args.accept:
            options["acceptance"] = args.accept
        if args.review:
            options["review"] = True
        if args.require_reviewed_code:
            options.update(require_reviewed_code=True, review=True)
            if not args.review:
                options["code_review_only"] = True
        if args.run_entry:
            options["run_entry"] = args.run_entry
        if args.code_accept:
            options["code_acceptance"] = args.code_accept
        if args.timeout_seconds is not None:
            options["budget"] = {**options.get("budget", {}), "timeout_s": args.timeout_seconds}
        if args.material:
            materials = {}
            for path in args.material:
                if path.name in materials:
                    raise ValueError("Supplied materials must have distinct filenames")
                materials[path.name] = _read_attachment(path)
            options["materials"] = materials
        if args.author:
            options["author"] = args.author
        if args.report:
            options["report"] = {"name": args.report.name, "text": _read_attachment(args.report)}
        if args.source_run:
            options["source_run_id"] = args.source_run
        goal = _read(args.goal_file) if args.goal_file else args.goal
        with _live_display(store, session):
            result = store.post(session, goal, run_id=args.run_id, options=options, provenance=args.provenance,
                                revision_of=args.revision_of)
        return result, run_exit_code(result)
    if command == "status":
        result = store.status(session)
        if args.watch:
            from .team_clock import status_line
            while True:
                print(status_line(result), file=sys.stderr, flush=True)
                progress = result.get("progress") or {}
                if progress.get("session_complete"):
                    break
                if progress.get("session_deadline_reached"):
                    if result["status"] not in TERMINAL_STATUSES:
                        try:
                            result = store.finish_expired(session, result["run_id"])
                        except (SessionBusyError, RunBusyError):
                            result["next_action"] = (
                                "Another team process is finishing this assignment. "
                                f"If it exits before returning a result, run team resume --session {session} "
                                "to collect the partial result.")
                            print(result["next_action"], file=sys.stderr, flush=True)
                    break
                if not progress.get("waiting_on") and result["status"] not in {
                        "CREATED", "READY", "REGISTERED", "RUNNING", "WAITING_CHILD",
                        "WAITING_REVIEW", "WAITING_TOOL", "WAITING_HUMAN"}:
                    break
                time.sleep(1)
                result = store.status(session)
        return result, 0
    if command == "update":
        content = _read(args.message_file) if args.message_file else args.message
        return store.update(session, args.run_id, content, update_id=args.update_id, provenance=args.provenance), 0
    if command == "export":
        if args.download_dir is not None or args.delivery_id is not None:
            if args.download_dir is None or not args.delivery_id:
                raise ValueError("Use --download-dir and --delivery-id together for a delivery ZIP.")
            from .public_files import download_delivery
            return download_delivery(store, session, args.delivery_id, args.download_dir), 0
        return store.export(session), 0
    if command == "artifact":
        packet = store.artifact(session, args.artifact_id, args.version)
        if args.download_dir is not None:
            from .public_files import download_file
            return {"ref":packet["ref"], "saved_to":download_file(args.download_dir, packet)}, 0
        return packet, 0
    if command == "reply":
        answer = _read(args.answer_file) if args.answer_file else args.answer
        with _live_display(store, session):
            result = store.reply(session, args.request_id, run_id=args.run_id, answer=answer, decision=args.decision,
                                 action_hash=args.action_hash, provenance=args.provenance, explain=args.explain,
                                 confirm_answer=args.confirm_answer)
        return result, 0
    if command == "resume":
        with _live_display(store, session):
            result = store.resume(session)
        return result, run_exit_code(result)
    raise ValueError("Unknown team command")
