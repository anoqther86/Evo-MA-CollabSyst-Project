"""Version 1 JSON contracts shared by the control plane and role workers."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, SerializerFunctionWrapHandler, field_validator, model_serializer, model_validator

RoleId = Literal["coordinator", "researcher", "coder", "reviewer"]
ROLES: tuple[RoleId, ...] = ("coordinator", "researcher", "coder", "reviewer")
TaskKind = Literal["goal", "work", "review"]
TaskStatus = Literal[
    "OFFERED", "READY", "WAITING_DEPENDENCY", "RUNNING", "WAITING_TOOL",
    "WAITING_CHILD", "WAITING_HUMAN", "WAITING_REVIEW", "WAITING_REVISION",
    "DONE", "FAILED", "TIMED_OUT", "CANCELLED", "BLOCKED",
]
TERMINAL_STATUSES = frozenset({"DONE", "FAILED", "TIMED_OUT", "CANCELLED", "BLOCKED"})
ErrorCode = Literal[
    "INVALID_REPLY", "PERMISSION_DENIED", "NOT_FOUND", "VERSION_CONFLICT",
    "DEPENDENCY_FAILED", "BUDGET_EXCEEDED", "MODEL_ERROR", "TOOL_ERROR",
    "TIMEOUT", "SANDBOX_UNAVAILABLE", "PUBLICATION_UNKNOWN",
]
ActionKind = Literal["plan", "accept", "decline", "tool", "delegate", "ask_human", "submit", "fail"]
Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")]
Text = Annotated[str, Field(min_length=1)]
Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
JsonObject = dict[str, JsonValue]


def canonical_json(value: Any) -> str:
    """Canonical finite JSON used for hashes and bounded state, never pickle."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, validate_assignment=True, revalidate_instances="always")


class Budget(Contract):
    steps_remaining: int = Field(default=20, ge=0)
    remaining_seconds: float = Field(default=1200.0, ge=0, allow_inf_nan=False)


class ArtifactRef(Contract):
    artifact_id: Identifier
    version: int = Field(ge=1)
    sha256: Hash
    media_type: Text


class TaskInput(Contract):
    schema_version: Literal["1"] = "1"
    run_id: Identifier
    task_id: Identifier
    parent_task_id: Identifier | None = None
    assigned_agent: RoleId
    scope_id: Identifier
    task_kind: TaskKind = "work"
    goal: Text
    inputs: list[ArtifactRef] = Field(default_factory=list)
    acceptance: list[Text] = Field(default_factory=list)


class Message(Contract):
    message_id: Identifier
    scope_id: Identifier
    sender: Literal["human", "system", "coordinator", "researcher", "coder", "reviewer"]
    content: Text


class Observation(Contract):
    request_id: Identifier
    type: Literal["tool", "child", "human", "review", "invitation", "error", "dependency", "approval"]
    status: Literal["ok", "success", "error", "declined", "approved", "denied", "timeout", "pending", "invalid"]
    payload: JsonObject = Field(default_factory=dict)
    evidence_event_ids: list[Identifier] = Field(default_factory=list)

    @field_validator("payload")
    @classmethod
    def finite_json(cls, value: JsonObject) -> JsonObject:
        canonical_json(value)
        return value


class MemoryEntry(Contract):
    memory_id: Identifier
    owner_agent: RoleId
    scope_id: Identifier
    trigger: Text
    lesson: Text
    avoid: str = ""
    source_task_id: Identifier
    evidence_event_ids: list[Identifier]
    status: Literal["verified", "disabled"] = "verified"
    created_at: str | None = None
    applicability: str = ""
    source_artifacts: list[ArtifactRef] = Field(default_factory=list)


class ExperienceProposal(Contract):
    trigger: Text
    lesson: Text
    avoid: str = ""
    evidence_event_ids: list[Identifier] = Field(min_length=1)


def validate_resume(value: JsonObject) -> JsonObject:
    if len(canonical_json(value).encode("utf-8")) > 8192:
        raise ValueError("resume_state exceeds the 8192-byte limit")
    return value


class AgentContext(Contract):
    # Roster and actor instructions come only from trusted session initialization.
    scenario: JsonObject = Field(default_factory=dict)
    phase: Literal["offer", "work"] = "work"
    messages: list[Message] = Field(default_factory=list)
    observations: list[Observation] = Field(default_factory=list)
    memories: list[MemoryEntry] = Field(default_factory=list)
    resume_state: JsonObject = Field(default_factory=dict)
    remaining_budget: Budget = Field(default_factory=Budget)

    _resume_limit = field_validator("resume_state")(validate_resume)

    @model_serializer(mode="wrap")
    def _serialize_context(self, handler: SerializerFunctionWrapHandler):
        # v1 archives predate team metadata. Keep their exact wire shape when
        # there is no roster, while preserving a real scenario in every packet.
        packet = handler(self)
        if not self.scenario:
            packet.pop("scenario", None)
        return packet


