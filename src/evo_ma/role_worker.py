"""Fixed worker entry points for mock and isolated team roles.

Invoke the installed package with ``python -I -m evo_ma.role_worker``. The
request cannot name import paths, commands, model endpoints or credentials.
Pass --team-role to run a real installed role with a controller-owned model broker.
"""

from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
from typing import Any

from evo_ma.contracts import ROLES, ErrorInfo, RoleExecutionRequest, RoleExecutionResult
from evo_ma.runtime.fakes import FakeSandboxBackend
from evo_ma.runtime.registry import default_registry

MAX_INPUT_BYTES = 1024 * 1024


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key.")
        result[key] = value
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one fixed role step using JSON over stdin/stdout.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--team-role", choices=ROLES, help="Installed team role with a JSONL model broker")
    mode.add_argument("--mock-replies", type=Path, help="Trusted startup fixture: list for this role, or role-to-list mapping.")
    args = parser.parse_args(argv)
    if args.team_role:
        from evo_ma.integration.role_stdio import run_worker
        return run_worker(args.team_role, sys.stdin.buffer, sys.stdout.buffer)
    execution_id = "invalid-request"
    try:
        encoded = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        if len(encoded) > MAX_INPUT_BYTES:
            raise ValueError("Worker request exceeds size limit.")
        raw = json.loads(encoded, object_pairs_hook=_unique_object)
        request = RoleExecutionRequest.model_validate(raw)
        execution_id = request.execution_id
        scripts = None
        if args.mock_replies:
            with args.mock_replies.open("rb") as handle:
                encoded_script = handle.read(MAX_INPUT_BYTES + 1)
            if len(encoded_script) > MAX_INPUT_BYTES:
                raise ValueError("Worker fixture exceeds size limit.")
            fixture = json.loads(encoded_script, object_pairs_hook=_unique_object)
            scripts = {request.task.assigned_agent: fixture} if isinstance(fixture, list) else fixture
            if not isinstance(scripts, dict):
                raise ValueError("Worker fixture must be an object or an array.")
        with redirect_stdout(sys.stderr):
            result = FakeSandboxBackend(default_registry(scripts)).run_role(request)
        code = 0 if result.ok else 3
    except Exception:
        # Never emit request/validation repr: it could include private task data.
        print("Invalid worker request or startup fixture.", file=sys.stderr)
        result = RoleExecutionResult(
            execution_id=execution_id,
            ok=False,
            error=ErrorInfo(code="INVALID_REPLY", message="Worker request or startup fixture failed validation."),
        )
        code = 2
    print(result.model_dump_json())
    return code


if __name__ == "__main__":
    raise SystemExit(main())
