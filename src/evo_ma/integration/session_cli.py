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
        "resume":"Continue the last assignment and consume pending replies",
        "export":"Export the group transcript, deliveries and timings as JSON",
        "artifact":"Read a verified version delivered to this group",
    }.items():
        parser = commands.add_parser(command, parents=[common], help=help_text)
        parser.add_argument("--session", required=True)
        actions[command] = parser
    create = actions["create"]
    create.add_argument("--private-agent", choices=ROLES,
                        help="Open a private conversation between the requester and this role")
    profiles = create.add_mutually_exclusive_group()
    profiles.add_argument("--profile", default="equipment", choices=("equipment", *TEACHER))
    profiles.add_argument("--profile-file", type=Path, help="Trusted JSON actor definitions")
    create.add_argument("--roster", type=Path, help="Teacher role initialization Markdown or original ZIP")
    create.add_argument("--mode", choices=("offline","live"), default="offline",
                        help="live enables the configured provider and counts real requests")
    post = actions["post"]
    post.add_argument("--run-id", help="Unique assignment ID (generated if omitted)")
    goal = post.add_mutually_exclusive_group(required=True)
    goal.add_argument("--goal")
    goal.add_argument("--goal-file", type=Path)
    post.add_argument("--accept", action="append", help="Public acceptance criterion (repeatable)")
    post.add_argument("--review", action="store_true", help="Require the framework's artifact review workflow")
    post.add_argument("--no-web-search", action="store_true", help="Disable both web search and page fetching for this run")
    memory = post.add_mutually_exclusive_group()
    memory.add_argument("--learn-memory", dest="learn_memory", action="store_true", help="Allow evidence-backed Coordinator lessons")
    memory.add_argument("--frozen-memory", dest="learn_memory", action="store_false", help="Retrieve existing experience without writing new entries")
    post.set_defaults(learn_memory=None)
    post.add_argument("--case", type=Path, help="Required offline: JSON with scripts keyed by internal role; optional acceptance, review, budget")
    reply = actions["reply"]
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


def dispatch_team(args, settings):
    from evo_ma.cli import load_json, run_exit_code
    from .engine import TeamEngine

    store = Sessions(settings.data_dir, TeamEngine(settings))
    command = args.team_command
    session = args.session
    if command == "create":
        scenario = build_scenario(session, args.profile, roster=args.roster, profile_file=args.profile_file)
        return store.create(scenario, args.mode, private_agent=args.private_agent), 0
    if command == "post":
        if args.case is not None and store.status(session)["mode"] != "offline":
            raise ValueError("--case is available only for an offline session")
        options = load_json(args.case) if args.case is not None else {}
        if args.no_web_search:
            options["web_search"] = False
        if args.learn_memory is not None:
            options["learn_memory"] = args.learn_memory
        if args.accept:
            options["acceptance"] = args.accept
        if args.review:
            options["review"] = True
        goal = _read(args.goal_file) if args.goal_file else args.goal
        result = store.post(session, goal, run_id=args.run_id, options=options, provenance=args.provenance)
        return result, run_exit_code(result)
    if command == "status":
        return store.status(session), 0
    if command == "export":
        return store.export(session), 0
    if command == "artifact":
        return store.artifact(session, args.artifact_id, args.version), 0
    if command == "reply":
        answer = _read(args.answer_file) if args.answer_file else args.answer
        return store.reply(session, args.request_id, answer=answer, decision=args.decision,
                           action_hash=args.action_hash, provenance=args.provenance), 0
    if command == "resume":
        result = store.resume(session)
        return result, run_exit_code(result)
    raise ValueError("Unknown team command")
