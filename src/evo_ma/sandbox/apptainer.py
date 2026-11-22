"""Verified Apptainer snapshot execution backend for the integrated team gateway."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import signal
import subprocess
import tempfile
import threading
import time
from types import MappingProxyType
from typing import Mapping

from evo_ma.contracts import BoundToolRequest, ErrorInfo, ToolResult


REQUIRED_CHECKS = frozenset({
    "home_hidden", "host_cwd_hidden", "network_blocked", "credentials_absent",
    "path_escape_rejected", "timeout_kills_tree", "output_bounded", "cross_workspace_denied",
})


class ApptainerSnapshotRunner:
    """Execute an immutable file snapshot in a verified, networkless image.

    Construction fails closed unless a trusted platform probe records every
    required isolation check and binds that record to the exact image bytes.
    """

    isolation_verified = True

    def __init__(self, *, image_path: Path, verification_path: Path, runtime_root: Path,
                 apptainer_bin: str = "apptainer", output_limit: int = 65536) -> None:
        if platform.system() != "Linux":
            raise RuntimeError("Verified Apptainer execution is available only on Linux compute nodes.")
        self.image_path = Path(image_path).resolve(strict=True)
        self.runtime_root = Path(runtime_root).resolve()
        self.runtime_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        record = json.loads(Path(verification_path).read_text(encoding="utf-8"))
        checks = record.get("checks")
        digest = hashlib.sha256(self.image_path.read_bytes()).hexdigest()
        if (record.get("schema_version") != "1" or record.get("status") != "PASS"
                or record.get("platform") != "apptainer" or record.get("image_sha256") != digest
                or not isinstance(checks, dict) or not REQUIRED_CHECKS <= {k for k, v in checks.items() if v is True}
                or not isinstance(record.get("verification_id"), str) or not record["verification_id"].strip()):
            raise ValueError("Apptainer verification record does not bind all required checks to this image.")
        self.verification_id = record["verification_id"]
        self.apptainer_bin, self.output_limit = apptainer_bin, output_limit

    def run_snapshot(self, request: BoundToolRequest, files: Mapping[str, bytes]) -> ToolResult:
        request = BoundToolRequest.model_validate(request)
        if request.tool_name not in {"code.run", "code.test"}:
            return self._error(request, "NOT_FOUND", "Snapshot runner only supports code.run and code.test.")
        started = time.monotonic()
        try:
            normalized = self._validate_files(files)
            timeout = request.arguments.get("timeout_s", 60)
            if type(timeout) is not int or not 1 <= timeout <= 120:
                raise ValueError("timeout_s must be an integer in 1..120")
            with tempfile.TemporaryDirectory(prefix="snapshot-", dir=self.runtime_root) as directory:
                root = Path(directory)
                inputs, work = root / "input", root / "work"
                inputs.mkdir(mode=0o700); work.mkdir(mode=0o700)
                for name, content in normalized.items():
                    target = inputs / name
                    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    target.write_bytes(content)
                    target.chmod(0o400)
                command = self._command(request, inputs, work)
                code, output, truncated, timed_out = self._execute(command, timeout)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return self._error(request, "TOOL_ERROR", str(exc), started)
        data = {"exit_code": code, "output": output}
        if request.tool_name == "code.test":
            counts = [int(value) for value in re.findall(r"(\d+)\s+(?:passed|failed|error|errors)", output)]
            tests_run = sum(counts)
            data.update(passed=code == 0 and tests_run > 0, tests_run=tests_run)
        if timed_out:
            return ToolResult(request_id=request.request_id, ok=False, data=data, truncated=truncated,
                              error=ErrorInfo(code="TIMEOUT", message="Snapshot execution exceeded its time budget."),
                              elapsed_ms=(time.monotonic() - started) * 1000)
        if code != 0 or (request.tool_name == "code.test" and not data["passed"]):
            return ToolResult(request_id=request.request_id, ok=False, data=data, truncated=truncated,
                              error=ErrorInfo(code="TOOL_ERROR", message="Snapshot execution failed."),
                              elapsed_ms=(time.monotonic() - started) * 1000)
        return ToolResult(request_id=request.request_id, ok=True, data=data, truncated=truncated,
                          elapsed_ms=(time.monotonic() - started) * 1000)

    def _command(self, request: BoundToolRequest, inputs: Path, work: Path) -> list[str]:
        common = [
            self.apptainer_bin, "exec", "--containall", "--cleanenv",
            "--no-mount", "home,cwd,hostfs,bind-paths", "--net", "--network", "none",
            "--bind", f"{inputs}:/input:ro", "--bind", f"{work}:/work:rw", "--pwd", "/work",
            "--env", "PYTHONIOENCODING=utf-8,PYTHONDONTWRITEBYTECODE=1,PYTEST_DISABLE_PLUGIN_AUTOLOAD=1",
            str(self.image_path),
        ]
        if request.tool_name == "code.run":
            entry = self._relative(request.arguments["entry"])
            return [*common, "python", "-I", f"/input/{entry}"]
        return [*common, "python", "-I", "-m", "pytest", "-q", "-p", "no:cacheprovider", "/input"]

    def _execute(self, command: list[str], timeout: int) -> tuple[int, str, bool, bool]:
        env = {"PATH": os.environ.get("PATH", os.defpath),
               "APPTAINER_CACHEDIR": str(self.runtime_root / "apptainer-cache")}
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   env=env, start_new_session=True)
        chunks, size, truncated = [], 0, False

        def drain() -> None:
            nonlocal size, truncated
            while True:
                block = process.stdout.read(8192)
                if not block:
                    return
                remaining = self.output_limit - size
                if remaining > 0:
                    chunks.append(block[:remaining]); size += min(len(block), remaining)
                if len(block) > remaining:
                    truncated = True

        reader = threading.Thread(target=drain, daemon=True); reader.start()
        timed_out = False
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        reader.join(timeout=5)
        return process.returncode, b"".join(chunks).decode("utf-8", errors="replace"), truncated, timed_out

    @classmethod
    def _validate_files(cls, files: Mapping[str, bytes]) -> Mapping[str, bytes]:
        if not isinstance(files, (dict, MappingProxyType)) or not 1 <= len(files) <= 64:
            raise ValueError("Snapshot requires 1 to 64 files.")
        normalized = {}
        total = 0
        for name, content in files.items():
            relative = cls._relative(name)
            if not isinstance(content, bytes):
                raise TypeError("Snapshot contents must be bytes.")
            total += len(content)
            if total > 16 * 1024 * 1024:
                raise ValueError("Snapshot exceeds 16 MiB.")
            normalized[relative] = content
        return MappingProxyType(normalized)

    @staticmethod
    def _relative(value: str) -> str:
        path = PurePosixPath(value)
        if (not isinstance(value, str) or not value or "\\" in value or "\x00" in value or path.is_absolute()
                or ".." in path.parts or ".git" in path.parts or any(part.startswith(".env") for part in path.parts)
                or str(path) != value):
            raise ValueError("Snapshot paths must be normalized, relative and secret-free.")
        return value

    @staticmethod
    def _error(request: BoundToolRequest, code: str, message: str, started: float | None = None) -> ToolResult:
        return ToolResult(request_id=request.request_id, ok=False, error=ErrorInfo(code=code, message=message),
                          elapsed_ms=0 if started is None else (time.monotonic() - started) * 1000)
