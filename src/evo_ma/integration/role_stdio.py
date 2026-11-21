"""One fixed team role step, with a single model exchange over controller pipes."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import json
import re
from typing import BinaryIO

from evo_ma.contracts import (
    ROLES, ErrorInfo, ModelResult, RoleExecutionRequest, RoleExecutionResult, canonical_json,
)

from .coordinator import ModelCoordinator, ModelPersona
from .team import TeamBackend, build_team_registry


MAX_FRAME_BYTES = 1024 * 1024


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("Non-finite JSON number")


def _receive(stream, fields):
    line = stream.readline(MAX_FRAME_BYTES + 1)
    if len(line) > MAX_FRAME_BYTES or not line.endswith(b"\n"):
        raise ValueError("Invalid worker frame length")
    frame = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_keys, parse_constant=_reject_constant)
    if not isinstance(frame, dict) or set(frame) != fields:
        raise ValueError("Invalid worker frame fields")
    return frame


def _send(stream, frame):
    line = canonical_json(frame).encode("utf-8") + b"\n"
    if len(line) > MAX_FRAME_BYTES:
        raise ValueError("Worker frame exceeds size limit")
    stream.write(line)
    stream.flush()


class _BrokerModel:
    def __init__(self, reader, writer):
        self.reader = reader
        self.writer = writer
        self.called = False

    def generate_json(self, messages, schema, budget):
        if self.called:
            raise ValueError("A role step can request at most one model call")
        self.called = True
        # The controller supplies the bound budget and credentials independently.
        _send(self.writer, {"kind": "model", "messages": messages, "schema": schema})
        frame = _receive(self.reader, {"kind", "result"})
        result = ModelResult.model_validate(frame["result"])
        if frame["kind"] != "model_result" or result.provider not in {"hkgai", "deepseek"}:
            raise ValueError("Invalid real model response")
        return result


class _Catalog:
    """The parent authorizes and executes tools. The role receives names only."""
    def __init__(self, role, names):
        if not isinstance(names, list) or len(names) > 64 or any(
            not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,63}", name) for name in names
        ) or len(set(names)) != len(names):
            raise ValueError("Invalid tool catalog")
        self.role = role
        self.names = names

    def catalog(self, role):
        if role != self.role:
            raise PermissionError("Mismatched role")
        return list(self.names)

    def bind_task(self, task, *, context):
        if task.assigned_agent != self.role:
            raise PermissionError("Mismatched task")


def _implementations(role, request):
    task = request.task
    scenario = request.context.scenario
    if (request.mode != "real" or task.assigned_agent != role or scenario.get("slot") != role
            or scenario.get("scope_id") != task.scope_id):
        raise PermissionError("Mismatched role, scope or transport")
    actors = scenario.get("actors")
    if not isinstance(actors, list) or not 1 <= len(actors) <= len(ROLES):
        raise ValueError("Invalid role roster")
    rows = {}
    actor_ids = set()
    for actor in actors:
        slot = actor["slot"]
        actor_id = actor["actor_id"]
        if slot not in ROLES or slot in rows or not isinstance(actor_id, str) or not actor_id or actor_id in actor_ids:
            raise ValueError("Invalid roster member")
        rows[slot] = actor
        actor_ids.add(actor_id)
    if role not in rows or scenario.get("actor_id") != rows[role]["actor_id"]:
        raise PermissionError("Role identity differs from roster")
    if len(rows) != len(ROLES) and not task.scope_id.startswith(("private:", "share:")):
        raise ValueError("Incomplete group roster")
    if task.scope_id.startswith("private:") and task.scope_id.split(":", 2)[1] != role:
        raise PermissionError("Only the private conversation recipient may run")
    if "participants" in scenario:
        participants = scenario["participants"]
        if not isinstance(participants, list) or role not in participants:
            raise PermissionError("Role is outside the task scope")
    # build_team_registry selects installed implementations for four slots. Only
    # the CLI-bound role runs; hidden slots never enter the step's actual context.
    return [{"slot": slot, "implementation": rows.get(slot, {}).get("implementation", slot)} for slot in ROLES]


def run_worker(role: str, reader: BinaryIO, writer: BinaryIO) -> int:
    execution_id = "invalid-request"
    try:
        frame = _receive(reader, {"request", "tool_catalog"})
        request = RoleExecutionRequest.model_validate(frame["request"])
        execution_id = request.execution_id
        actors = _implementations(role, request)
        gateway = _Catalog(role, frame["tool_catalog"])
        with redirect_stdout(None), redirect_stderr(None):
            registry = build_team_registry(ModelCoordinator(), ModelPersona(), actors=actors)
            backend = TeamBackend(registry, _BrokerModel(reader, writer), gateway, mode="real")
            result = backend.run_role(request)
        _send(writer, {"kind": "result", "result": result.model_dump(mode="json")})
        return 0 if result.ok else 3
    except Exception as exc:
        # Never serialize raw input, validation messages, paths or tracebacks.
        code = "PERMISSION_DENIED" if isinstance(exc, PermissionError) else "INVALID_REPLY"
        result = RoleExecutionResult(execution_id=execution_id, mode="real", ok=False,
                                    error=ErrorInfo(code=code, message="Invalid team worker request or response."))
        _send(writer, {"kind": "result", "result": result.model_dump(mode="json")})
        return 2
