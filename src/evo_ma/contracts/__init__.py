"""Public v1 imports. Maintain this module centrally; do not copy its types."""

from .models import (
    ROLES, TERMINAL_STATUSES, PAYLOAD_TYPES, AcceptPayload, ActionKind, AgentContext,
    AgentReply, ArtifactRef, AskHumanPayload, BoundToolRequest, Budget, Contract,
    DeclinePayload, DelegatePayload, ErrorCode, ErrorInfo, ExperienceProposal,
    FailPayload, Hash, HumanReply, Identifier, JsonObject, MemoryEntry, Message,
    ModelResult, ModelUsage, Observation, Payload, PlanItem, PlanPayload,
    PlanUpdate, PreparedAction, ReviewIssue, RoleExecutionRequest,
    RoleExecutionResult, RoleId, SubmitPayload, TaskInput, TaskKind, TaskSelector,
    TaskStatus, Text, ToolPayload, ToolResult, action_digest, canonical_json,
    validate_reply,
)
from .services import (
    Agent, AgentServices, ArtifactStore, BoundMemoryStore, Evaluator, ModelClient,
    SandboxBackend, ToolGateway,
)

__all__ = [
    "ROLES", "TERMINAL_STATUSES", "PAYLOAD_TYPES", "AcceptPayload", "ActionKind",
    "Agent", "AgentContext", "AgentReply", "AgentServices", "ArtifactRef", "ArtifactStore",
    "AskHumanPayload", "BoundMemoryStore", "BoundToolRequest", "Budget", "Contract",
    "DeclinePayload", "DelegatePayload", "ErrorCode", "ErrorInfo", "Evaluator",
    "ExperienceProposal", "FailPayload", "Hash", "HumanReply", "Identifier", "JsonObject",
    "MemoryEntry", "Message", "ModelClient", "ModelResult", "ModelUsage", "Observation",
    "Payload", "PlanItem", "PlanPayload", "PlanUpdate", "PreparedAction", "ReviewIssue",
    "RoleExecutionRequest", "RoleExecutionResult", "RoleId", "SandboxBackend", "SubmitPayload",
    "TaskInput", "TaskKind", "TaskSelector", "TaskStatus", "Text", "ToolGateway",
    "ToolPayload", "ToolResult", "action_digest", "canonical_json", "validate_reply", "schemas",
]


def schemas() -> dict[str, dict]:
    """Generate current JSON schemas without maintaining a second copied protocol."""
    classes = (
        TaskInput, AgentContext, AgentReply, ArtifactRef, Observation, ToolResult,
        MemoryEntry, ExperienceProposal, Budget, Message, ModelUsage, ModelResult,
        BoundToolRequest, RoleExecutionRequest, RoleExecutionResult, PreparedAction,
        HumanReply,
    )
    return {model.__name__: model.model_json_schema() for model in classes}
