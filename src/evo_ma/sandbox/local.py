"""Bounded local runner for development fixtures, never a production sandbox."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time

from evo_ma.contracts import BoundToolRequest, ErrorInfo, RoleExecutionRequest, RoleExecutionResult, ToolResult


class LocalSandboxBackend:
    """Run a fixed Python/pytest command inside one trusted workspace.

    It purposely exposes no shell and returns ``isolation=unverified_local`` in
    every result.  Deployments must replace it with the Apptainer backend after
    the platform checks in the development guide have passed.
    """

    def __init__(self, workspace: Path, *, python: str | None = None, timeout_s: float = 60.0, output_limit: int = 65536) -> None:
        self.workspace = Path(workspace).resolve()
        self.python = python or sys.executable
        self.timeout_s = timeout_s
        self.output_limit = output_limit
        self._cancelled: set[str] = set()

    def run_role(self, request: RoleExecutionRequest) -> RoleExecutionResult:
        # Role execution needs a validated image and credential injection policy;
        # this local code runner intentionally cannot substitute for either.
        return RoleExecutionResult(execution_id=request.execution_id, ok=False,
            error=ErrorInfo(code="SANDBOX_UNAVAILABLE", message="Local backend does not run role workers; use the fixed role image backend."), mode=request.mode)

    def run_code(self, request: BoundToolRequest) -> ToolResult:
        if request.tool_name not in {"code.run", "code.test"}:
            return ToolResult(request_id=request.request_id, ok=False,
                error=ErrorInfo(code="NOT_FOUND", message="Local sandbox only handles code.run and code.test."))
        args = request.arguments
        try:
            if request.tool_name == "code.run":
                entry = self._safe_path(str(args["entry"]))
                command = [self.python, str(entry), *self._string_list(args.get("args", []))]
            else:
                command = [self.python, "-m", "pytest", *self._pytest_args(args.get("args", []))]
        except (KeyError, TypeError, ValueError) as exc:
            return ToolResult(request_id=request.request_id, ok=False,
                error=ErrorInfo(code="TOOL_ERROR", message=f"Invalid execution request: {exc}"))
        started = time.monotonic()
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        }
        # Windows Python needs these OS values even in a credential-free child
        # environment. They contain no model/Git secrets and are not copied on POSIX.
        for name in ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "TEMP", "TMP"):
            if os.environ.get(name):
                env[name] = os.environ[name]
        try:
            completed = subprocess.run(command, cwd=self.workspace, env=env, text=True, input="", capture_output=True,
                                       timeout=float(args.get("timeout_s", self.timeout_s)), shell=False)
        except subprocess.TimeoutExpired as exc:
            output, truncated = self._bound_output((exc.stdout or "") + (exc.stderr or ""))
            return ToolResult(request_id=request.request_id, ok=False,
                error=ErrorInfo(code="TIMEOUT", message="Local development runner exceeded its time budget."),
                data={"mode": "local", "isolation": "unverified_local", "output": output},
                elapsed_ms=(time.monotonic() - started) * 1000, truncated=truncated)
        output, truncated = self._bound_output((completed.stdout or "") + (completed.stderr or ""))
        data = {"mode": "local", "isolation": "unverified_local", "exit_code": completed.returncode, "output": output}
        if completed.returncode:
            return ToolResult(request_id=request.request_id, ok=False,
                error=ErrorInfo(code="TOOL_ERROR", message="Program exited with a nonzero status."), data=data,
                elapsed_ms=(time.monotonic() - started) * 1000, truncated=truncated)
        return ToolResult(request_id=request.request_id, ok=True, data=data,
                          elapsed_ms=(time.monotonic() - started) * 1000, truncated=truncated)

    def cancel(self, execution_id: str) -> bool:
        self._cancelled.add(execution_id)
        return True

    def _safe_path(self, value: str) -> Path:
        path = (self.workspace / value).resolve()
        if not value or path == self.workspace or self.workspace not in path.parents or not path.is_file():
            raise ValueError("entry must be an existing workspace-relative regular file")
        return path

    @staticmethod
    def _string_list(value: object) -> list[str]:
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise ValueError("args must be a list of strings")
        return value

    def _pytest_args(self, value: object) -> list[str]:
        args = self._string_list(value)
        if any(arg.startswith("-") and arg not in {"-q", "-x", "-k", "--maxfail=1"} for arg in args):
            raise ValueError("pytest options are not in the fixed allowlist")
        return args

    def _bound_output(self, value: str) -> tuple[str, bool]:
        if len(value.encode("utf-8")) <= self.output_limit:
            return value, False
        encoded = value.encode("utf-8")[:self.output_limit]
        return encoded.decode("utf-8", errors="replace"), True
