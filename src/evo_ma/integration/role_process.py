"""Run a fixed role worker via a deployment-owned launcher and broker its model call."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import tempfile
import time

from evo_ma.contracts import (
    ROLES, ErrorInfo, ModelUsage, RoleExecutionRequest, RoleExecutionResult, ToolResult, canonical_json, validate_reply,
)
from evo_ma.runtime.fakes import _RoleDeadline, _RoleStepTimeout, _TimerUnavailable

from .role_stdio import MAX_FRAME_BYTES, _reject_constant, _unique_keys, step_call_limit
from .team import model_transport_failure
from .model_memory import presented_ids


def verified_role_launcher(launcher):
    if launcher is None or not launcher.is_absolute() or not launcher.is_file() or not os.access(launcher, os.X_OK):
        raise ValueError("Set EVO_TEAM_ROLE_LAUNCHER to the verified launcher from prepare_team_roles.py.")
    report_path = launcher.parent / "verification.json"
    if not report_path.is_file():
        raise ValueError("Prepare and verify the four private worker environments before using this group.")
    report = json.loads(report_path.read_bytes())
    with launcher.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    if (report.get("passed") is not True or report.get("launcher_sha256") != digest
            or report.get("host") != os.uname().nodename
            or any(report.get(table, {}).get(role, {}).get("passed") is not True
                   for role in ROLES for table in ("spaces", "channels"))
            or any(report["spaces"][role].get("checks", {}).get("other_team_private_spaces_absent") is not True
                   for role in ROLES)):
        raise ValueError("The current four-role launcher does not match its local isolation results.")
    return digest


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


class _Frames:
    def __init__(self, process, deadline):
        self.reader = process.stdout.fileno()
        self.writer = process.stdin.fileno()
        os.set_blocking(self.reader, False)
        os.set_blocking(self.writer, False)
        self.buffer = bytearray()
        self.deadline = deadline

    def write(self, value):
        encoded = canonical_json(value).encode() + b"\n"
        if len(encoded) > MAX_FRAME_BYTES:
            raise ValueError("Worker frame exceeds the size limit")
        data = memoryview(encoded)
        while data:
            if not select.select([], [self.writer], [], _remaining(self.deadline))[1]:
                raise TimeoutError
            data = data[os.write(self.writer, data):]

    def read(self):
        while True:
            newline = self.buffer.find(b"\n")
            if newline != -1:
                line = bytes(self.buffer[:newline + 1])
                del self.buffer[:newline + 1]
                frame = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_keys, parse_constant=_reject_constant)
                if not isinstance(frame, dict):
                    raise ValueError("Expected a worker frame")
                return frame
            if len(self.buffer) >= MAX_FRAME_BYTES:
                raise ValueError("Unterminated worker frame")
            if not select.select([self.reader], [], [], _remaining(self.deadline))[0]:
                raise TimeoutError
            chunk = os.read(self.reader, min(65536, MAX_FRAME_BYTES - len(self.buffer)))
            if not chunk:
                raise ValueError("Missing worker result")
            self.buffer.extend(chunk)


class FixedRoleBackend:
    """The launcher supplies OS isolation. The controller alone holds the provider credential."""

    isolation_verified = False

    def __init__(self, launcher: Path, model, gateway):
        self.launcher = Path(launcher)
        if not self.launcher.is_absolute() or not self.launcher.is_file() or not os.access(self.launcher, os.X_OK):
            raise ValueError("Set the fixed role launcher to an absolute executable path.")
        with self.launcher.open("rb") as executable:
            self.deployment_id = hashlib.file_digest(executable, "sha256").hexdigest()
        self.model = model
        self.gateway = gateway
        self.active = {}
        self.last_model_failure = None

    def run_role(self, request):
        self.last_model_failure = None
        self.last_model_memory_ids = set()
        model_failure = None
        request = RoleExecutionRequest.model_validate(request)
        start = time.monotonic()
        budget = request.context.remaining_budget
        deadline = start + min(120.0, budget.remaining_seconds)
        usage = ModelUsage()

        def failure(code, message):
            return RoleExecutionResult(execution_id=request.execution_id, mode=request.mode, ok=False,
                error=ErrorInfo(code=code, message=message), usage=usage, elapsed_ms=(time.monotonic()-start)*1000)

        if request.mode != "real":
            return failure("PERMISSION_DENIED", "The fixed team worker requires live transport.")
        if budget.steps_remaining <= 0 or deadline <= start:
            return failure("BUDGET_EXCEEDED", "No role step budget remains.")
        role = request.task.assigned_agent
        team = request.context.scenario.get("session_id") or request.task.scope_id
        workspace_id = hashlib.sha256(team.encode("utf-8")).hexdigest()
        from .work_orders import assigned_catalog
        catalog = assigned_catalog(self.gateway, request.task, request.context)
        self.gateway.bind_task(request.task, context=request.context)
        try:
            with tempfile.TemporaryDirectory(prefix="evo-role-") as directory:
                proc = subprocess.Popen([str(self.launcher), role], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, cwd=directory, env={"PATH": os.defpath, "LANG": "C.UTF-8",
                                                                 "EVO_TEAM_WORKSPACE_ID": workspace_id},
                    close_fds=True, start_new_session=True)
                self.active[request.execution_id] = proc
                try:
                    frames = _Frames(proc, deadline)
                    frames.write({"request": request.model_dump(mode="json"), "tool_catalog": catalog})
                    frame = frames.read()
                    limit = step_call_limit(request)
                    calls = 0
                    while frame.get("kind") == "model":
                        if calls >= limit:
                            raise ValueError("Role exceeded its model-call budget")
                        calls += 1
                        if (set(frame) != {"kind", "messages", "schema"} or not isinstance(frame["schema"], dict)
                                or not isinstance(frame["messages"], list) or not frame["messages"]
                                or not all(isinstance(m, dict) and set(m) == {"role", "content"}
                                           and m["role"] in {"system", "assistant", "user"}
                                           and isinstance(m["content"], (str, dict)) for m in frame["messages"])):
                            raise ValueError("Invalid model frame")
                        limited = budget.model_copy(update={"remaining_seconds": _remaining(deadline)})
                        # HTTP transport timeouts apply to individual I/O operations.
                        # The fixed role lease also covers the whole provider exchange.
                        with _RoleDeadline(limited.remaining_seconds) as lease:
                            if not lease.timer_enabled:
                                return failure("SANDBOX_UNAVAILABLE", "A hard provider deadline is unavailable.")
                            response = self.model.generate_json(frame["messages"], frame["schema"], limited)
                        if response.ok:
                            self.last_model_memory_ids.update(presented_ids(request, frame["schema"], frame["messages"]))
                        usage = ModelUsage(**{name: getattr(usage, name) + count
                                              for name, count in response.usage.model_dump().items()})
                        model_failure = model_transport_failure(self.model, response, request.execution_id)
                        frames.write({"kind": "model_result", "result": response.model_dump(mode="json")})
                        frame = frames.read()
                    if set(frame) != {"kind", "result"} or frame["kind"] != "result":
                        raise ValueError("Expected exactly one final worker result")
                    result = RoleExecutionResult.model_validate(frame["result"])
                    if result.execution_id != request.execution_id or result.mode != request.mode:
                        raise ValueError("Worker result does not belong to this execution")
                    if result.ok:
                        validate_reply(result.reply, request.task, request.context)
                    proc.stdin.close()
                    expected_codes = {0} if result.ok else {2, 3}
                    if proc.wait(timeout=_remaining(deadline)) not in expected_codes:
                        raise ValueError("Worker exit status and result disagree")
                    if frames.buffer or os.read(frames.reader, 1):
                        raise ValueError("Unexpected trailing worker output")
                    self.last_model_failure = model_failure
                    return result.model_copy(update={"usage": usage, "elapsed_ms": (time.monotonic()-start)*1000})
                finally:
                    self.cancel(request.execution_id)
                    proc.stdin.close()
                    proc.stdout.close()
                    proc.wait()
        except _TimerUnavailable:
            return failure("SANDBOX_UNAVAILABLE", "A hard provider deadline is unavailable.")
        except (_RoleStepTimeout, TimeoutError, subprocess.TimeoutExpired):
            return failure("TIMEOUT", "Fixed role worker exceeded its deadline.")
        except (ValueError, TypeError, KeyError, RecursionError):
            return failure("INVALID_REPLY", "Fixed role worker returned an invalid protocol frame.")
        except OSError:
            return failure("SANDBOX_UNAVAILABLE", "Fixed role launcher or its transport is unavailable.")

    def cancel(self, execution_id):
        proc = self.active.pop(execution_id, None)
        if proc is None:
            return False
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        return True

    def run_code(self, request):
        return ToolResult(request_id=request.request_id, ok=False,
            error=ErrorInfo(code="SANDBOX_UNAVAILABLE", message="Generated code requires a separate verified runner."))
