"""Small, explicit CLI for the A0-A6 mock scaffold."""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import platform
import re
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from evo_ma.config import Settings, load_settings


ROLES = ("coordinator", "researcher", "coder", "reviewer")


def emit(value: Any) -> None:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def load_json(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    if source.stat().st_size > 1_048_576:
        raise ValueError("Input JSON exceeds 1 MiB")
    result = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(result, dict):
        raise ValueError("Input JSON must be an object")
    return result


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data-dir", default=argparse.SUPPRESS,
                        help="Runtime data directory outside the repository")
    common.add_argument("--env-file", default=argparse.SUPPRESS,
                        help="Explicit trusted startup KEY=value file")
    parser = argparse.ArgumentParser(
        prog="evo_ma", parents=[common],
        description="Multi-agent CLI: persistent scenario teams and mock development commands.",
        epilog="Exit codes: 0 command accepted; 1 run/step failed; 2 invalid input/configuration. "
               "A waiting run is not a completed task. Independent evaluation is not implemented.",
    )
    subs = parser.add_subparsers(dest="command", required=True)
    doctor = subs.add_parser("doctor", parents=[common], help="Inspect local configuration only")
    doctor.add_argument("--offline", action="store_true", help="Never contact external services (always enforced)")

    agent = subs.add_parser("agent-test", parents=[common], help="Run one bounded role step")
    agent.add_argument("--agent", choices=ROLES, required=True)
    agent.add_argument("--case", required=True)
    agent.add_argument("--mock", action="store_true")
    agent.add_argument("--implementation", metavar="MODULE:CLASS",
                       help="Trusted developer plug-in; instantiated without arguments, never read from task JSON")

    run = subs.add_parser("run", parents=[common], help="Create and dispatch a mock run")
    run.add_argument("--task", required=True)
    run.add_argument("--run-id", required=True)
    run.add_argument("--mock", action="store_true")

    status = subs.add_parser("status", parents=[common], help="Show scope-filtered run status")
    status.add_argument("--run-id", required=True)
    status.add_argument("--scope-id")

    reply = subs.add_parser("reply", parents=[common], help="Queue a human clarification; then use resume")
    reply.add_argument("--run-id", required=True)
    reply.add_argument("--request-id", required=True)
    reply.add_argument("--answer-file", required=True)
    reply.add_argument("--scope-id")

    approve = subs.add_parser("approve", parents=[common], help="Queue a decision bound to a prepared action")
    approve.add_argument("--run-id", required=True)
    approve.add_argument("--request-id", required=True)
    approve.add_argument("--decision", choices=("approve", "deny"), required=True)
    approve.add_argument("--action-hash")
    approve.add_argument("--scope-id")

    resume = subs.add_parser("resume", parents=[common], help="Consume valid replies and continue saved mock state")
    resume.add_argument("--run-id", required=True)

    chat = subs.add_parser("chat", parents=[common], help="Create one mock task from a private or group message")
    chat.add_argument("--mode", choices=("group", "private"), required=True)
    chat.add_argument("--agent", choices=ROLES)
    chat.add_argument("--session", required=True)
    chat.add_argument("--message", help="One message; omitted means prompt the human once")
    chat.add_argument("--run-id")
    chat.add_argument("--mock", action="store_true")
    from evo_ma.integration.session_cli import add_team_commands
    add_team_commands(subs, common)
    return parser


def require_mock(args: argparse.Namespace, settings: Settings) -> None:
    if not getattr(args, "mock", False) and settings.mode != "mock":
        raise ValueError(
            "Real execution is unavailable in A0-A6; explicitly select --mock or EVO_MODE=mock. "
            "No API request was made."
        )


