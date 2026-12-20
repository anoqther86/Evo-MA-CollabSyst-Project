"""In-memory development substitutes, never proof of real tools or isolation."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import PurePosixPath
import signal
import threading
import time
from typing import Any, Callable, Iterable, Mapping

from evo_ma.contracts import (
    AgentServices,
    ArtifactRef,
    BoundToolRequest,
    ErrorInfo,
    ExperienceProposal,
    MemoryEntry,
    ModelUsage,
    RoleExecutionRequest,
    RoleExecutionResult,
    ToolResult,
    validate_reply,
)
from evo_ma.providers import MockModelClient
from evo_ma.runtime.registry import AgentRegistry, ROLES, default_registry


def _digest(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


class _RoleStepTimeout(BaseException):
    """Kept separate from normal role exceptions so broad handlers do not hide it."""


class _TimerUnavailable(RuntimeError):
    pass


class _RoleDeadline:
    """Bound trusted in-process mock code; this is not OS sandbox isolation."""

    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.previous_handler = None
        self.timer_enabled = False

    @staticmethod
    def _expire(signum, frame):
        raise _RoleStepTimeout()

    def __enter__(self):
        if threading.current_thread() is not threading.main_thread() or not hasattr(signal, "setitimer"):
            # Windows has no process-wide interval timer.  The mock backend
            # measures the elapsed step at return instead; real execution must
            # still use the external sandbox's hard process limit.
            return self
        if any(signal.getitimer(signal.ITIMER_REAL)):
            raise _TimerUnavailable("An existing process timer prevents bounded mock execution.")
        self.previous_handler = signal.getsignal(signal.SIGALRM)
        signal.signal(signal.SIGALRM, self._expire)
        signal.setitimer(signal.ITIMER_REAL, self.seconds)
        self.timer_enabled = True
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if self.timer_enabled:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, self.previous_handler)
        return False


def _usage(services: AgentServices | None) -> ModelUsage:
    if services is None:
        return ModelUsage()
    return ModelUsage.model_validate(getattr(services.model, "usage", ModelUsage()))


class FakeToolGateway:
    """Static tool responses and safe echo; no shell, HTTP, Git or file access."""

    def __init__(self, results: Mapping[str, ToolResult | dict[str, Any]] | None = None) -> None:
        self.results = deepcopy(dict(results or {}))
        self.calls: list[BoundToolRequest] = []
        self._receipts: dict[str, tuple[str, ToolResult]] = {}

    @property
    def catalog(self) -> list[str]:
        return sorted({"mock.echo", "mock.fail", *self.results})

    def execute(self, bound_request: BoundToolRequest) -> ToolResult:
        request = BoundToolRequest.model_validate(bound_request)
        signature = _digest(request.model_dump(mode="json"))
        if request.request_id in self._receipts:
            previous_signature, result = self._receipts[request.request_id]
            if signature != previous_signature:
                return ToolResult(
                    request_id=request.request_id,
                    ok=False,
                    error=ErrorInfo(code="VERSION_CONFLICT", message="Request ID reused for different tool input."),
                    data={"mode": "mock"},
                )
            return result.model_copy(deep=True)
        self.calls.append(request.model_copy(deep=True))
        if request.tool_name in {"code.run", "code.test"}:
            result = ToolResult(
                request_id=request.request_id,
                ok=False,
                error=ErrorInfo(code="SANDBOX_UNAVAILABLE", message="Fake tools never execute generated code."),
                data={"mode": "mock"},
            )
        elif request.tool_name in self.results:
            template = self.results[request.tool_name]
            raw = template.model_dump(mode="json") if isinstance(template, ToolResult) else deepcopy(template)
            raw["request_id"] = request.request_id
            raw.setdefault("ok", raw.get("error") is None)
            raw.setdefault("data", {})
            raw["data"]["mode"] = "mock"
            result = ToolResult.model_validate(raw)
        elif request.tool_name == "mock.echo":
            result = ToolResult(
                request_id=request.request_id,
                ok=True,
                data={"mode": "mock", "arguments": deepcopy(request.arguments)},
            )
        else:
            code = "TOOL_ERROR" if request.tool_name == "mock.fail" else "NOT_FOUND"
            result = ToolResult(
                request_id=request.request_id,
                ok=False,
                error=ErrorInfo(code=code, message="Mock tool failed." if code == "TOOL_ERROR" else "Tool is not registered."),
                data={"mode": "mock"},
            )
        self._receipts[request.request_id] = (signature, result.model_copy(deep=True))
        return result


class FakeSandboxBackend:
    """Call fixed trusted role code in-process; code execution is unavailable.

    This is deliberately not an isolation boundary. Real C adapters must replace
    it before the platform claims per-agent execution isolation.
    """

    def __init__(
        self,
        registry: AgentRegistry | None = None,
        services_factory: Callable[[RoleExecutionRequest], AgentServices] | None = None,
    ) -> None:
        self.registry = registry or default_registry()
        self.services_factory = services_factory
        self.cancelled: set[str] = set()

    def run_role(self, request: RoleExecutionRequest) -> RoleExecutionResult:
        request = RoleExecutionRequest.model_validate(request)
        started = time.monotonic()
        if request.mode != "mock":
            return RoleExecutionResult(
                execution_id=request.execution_id,
                ok=False,
                error=ErrorInfo(code="SANDBOX_UNAVAILABLE", message="Fake sandbox only accepts mode=mock."),
            )
        if request.execution_id in self.cancelled:
            return RoleExecutionResult(
                execution_id=request.execution_id,
                ok=False,
                error=ErrorInfo(code="TIMEOUT", message="Mock execution has been cancelled."),
            )
        if any(message.scope_id != request.task.scope_id for message in request.context.messages) or any(
            memory.scope_id != request.task.scope_id or memory.owner_agent != request.task.assigned_agent
            for memory in request.context.memories
        ):
            return RoleExecutionResult(
                execution_id=request.execution_id,
                ok=False,
                error=ErrorInfo(code="PERMISSION_DENIED", message="Role context is outside the bound identity or scope."),
            )
        budget = request.context.remaining_budget
        if budget.steps_remaining <= 0 or budget.remaining_seconds <= 0:
            return RoleExecutionResult(
                execution_id=request.execution_id,
                ok=False,
                error=ErrorInfo(code="BUDGET_EXCEEDED", message="Role execution budget exhausted."),
            )
        services = None
        try:
            with _RoleDeadline(min(budget.remaining_seconds, 60.0)):
                services = self.services_factory(request) if self.services_factory else AgentServices(
                    model=MockModelClient(),
                    memories=deepcopy(request.context.memories),
                    tool_catalog=["mock.echo", "mock.fail"],
                )
                agent = self.registry.resolve(request.task.assigned_agent)
                reply = agent.step(request.task, request.context, services)
                reply = validate_reply(reply, request.task, request.context)
            usage = _usage(services)
            elapsed_ms = (time.monotonic() - started) * 1000
            if elapsed_ms > min(budget.remaining_seconds, 60.0) * 1000:
                return RoleExecutionResult(
                    execution_id=request.execution_id,
                    ok=False,
                    error=ErrorInfo(code="TIMEOUT", message="Fixed mock role exceeded its step time budget."),
                    usage=usage,
                    elapsed_ms=elapsed_ms,
                )
            return RoleExecutionResult(
                execution_id=request.execution_id,
                ok=True,
                reply=reply,
                usage=usage,
                elapsed_ms=elapsed_ms,
            )
        except _RoleStepTimeout:
            return RoleExecutionResult(
                execution_id=request.execution_id,
                ok=False,
                error=ErrorInfo(code="TIMEOUT", message="Fixed mock role exceeded its step time budget."),
                usage=_usage(services),
                elapsed_ms=(time.monotonic() - started) * 1000,
            )
        except _TimerUnavailable as exc:
            return RoleExecutionResult(
                execution_id=request.execution_id,
                ok=False,
                error=ErrorInfo(code="SANDBOX_UNAVAILABLE", message=str(exc)),
                elapsed_ms=(time.monotonic() - started) * 1000,
            )
        except Exception:
            elapsed_ms = (time.monotonic() - started) * 1000
            if elapsed_ms > min(budget.remaining_seconds, 60.0) * 1000:
                return RoleExecutionResult(
                    execution_id=request.execution_id,
                    ok=False,
                    error=ErrorInfo(code="TIMEOUT", message="Fixed mock role exceeded its step time budget."),
                    usage=_usage(services),
                    elapsed_ms=elapsed_ms,
                )
            # Exceptions may contain task data. Do not copy their repr into logs.
            return RoleExecutionResult(
                execution_id=request.execution_id,
                ok=False,
                error=ErrorInfo(code="INVALID_REPLY", message="Fixed role failed or returned an invalid reply."),
                usage=_usage(services),
                elapsed_ms=elapsed_ms,
            )

    def run_code(self, request: BoundToolRequest) -> ToolResult:
        return ToolResult(
            request_id=request.request_id,
            ok=False,
            error=ErrorInfo(code="SANDBOX_UNAVAILABLE", message="FakeSandboxBackend never executes generated code."),
            data={"mode": "mock"},
        )

    def cancel(self, execution_id: str) -> bool:
        self.cancelled.add(execution_id)
        return True


class FakeBoundMemoryStore:
    """Small identity-bound substitute; no model reflection or disk database."""

    def __init__(
        self,
        owner_agent: str,
        scope_id: str,
        entries: Iterable[MemoryEntry] = (),
        *,
        source_task_id: str = "mock-task",
        evidence_event_ids: Iterable[str] = (),
    ) -> None:
        if owner_agent not in ROLES:
            raise ValueError("Unknown memory owner.")
        self.owner_agent = owner_agent
        self.scope_id = scope_id
        self.source_task_id = source_task_id
        self._visible_evidence = frozenset(evidence_event_ids)
        self._entries = [entry.model_copy(deep=True) for entry in entries]

    def retrieve(self, query: str, limit: int = 5) -> list[MemoryEntry]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise ValueError("Memory retrieval limit must be nonnegative.")
        words = query.casefold().split()
        visible = [entry for entry in self._entries if (
            entry.owner_agent == self.owner_agent
            and entry.scope_id == self.scope_id
            and entry.status == "verified"
        )]
        ranked = sorted(
            visible,
            key=lambda entry: (-sum(word in f"{entry.trigger} {entry.lesson} {entry.avoid}".casefold() for word in words), entry.memory_id),
        )
        return [entry.model_copy(deep=True) for entry in ranked[:limit]]

    def add_verified(self, proposal: ExperienceProposal) -> MemoryEntry:
        proposal = ExperienceProposal.model_validate(proposal)
        if not proposal.evidence_event_ids or not set(proposal.evidence_event_ids) <= self._visible_evidence:
            raise PermissionError("Experience evidence must exist in the bound visible evidence set.")
        content = {
            "owner_agent": self.owner_agent,
            "scope_id": self.scope_id,
            "source_task_id": self.source_task_id,
            **proposal.model_dump(mode="json"),
        }
        memory_id = "mock-memory-" + _digest(content)[:20]
        for existing in self._entries:
            if existing.memory_id == memory_id:
                return existing.model_copy(deep=True)
        entry = MemoryEntry(memory_id=memory_id, status="verified", **content)
        self._entries.append(entry)
        return entry.model_copy(deep=True)


class InMemoryStateStore:
    """Copy-on-read/write state substitute for isolated module development."""

    def __init__(self, initial: dict[str, Any] | None = None) -> None:
        self._state = deepcopy(initial)

    def load(self) -> dict[str, Any]:
        if self._state is None:
            raise FileNotFoundError("No in-memory state has been saved.")
        return deepcopy(self._state)

    def save(self, state: dict[str, Any]) -> None:
        json.dumps(state, allow_nan=False)
        self._state = deepcopy(state)


class FakeArtifactStore:
    """Frozen in-memory text manifests with explicit recipient grants.

    This tests handoff semantics only; no operating-system isolation is implied.
    Bound views are made by trusted test setup, never by the role itself.
    """

    def __init__(
        self,
        owner_agent: str,
        scope_id: str,
        files: Mapping[str, str] | None = None,
        *,
        records: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        if owner_agent not in ROLES:
            raise ValueError("Unknown artifact owner.")
        self.owner_agent = owner_agent
        self.scope_id = scope_id
        self.files = dict(files or {})
        self._records = records if records is not None else {}

    def bound_view(self, recipient: str) -> FakeArtifactStore:
        return FakeArtifactStore(recipient, self.scope_id, records=self._records)

    def export(self, paths: list[str]) -> ArtifactRef:
        if not paths:
            raise ValueError("An artifact needs at least one file.")
        snapshot: dict[str, str] = {}
        for path in paths:
            parsed = PurePosixPath(path)
            if not path or not parsed.parts or "\x00" in path or parsed.is_absolute() or ".." in parsed.parts or path != str(parsed):
                raise ValueError("Artifact paths must be normalized workspace-relative paths.")
            if parsed.name == ".env" or parsed.name.startswith(".env.") or ".git" in parsed.parts:
                raise PermissionError("Credentials and repository metadata cannot be exported.")
            snapshot[path] = self.files[path]
        content_hash = _digest(snapshot)
        artifact_id = "mock-artifact-" + _digest([self.owner_agent, self.scope_id, snapshot])[:20]
        ref = ArtifactRef(artifact_id=artifact_id, version=1, sha256=content_hash, media_type="application/json")
        if artifact_id not in self._records:
            self._records[artifact_id] = {
                "ref": ref.model_dump(mode="json"),
                "owner": self.owner_agent,
                "scope": self.scope_id,
                "recipients": [],
                "files": deepcopy(snapshot),
            }
        return ref

    def _record(self, ref: ArtifactRef) -> dict[str, Any]:
        record = self._records[ref.artifact_id]
        if record["ref"] != ref.model_dump(mode="json") or _digest(record["files"]) != ref.sha256:
            raise ValueError("Artifact version or content hash does not match.")
        if record["scope"] != self.scope_id:
            raise PermissionError("Artifact scope mismatch.")
        return record

    def grant(self, ref: ArtifactRef, recipient: str) -> None:
        if recipient not in ROLES:
            raise ValueError("Unknown artifact recipient.")
        record = self._record(ref)
        if record["owner"] != self.owner_agent:
            raise PermissionError("Only the bound owner can grant this artifact.")
        if recipient not in record["recipients"]:
            record["recipients"].append(recipient)

    def materialize(self, ref: ArtifactRef) -> dict[str, str]:
        record = self._record(ref)
        if self.owner_agent != record["owner"] and self.owner_agent not in record["recipients"]:
            raise PermissionError("Artifact has not been shared with this recipient.")
        return deepcopy(record["files"])
