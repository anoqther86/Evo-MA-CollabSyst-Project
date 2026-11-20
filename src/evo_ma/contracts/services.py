"""Dependency-injection interfaces; only JSON model envelopes cross workers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Protocol, runtime_checkable

from .models import (
    AgentContext, AgentReply, ArtifactRef, BoundToolRequest, Budget,
    ExperienceProposal, JsonObject, MemoryEntry, ModelResult, RoleExecutionRequest,
    RoleExecutionResult, RoleId, TaskInput, ToolResult,
)


@runtime_checkable
class ModelClient(Protocol):
    def generate_json(self, messages: list[JsonObject], schema: JsonObject, budget: Budget) -> ModelResult: ...


@runtime_checkable
class BoundMemoryStore(Protocol):
    def retrieve(self, query: str, limit: int = 5) -> list[MemoryEntry]: ...

    def add_verified(self, proposal: ExperienceProposal) -> MemoryEntry: ...


@runtime_checkable
class SandboxBackend(Protocol):
    def run_role(self, request: RoleExecutionRequest) -> RoleExecutionResult: ...

    def run_code(self, request: BoundToolRequest) -> ToolResult: ...

    def cancel(self, execution_id: str) -> bool: ...


@runtime_checkable
class ArtifactStore(Protocol):
    def export(self, paths: list[str]) -> ArtifactRef: ...

    def grant(self, ref: ArtifactRef, recipient: RoleId) -> None: ...

    def materialize(self, ref: ArtifactRef) -> dict[str, str]: ...


@runtime_checkable
class ToolGateway(Protocol):
    def execute(self, request: BoundToolRequest) -> ToolResult: ...


@runtime_checkable
class Evaluator(Protocol):
    def evaluate(self, case: JsonObject, final_artifacts: list[ArtifactRef], run_record: JsonObject) -> JsonObject: ...


def _discard_log(event: str, data: JsonObject) -> None:
    """Default sink used by isolated unit fixtures; real workers inject a logger."""


@dataclass
class AgentServices:
    """Trusted worker-local services, never part of a serialized request.

    A role sees a model client, already-filtered memory and a tool catalogue.
    It requests execution through AgentReply(kind='tool'), not a direct runner.
    """

    model: ModelClient
    memories: list[MemoryEntry] = field(default_factory=list)
    tool_catalog: list[str] = field(default_factory=list)
    log: Callable[[str, JsonObject], None] = _discard_log


@runtime_checkable
class Agent(Protocol):
    def step(self, task: TaskInput, context: AgentContext, services: AgentServices) -> AgentReply: ...
