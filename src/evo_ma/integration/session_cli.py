"""CLI commands for trusted scene initialization and sequential group assignments."""
from __future__ import annotations
import argparse
from pathlib import Path

from evo_ma.contracts import ROLES
from .scenarios import TEACHER, build_scenario
from .session import Sessions


def add_team_commands(subs, common):
    team = subs.add_parser("team", parents=[common], help="Create a scenario team and post sequential assignments")
    commands = team.add_subparsers(dest="team_command", required=True)
    actions = {}
    for command, help_text in {
        "create":"Create four actors with stable identities",
        "post":"Post and execute the next group assignment",
        "status":"Show current group assignment",
        "reply":"Queue a real or proxy-rehearsal human answer",
        "update":"Add a requester instruction to an active group assignment",
        "resume":"Continue the last assignment and consume pending replies",
        "export":"Export the group transcript, deliveries and timings as JSON",
        "artifact":"Read a verified version delivered to this group",
        "private":"Ask one roster member a private question while the group works",
    }.items():
        parser = commands.add_parser(command, parents=[common], help=help_text)
        parser.add_argument("--session", required=True)
        actions[command] = parser
    create = actions["create"]
    private = actions["private"]
    private.add_argument("--agent", required=True, help="Classroom actor ID or protocol slot")
    private.add_argument("--thread", default="main", help="Private conversation name for this actor")
    question = private.add_mutually_exclusive_group(required=True)
    question.add_argument("--message")
    question.add_argument("--message-file", type=Path)
    private.add_argument("--include-status", action="store_true",
                         help="Include only this actor's public task IDs, kinds and current statuses")
    create.add_argument("--private-agent", choices=ROLES,
                        help="Open a private conversation between the requester and this role")
    profiles = create.add_mutually_exclusive_group()
    profiles.add_argument("--profile", default="equipment", choices=("equipment", *TEACHER))
    profiles.add_argument("--profile-file", type=Path, help="Trusted JSON actor definitions")
    create.add_argument("--roster", type=Path, help="Teacher role initialization Markdown or original ZIP")
    create.add_argument("--researcher-implementation", choices=("researcher", "persona"),
                        help="Select the source-backed Researcher or the general actor for this session's research slot")
    create.add_argument("--mode", choices=("offline","live"), default="offline",
                        help="live enables the configured provider and counts real requests")
    create.add_argument("--source-mode", choices=("web", "local_only"), default="web",
                        help="local_only allows the model to use only the task and supplied materials")
    post = actions["post"]
    update = actions["update"]
    update.add_argument("--run-id", required=True)
    update.add_argument("--update-id", help="Deduplication ID; defaults to a hash of this message and provenance")
    update.add_argument("--provenance", choices=("human", "proxy-rehearsal"), default="human")
    body = update.add_mutually_exclusive_group(required=True)
    body.add_argument("--message")
    body.add_argument("--message-file", type=Path)
    post.add_argument("--run-id", help="Unique assignment ID (generated if omitted)")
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
    post.add_argument("--timeout-seconds", type=int, help="Wall-clock limit for the whole assignment, including revisions")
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
    memory.add_argument("--learn-memory", dest="learn_memory", action="store_true", help="Allow evidence-backed Coordinator lessons")
    memory.add_argument("--frozen-memory", dest="learn_memory", action="store_false", help="Retrieve existing experience without writing new entries")
    post.set_defaults(learn_memory=None)
    post.add_argument("--case", type=Path, help="Required offline: JSON with scripts keyed by internal role; optional acceptance, review, budget")
    reply = actions["reply"]
    reply.add_argument("--run-id", help="Require the question to belong to this current assignment")
    reply.add_argument("--request-id", required=True)
    response = reply.add_mutually_exclusive_group(required=True)
    response.add_argument("--answer")
    response.add_argument("--answer-file", type=Path)
    response.add_argument("--decision", choices=("approve","deny"))
    reply.add_argument("--action-hash")
    for action in (post, reply):
        action.add_argument("--provenance", choices=("human","proxy-rehearsal"), default="human")
    actions["artifact"].add_argument("--artifact-id", required=True)
    actions["artifact"].add_argument("--version", required=True, type=int)


def _read(path):
    if path.stat().st_size > 65536:
        raise ValueError("Human input exceeds 64 KiB")
    return path.read_text(encoding="utf-8").strip()


def _read_attachment(path):
    if not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Expected a regular UTF-8 assignment file of at most 64 KiB")
    return path.read_bytes().decode("utf-8")


def dispatch_team(args, settings):
    from evo_ma.cli import load_json, run_exit_code
    from .engine import TeamEngine

    store = Sessions(settings.data_dir, TeamEngine(settings))
    command = args.team_command
    session = args.session
    if command == "private":
        from .private_chat import ask_private
        question = _read(args.message_file) if args.message_file else args.message
        return ask_private(store, session, args.agent, args.thread, question, include_status=args.include_status), 0
    if command == "create":
        scenario = build_scenario(session, args.profile, roster=args.roster, profile_file=args.profile_file,
                                  researcher_implementation=args.researcher_implementation)
        return store.create(scenario, args.mode, source_mode=args.source_mode, private_agent=args.private_agent), 0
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
        result = store.post(session, goal, run_id=args.run_id, options=options, provenance=args.provenance)
        return result, run_exit_code(result)
    if command == "status":
        return store.status(session), 0
    if command == "update":
        content = _read(args.message_file) if args.message_file else args.message
        return store.update(session, args.run_id, content, update_id=args.update_id, provenance=args.provenance), 0
    if command == "export":
        return store.export(session), 0
    if command == "artifact":
        return store.artifact(session, args.artifact_id, args.version), 0
    if command == "reply":
        answer = _read(args.answer_file) if args.answer_file else args.answer
        return store.reply(session, args.request_id, run_id=args.run_id, answer=answer, decision=args.decision,
                           action_hash=args.action_hash, provenance=args.provenance), 0
    if command == "resume":
        result = store.resume(session)
        return result, run_exit_code(result)
    raise ValueError("Unknown team command")