def doctor(settings: Settings) -> dict[str, Any]:
    versions: dict[str, str | None] = {}
    for name in ("langgraph", "pydantic", "httpx", "pytest"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    return {
        "mode": "mock", "offline": True, "python": platform.python_version(),
        "dependencies": versions, "data_dir": str(settings.data_dir),
        "provider": settings.provider or "unconfigured", "model": settings.model or "unconfigured",
        "api_key_configured": bool(settings.api_key),
        "capabilities": {
            "live_model": "UNVERIFIED", "real_tools": "UNVERIFIED", "real_sandbox": "UNVERIFIED",
            "independent_evaluation": "not_implemented", "mock_scaffold": "available",
        },
    }


def agent_test(args: argparse.Namespace, settings: Settings) -> tuple[dict[str, Any], int]:
    from evo_ma.contracts import AgentContext, AgentServices, RoleExecutionRequest, TaskInput
    from evo_ma.providers import MockModelClient
    from evo_ma.runtime.fakes import FakeSandboxBackend
    from evo_ma.runtime.registry import default_registry

    require_mock(args, settings)
    case = load_json(args.case)
    allowed = {"task", "context", "replies", "offer_reply", "model_responses", "mode"}
    if set(case) - allowed:
        raise ValueError("Unknown agent-test case fields")
    if case.get("mode", "mock") != "mock":
        raise ValueError("agent-test fixture must declare mock mode")
    model_responses = case.get("model_responses", [])
    if not isinstance(model_responses, list) or not all(isinstance(item, dict) for item in model_responses):
        raise ValueError("model_responses must be a list of JSON objects")
    task = TaskInput.model_validate(case["task"])
    context = AgentContext.model_validate(case["context"])
    if task.assigned_agent != args.agent:
        raise ValueError("--agent must match task.assigned_agent")
    registry = default_registry({args.agent: case.get("replies", [])})
    if case.get("offer_reply") is not None:
        from evo_ma.agents.base import ScriptedAgent
        registry.register(args.agent, ScriptedAgent(args.agent, case.get("replies", []),
                                                    offer_reply=case["offer_reply"]), replace=True)
    if args.implementation:
        module, separator, class_name = args.implementation.partition(":")
        if not separator or not module or not class_name or ":" in class_name:
            raise ValueError("--implementation must be MODULE:CLASS")
        implementation = getattr(importlib.import_module(module), class_name)()
        if not callable(getattr(implementation, "step", None)):
            raise ValueError("Implementation must provide step(task, context, services)")
        registry.register(args.agent, implementation, replace=True)
    request = RoleExecutionRequest(execution_id="agent-test-step", task=task, context=context,
                                   step_seq=0, revision=0)

    def services_factory(bound_request: RoleExecutionRequest) -> AgentServices:
        return AgentServices(
            model=MockModelClient(model_responses),
            memories=[memory.model_copy(deep=True) for memory in bound_request.context.memories],
            tool_catalog=["mock.echo", "mock.fail"],
        )

    result = FakeSandboxBackend(registry, services_factory=services_factory).run_role(request)
    output = result.model_dump(mode="json")
    output["mode"] = "mock"
    output["agent"] = args.agent
    output["isolation_verified"] = False
    return output, 0 if output.get("ok", output.get("reply") is not None) else 1


def run_exit_code(status: dict[str, Any]) -> int:
    failed = {"FAILED", "TIMED_OUT", "CANCELLED", "BLOCKED"}
    return 1 if status.get("status") in failed else 0


def dispatch(args: argparse.Namespace, settings: Settings) -> tuple[Any, int]:
    if args.command == "team":
        from evo_ma.integration.session_cli import dispatch_team
        return dispatch_team(args, settings)
    if args.command == "doctor":
        return doctor(settings), 0
    if args.command == "agent-test":
        return agent_test(args, settings)
    from evo_ma.runtime.dispatcher import Dispatcher

    runtime = Dispatcher(settings.data_dir)
    if args.command == "run":
        require_mock(args, settings)
        case = load_json(args.task)
        if case.get("mode", "mock") != "mock":
            raise ValueError("Task fixture must use mock mode")
        runtime.create_run(case, args.run_id)
        output = runtime.advance(args.run_id)
        return output, run_exit_code(output)
    if args.command == "status":
        return runtime.status(args.run_id, scope_id=args.scope_id), 0
    if args.command == "reply":
        source = Path(args.answer_file)
        if source.stat().st_size > 65536:
            raise ValueError("Human answer exceeds 64 KiB")
        answer = source.read_text(encoding="utf-8").strip()
        if not answer:
            raise ValueError("Human answer must not be empty")
        return runtime.enqueue_reply(args.run_id, args.request_id, answer=answer,
                                     scope_id=args.scope_id), 0
    if args.command == "approve":
        if args.decision == "approve" and not args.action_hash:
            raise ValueError("Approval requires --action-hash for the prepared action")
        return runtime.enqueue_reply(args.run_id, args.request_id, decision=args.decision,
                                     action_hash=args.action_hash, scope_id=args.scope_id), 0
    if args.command == "resume":
        output = runtime.advance(args.run_id)
        return output, run_exit_code(output)
    if args.command == "chat":
        require_mock(args, settings)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", args.session):
            raise ValueError("Session must be 1-64 letters, digits, underscores or hyphens")
        if args.mode == "private" and not args.agent:
            raise ValueError("Private chat requires --agent")
        if args.mode == "group" and args.agent:
            raise ValueError("Group chat includes all four roles; omit --agent")
        message = args.message if args.message is not None else input("Human> ")
        if not message.strip():
            raise ValueError("Chat message must not be empty")
        role = args.agent if args.mode == "private" else "coordinator"
        scope = f"private:{role}:{args.session}" if args.mode == "private" else f"group:{args.session}"
        participants = ["human", role] if args.mode == "private" else ["human", *ROLES]
        run_id = args.run_id or f"chat-{args.session}-{uuid4().hex[:12]}"
        case = {
            "mode": "mock", "goal": message.strip(), "assigned_agent": role,
            "acceptance": ["Return a structured mock answer in the selected scope"],
            "scope_id": scope, "participants": participants,
        }
        if args.mode == "private":
            # Ordinary private conversation is not a group plan or an artifact
            # review task, even when the selected role is Coordinator/Reviewer.
            case["scripts"] = {role: [{"kind": "submit", "payload": {
                "result_type": "answer",
                "summary": f"Mock private {role} reply; no other role received this message.",
                "artifact_refs": [], "evidence_event_ids": [],
            }}]}
        runtime.create_run(case, run_id, scope_id=scope, participants=participants)
        output = runtime.advance(run_id)
        return output, run_exit_code(output)
    raise ValueError("Unknown command")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings(data_dir=getattr(args, "data_dir", None),
                                 env_file=getattr(args, "env_file", None))
        output, code = dispatch(args, settings)
        emit(output)
        return code
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, ImportError, AttributeError) as exc:
        emit({"mode": "team" if args.command == "team" else "mock", "ok": False, "error": {"code": "CLI_ERROR", "message": str(exc)}})
        return 2
    except (EOFError, KeyboardInterrupt):
        emit({"mode": "team" if args.command == "team" else "mock", "ok": False, "error": {"code": "CANCELLED", "message": "Human input cancelled"}})
        return 2