class ErrorInfo(Contract):
    code: ErrorCode
    message: Text
    recoverable: bool = False


class ToolResult(Contract):
    request_id: Identifier
    ok: bool
    data: JsonObject = Field(default_factory=dict)
    error: ErrorInfo | None = None
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    elapsed_ms: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    truncated: bool = False

    @model_validator(mode="after")
    def consistent_result(self) -> ToolResult:
        if self.ok == (self.error is not None):
            raise ValueError("ok=True requires no error; ok=False requires an error")
        canonical_json(self.data)
        return self


class TaskSelector(Contract):
    local_key: Identifier | None = None
    task_id: Identifier | None = None

    @model_validator(mode="after")
    def one_selector(self) -> TaskSelector:
        if (self.local_key is None) == (self.task_id is None):
            raise ValueError("exactly one of local_key or task_id is required")
        return self


class WorkOrder(Contract):
    """Temporary duties and supplemental tools for one child assignment."""
    capability: Literal["primary", "author", "assess"] = "primary"
    extra_tools: list[Identifier] = Field(default_factory=list, max_length=12)

    @field_validator("extra_tools")
    @classmethod
    def distinct_tools(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("Duplicate work-order tool")
        return value


class Commission(Contract):
    work_order: WorkOrder | None = None

    @model_serializer(mode="wrap")
    def omit_absent_order(self, handler: SerializerFunctionWrapHandler):
        result = handler(self)
        if self.work_order is None:
            result.pop("work_order", None)
        return result


class PlanItem(Commission):
    local_key: Identifier
    proposed_agent: RoleId
    goal: Text
    input_refs: list[ArtifactRef] = Field(default_factory=list)
    acceptance: list[Text] = Field(default_factory=list)
    depends_on: list[TaskSelector] = Field(default_factory=list)


class PlanUpdate(Commission):
    task_id: Identifier
    proposed_agent: RoleId | None = None
    goal: Text | None = None
    input_refs: list[ArtifactRef] | None = None
    acceptance: list[Text] | None = None
    depends_on: list[TaskSelector] | None = None

    @model_validator(mode="after")
    def some_update(self) -> PlanUpdate:
        if not any(getattr(self, name) is not None for name in ("proposed_agent", "goal", "input_refs", "acceptance", "depends_on", "work_order")):
            raise ValueError("a plan update must change at least one field")
        return self


class CustomerProduct(Contract):
    requested_item: str = Field(min_length=1, max_length=180)
    filename: str = Field(min_length=1, max_length=240)
    owner: RoleId
    sources: list[str] = Field(default_factory=list, max_length=24)
    use_check: str = Field(default="", max_length=550, description="Who uses this product, how, and what observable outcome demonstrates success.")


class PlanPayload(Contract):
    items: list[PlanItem]
    updates: list[PlanUpdate]
    wait_for: list[TaskSelector]
    customer_products: list[CustomerProduct] | None = Field(default=None, max_length=48)

    @model_serializer(mode="wrap")
    def omit_unset_products(self, handler: SerializerFunctionWrapHandler):
        result = handler(self)
        if self.customer_products is None:
            result.pop("customer_products", None)
        return result

    @model_validator(mode="after")
    def distinct_items(self) -> PlanPayload:
        keys = [item.local_key for item in self.items]
        if len(set(keys)) != len(keys):
            raise ValueError("plan local_key values must be unique")
        ids = [update.task_id for update in self.updates]
        if len(set(ids)) != len(ids):
            raise ValueError("plan updates must target distinct tasks")
        return self


class AcceptPayload(Contract):
    reason: str | None = None


class DeclinePayload(Contract):
    reason: Text
    counterproposal: JsonObject | None = None

    @field_validator("counterproposal")
    @classmethod
    def finite_proposal(cls, value: JsonObject | None) -> JsonObject | None:
        canonical_json(value)
        return value


class ToolPayload(Contract):
    tool_name: Identifier
    arguments: JsonObject

    @field_validator("arguments")
    @classmethod
    def finite_arguments(cls, value: JsonObject) -> JsonObject:
        canonical_json(value)
        return value


class DelegatePayload(Commission):
    target_agent: RoleId
    goal: Text
    input_refs: list[ArtifactRef] = Field(default_factory=list)
    acceptance: list[Text] = Field(default_factory=list)
    reason: Text
    existing_child_task_id: Identifier | None = None


class AskHumanPayload(Contract):
    question_type: Literal["clarification", "approval"]
    question: Text
    options: list[Text]
    action_ref: Identifier | None = None

    @model_validator(mode="after")
    def approval_reference(self) -> AskHumanPayload:
        if (self.question_type == "approval") != (self.action_ref is not None):
            raise ValueError("only approval questions require an action_ref")
        return self


class ReviewIssue(Contract):
    criterion: Text
    location: Text
    expected: Text
    observed: Text
    severity: Literal["info", "warning", "error", "blocking"]
    evidence_event_ids: list[Identifier]


class SubmitPayload(Contract):
    result_type: Literal["answer", "research", "code", "review"]
    summary: Text
    artifact_refs: list[ArtifactRef]
    evidence_event_ids: list[Identifier]
    verdict: Literal["pass", "changes_requested", "blocked"] | None = None
    reviewed_artifacts: list[ArtifactRef] | None = None
    issues: list[ReviewIssue] | None = None

    @model_validator(mode="after")
    def review_fields(self) -> SubmitPayload:
        review_fields = (self.verdict, self.reviewed_artifacts, self.issues)
        if self.result_type == "review":
            if any(value is None for value in review_fields):
                raise ValueError("review requires verdict, reviewed_artifacts and issues")
            if self.verdict == "pass" and not self.reviewed_artifacts:
                raise ValueError("a passing review must name the reviewed artifact version")
            if self.verdict == "pass" and any(issue.severity in {"error", "blocking"} for issue in self.issues or []):
                raise ValueError("a passing review cannot contain blocking issues")
            if self.verdict == "changes_requested" and not self.issues:
                raise ValueError("changes_requested requires actionable issues")
        elif any(value is not None for value in review_fields):
            raise ValueError("review fields are only allowed with result_type=review")
        return self


class FailPayload(Contract):
    error_code: ErrorCode
    message: Text
    recoverable: bool


PAYLOAD_TYPES: dict[str, type[Contract]] = {
    "plan": PlanPayload, "accept": AcceptPayload, "decline": DeclinePayload,
    "tool": ToolPayload, "delegate": DelegatePayload, "ask_human": AskHumanPayload,
    "submit": SubmitPayload, "fail": FailPayload,
}
Payload = PlanPayload | AcceptPayload | DeclinePayload | ToolPayload | DelegatePayload | AskHumanPayload | SubmitPayload | FailPayload


class AgentReply(Contract):
    schema_version: Literal["1"] = "1"
    task_id: Identifier
    kind: ActionKind
    payload: Payload
    resume_state: JsonObject = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def parse_payload(cls, value: Any) -> Any:
        if isinstance(value, dict):
            kind = value.get("kind")
            expected = PAYLOAD_TYPES.get(kind) if isinstance(kind, str) else None
            if expected is not None and "payload" in value:
                payload = value["payload"]
                if isinstance(payload, BaseModel) and not isinstance(payload, expected):
                    raise ValueError("payload does not match action kind")
                value = {**value, "payload": expected.model_validate(payload)}
        return value

    @model_validator(mode="after")
    def matching_payload(self) -> AgentReply:
        if not isinstance(self.payload, PAYLOAD_TYPES[self.kind]):
            raise ValueError("payload does not match action kind")
        return self

    _resume_limit = field_validator("resume_state")(validate_resume)


def validate_reply(reply: AgentReply | dict[str, Any], task: TaskInput, context: AgentContext) -> AgentReply:
    """Validate role/phase binding; state-dependent grants remain controller-owned."""
    result = AgentReply.model_validate(reply)
    if result.task_id != task.task_id:
        raise ValueError("reply task_id does not match the bound task")
    if context.phase == "offer" and result.kind not in {"accept", "decline"}:
        raise ValueError("offer phase only allows accept or decline")
    if context.phase == "work" and result.kind in {"accept", "decline"}:
        raise ValueError("accept and decline are only allowed in offer phase")
    if result.kind == "plan" and task.assigned_agent != "coordinator":
        raise ValueError("only coordinator can issue plan")
    if result.kind == "delegate" and isinstance(result.payload, DelegatePayload) and result.payload.target_agent == task.assigned_agent:
        raise ValueError("self delegation is forbidden")
    if result.kind == "submit" and isinstance(result.payload, SubmitPayload):
        if result.payload.result_type == "review" and (task.assigned_agent != "reviewer" or task.task_kind != "review"):
            raise ValueError("review submissions require a reviewer review task")
        if task.task_kind == "review" and result.payload.result_type != "review":
            raise ValueError("review tasks must submit a review result")
    if any(message.scope_id != task.scope_id for message in context.messages):
        raise ValueError("context contains a message from a different scope")
    if any(memory.scope_id != task.scope_id or memory.owner_agent != task.assigned_agent for memory in context.memories):
        raise ValueError("context contains memory outside the bound identity/scope")
    return result


class ModelUsage(Contract):
    calls: int = Field(default=0, ge=0)
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class ModelResult(Contract):
    # A recognizable reason on the existing error wire format lets a worker change
    # its next request without treating other budget denials as output truncation.
    OUTPUT_LIMIT_MESSAGE: ClassVar[str] = "The provider stopped generation at the output token limit."
    ok: bool
    content: JsonObject | None = None
    error: ErrorInfo | None = None
    usage: ModelUsage = Field(default_factory=ModelUsage)
    provider: Literal["mock", "deepseek", "hkgai"] = "mock"
    model: Text = "mock"
    elapsed_ms: float = Field(default=0.0, ge=0, allow_inf_nan=False)

    @property
    def output_truncated(self) -> bool:
        return bool(self.error and self.error.code == "BUDGET_EXCEEDED" and self.error.recoverable
                    and self.error.message == self.OUTPUT_LIMIT_MESSAGE)

    @model_validator(mode="after")
    def consistent_result(self) -> ModelResult:
        if self.ok:
            if self.content is None or self.error is not None:
                raise ValueError("a successful model result requires content and no error")
        elif self.error is None or self.content is not None:
            raise ValueError("a failed model result requires an error and no content")
        canonical_json(self.content)
        return self


class BoundToolRequest(Contract):
    request_id: Identifier
    run_id: Identifier
    task_id: Identifier
    caller: RoleId
    scope_id: Identifier
    tool_name: Identifier
    arguments: JsonObject = Field(default_factory=dict)
    action_ref: Identifier | None = None

    @field_validator("arguments")
    @classmethod
    def finite_arguments(cls, value: JsonObject) -> JsonObject:
        canonical_json(value)
        return value


class RoleExecutionRequest(Contract):
    schema_version: Literal["1"] = "1"
    execution_id: Identifier
    task: TaskInput
    context: AgentContext
    step_seq: int = Field(default=0, ge=0)
    revision: int = Field(default=0, ge=0)
    mode: Literal["mock", "real"] = "mock"


class RoleExecutionResult(Contract):
    execution_id: Identifier
    implementation: Identifier | None = None
    ok: bool
    reply: AgentReply | None = None
    error: ErrorInfo | None = None
    usage: ModelUsage = Field(default_factory=ModelUsage)
    elapsed_ms: float = Field(default=0.0, ge=0, allow_inf_nan=False)
    mode: Literal["mock", "real"] = "mock"

    @model_validator(mode="after")
    def consistent_result(self) -> RoleExecutionResult:
        if self.ok:
            if self.reply is None or self.error is not None:
                raise ValueError("a successful role result requires reply and no error")
        elif self.error is None or self.reply is not None:
            raise ValueError("a failed role result requires an error and no reply")
        return self


class PreparedAction(Contract):
    """Controller-created immutable-content approval record; status lives in state."""

    action_ref: Identifier
    kind: Literal["share", "publish"]
    run_id: Identifier
    task_id: Identifier
    scope_id: Identifier
    recipient: RoleId | None = None
    message_excerpts: list[Message] = Field(default_factory=list)
    artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    purpose: Text
    details: JsonObject = Field(default_factory=dict)
    action_hash: str = ""

    @model_validator(mode="after")
    def bind_contents(self) -> PreparedAction:
        if self.kind == "share" and self.recipient is None:
            raise ValueError("a share action requires a recipient")
        if any(message.scope_id != self.scope_id for message in self.message_excerpts):
            raise ValueError("shared excerpts must originate in the action scope")
        expected = action_digest(self)
        if self.action_hash and self.action_hash != expected:
            raise ValueError("action_hash does not match prepared contents")
        object.__setattr__(self, "action_hash", expected)
        return self


def action_digest(action: PreparedAction | dict[str, Any]) -> str:
    payload = action.model_dump(mode="json", exclude={"action_hash"}) if isinstance(action, PreparedAction) else {key: value for key, value in action.items() if key != "action_hash"}
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


class HumanReply(Contract):
    provenance: Literal["human", "proxy-rehearsal"] = "human"
    reply_id: Identifier
    run_id: Identifier
    request_id: Identifier
    scope_id: Identifier
    answer: Text | None = None
    decision: Literal["approve", "deny"] | None = None
    action_hash: Hash | None = None

    @model_validator(mode="after")
    def one_response(self) -> HumanReply:
        if (self.answer is None) == (self.decision is None):
            raise ValueError("exactly one of answer or decision is required")
        if self.decision == "approve" and self.action_hash is None:
            raise ValueError("approval must bind an action_hash")
        if self.answer is not None and self.action_hash is not None:
            raise ValueError("clarification replies cannot carry an action_hash")
        return self
