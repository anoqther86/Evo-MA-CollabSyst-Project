"""Trusted Coder tool gateway. Roles can request, but cannot choose callers."""

from __future__ import annotations

from pathlib import Path
import time

from evo_ma.artifacts import FileArtifactStore
from evo_ma.contracts import BoundToolRequest, ErrorInfo, ToolResult
from evo_ma.sandbox import LocalSandboxBackend
from .files import WorkspaceFiles


class CoderToolGateway:
    """Expose a narrow file, execution and artifact surface for one Coder scope."""

    def __init__(self, workspace: Path, data_root: Path, caller: str, scope_id: str, *, sandbox=None) -> None:
        if caller != "coder":
            raise ValueError("Coder tools can only be bound to the coder role")
        self.files = WorkspaceFiles(workspace)
        self.artifacts = FileArtifactStore(data_root, workspace, "coder", scope_id)
        self.sandbox = sandbox or LocalSandboxBackend(workspace)
        self.caller, self.scope_id = caller, scope_id

    def execute(self, request: BoundToolRequest) -> ToolResult:
        if request.caller != self.caller or request.scope_id != self.scope_id:
            return self._error(request, "PERMISSION_DENIED", "Tool request is outside this bound role or scope.")
        started = time.monotonic()
        try:
            tool, args = request.tool_name, request.arguments
            if tool == "files.read":
                return self._ok(request, self.files.read(str(args["path"]), args.get("limit")), started)
            if tool == "files.write":
                return self._ok(request, self.files.write(str(args["path"]), str(args["content"]), str(args["mode"]), args.get("expected_hash")), started)
            if tool == "files.delete":
                return self._ok(request, self.files.delete(str(args["path"]), str(args["expected_hash"])), started)
            if tool in {"code.run", "code.test"}:
                return self.sandbox.run_code(request)
            if tool == "artifacts.export":
                ref = self.artifacts.export([str(path) for path in args["paths"]])
                return ToolResult(request_id=request.request_id, ok=True, data={"mode": "local", "isolation": "unverified_local"}, artifact_refs=[ref], elapsed_ms=(time.monotonic()-started)*1000)
            if tool == "artifacts.import":
                from evo_ma.contracts import ArtifactRef
                paths = self.artifacts.import_to_workspace(ArtifactRef.model_validate(args["ref"]), str(args.get("destination", "inputs")))
                return self._ok(request, {"paths": paths}, started)
            return self._error(request, "NOT_FOUND", "Tool is not registered for the Coder role.")
        except PermissionError as exc:
            return self._error(request, "PERMISSION_DENIED", str(exc), started)
        except (KeyError, TypeError, ValueError, FileNotFoundError, FileExistsError) as exc:
            code = "VERSION_CONFLICT" if str(exc) == "VERSION_CONFLICT" else "TOOL_ERROR"
            return self._error(request, code, str(exc), started)

    @staticmethod
    def _ok(request: BoundToolRequest, data: dict, started: float) -> ToolResult:
        return ToolResult(request_id=request.request_id, ok=True, data=data, elapsed_ms=(time.monotonic()-started)*1000)

    @staticmethod
    def _error(request: BoundToolRequest, code: str, message: str, started: float | None = None) -> ToolResult:
        return ToolResult(request_id=request.request_id, ok=False, error=ErrorInfo(code=code, message=message), elapsed_ms=0 if started is None else (time.monotonic()-started)*1000)
