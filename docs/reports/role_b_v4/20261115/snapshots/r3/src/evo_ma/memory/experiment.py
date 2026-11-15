"""Training-only immutable memory snapshots for controlled held-out comparisons.

The trusted controller supplies provenance and family labels. This module neither
reads evaluator data nor learns from held-out outcomes. It is not a private-text
classifier or a security boundary against a compromised controller/filesystem.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import os
from pathlib import Path
import re
from typing import Iterable, Literal
import unicodedata

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from evo_ma.contracts import AgentContext, ArtifactRef, Identifier, MemoryEntry, RoleId, TaskInput, canonical_json

MAX_SNAPSHOT_BYTES = 1024 * 1024
PRIVATE_MARKERS = ("privacy_canary", "expected_verdict", "private/checks", "private\\checks",
                   "checker_id", "hidden_answer", "gold_answer", "evaluator_private")


class TrainingTaskRecord(BaseModel):
    """Controller attestation from actual training reflection and visible evidence."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    task_id: Identifier
    family_id: Identifier
    owner_agent: RoleId
    scope_id: Identifier
    evidence_event_ids: list[Identifier] = Field(min_length=1)
    source_artifacts: list[ArtifactRef] = Field(default_factory=list)
    split: Literal["train"]
    source_kind: Literal["agent_reflection"]
    data_classification: Literal["public_training"]


class _SnapshotPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal["frozen-memory-1"]
    training_tasks: list[TrainingTaskRecord]
    heldout_families: list[Identifier]
    entries: list[MemoryEntry]


@dataclass(frozen=True)
class MemoryRetrieval:
    retrieval_id: str
    snapshot_sha256: str
    task_id: str
    family_id: str
    owner_agent: str
    scope_id: str
    condition: Literal["none", "frozen"]
    query_sha256: str
    retrieved_memory_ids: tuple[str, ...]

    def to_dict(self) -> dict:
        data = asdict(self)
        data["retrieved_memory_ids"] = list(self.retrieved_memory_ids)
        return data


@dataclass(frozen=True)
class MemoryProjection:
    memories: list[MemoryEntry]
    retrieval: MemoryRetrieval


def _family(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def _reject_private(value, forbidden_markers: Iterable[str]):
    markers = (*PRIVATE_MARKERS, *forbidden_markers)
    if any(not isinstance(marker, str) or not marker for marker in markers):
        raise ValueError("Forbidden markers must be nonempty strings.")
    def strings(item):
        if isinstance(item, str):
            yield item.casefold().replace("\\", "/")
        elif isinstance(item, dict):
            for key, child in item.items():
                yield from strings(key)
                yield from strings(child)
        elif isinstance(item, (tuple, list)):
            for child in item:
                yield from strings(child)
    if any(marker.casefold().replace("\\", "/") in text for text in strings(value) for marker in markers):
        raise PermissionError("Evaluator/private data is not eligible for experiment memory.")


def _validate(payload: _SnapshotPayload, forbidden_markers: Iterable[str] = ()):
    _reject_private(payload.model_dump(mode="json"), forbidden_markers)
    tasks = {task.task_id: task for task in payload.training_tasks}
    if len(tasks) != len(payload.training_tasks):
        raise ValueError("Duplicate training task identifiers.")
    training = {_family(task.family_id) for task in payload.training_tasks}
    heldout = {_family(family) for family in payload.heldout_families}
    if not heldout or len(heldout) != len(payload.heldout_families) or training & heldout:
        raise ValueError("Train/heldout families must be distinct, nonempty and disjoint.")
    if len({entry.memory_id for entry in payload.entries}) != len(payload.entries):
        raise ValueError("Duplicate memory identifiers.")
    for entry in payload.entries:
        source = tasks.get(entry.source_task_id)
        if source is None or entry.status != "verified":
            raise PermissionError("Memory must be verified and come from an attested training task.")
        if (entry.owner_agent, entry.scope_id) != (source.owner_agent, source.scope_id):
            raise PermissionError("Memory ownership differs from its training source.")
        if not entry.evidence_event_ids or not set(entry.evidence_event_ids) <= set(source.evidence_event_ids):
            raise PermissionError("Memory cites evidence absent from its training source.")
        allowed = {canonical_json(ref.model_dump(mode="json")) for ref in source.source_artifacts}
        if any(canonical_json(ref.model_dump(mode="json")) not in allowed for ref in entry.source_artifacts):
            raise PermissionError("Memory cites an unauthorized artifact version.")


def _safe_path(path: str | Path) -> Path:
    path = Path(path).expanduser().absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("Snapshot paths cannot contain symbolic links.")
    return path


def _terms(query: str) -> set[str]:
    terms = set(re.findall(r"[a-z0-9_]+", query.casefold()))
    for segment in re.findall(r"[\u3400-\u9fff]+", query):
        terms.update(segment[index:index + 2] for index in range(max(1, len(segment) - 1)))
    return terms


@dataclass(frozen=True)
class FrozenMemorySnapshot:
    """Immutable serialized data; returned entries are freshly validated copies."""

    _content: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self._content).hexdigest()

    def project(self, task: TaskInput, *, family_id: str, query: str,
                condition: Literal["none", "frozen"] = "frozen", limit: int = 5) -> MemoryProjection:
        task = TaskInput.model_validate(task)
        family_id = TypeAdapter(Identifier).validate_python(family_id)
        if condition not in {"none", "frozen"} or not isinstance(query, str):
            raise ValueError("A valid condition and text query are required.")
        _reject_private(query, ())
        if type(limit) is not int or not 0 <= limit <= 50:
            raise ValueError("Memory limit must be an integer in 0..50.")
        payload = _SnapshotPayload.model_validate_json(self._content)
        _validate(payload)
        if (_family(family_id) not in {_family(family) for family in payload.heldout_families}
                or task.task_id in {source.task_id for source in payload.training_tasks}):
            raise PermissionError("Projection requires a fresh task in a declared held-out family.")
        ranked = []
        if condition == "frozen" and limit:
            terms = _terms(query)
            for entry in payload.entries:
                if entry.owner_agent != task.assigned_agent or entry.scope_id != task.scope_id:
                    continue
                text = " ".join((entry.trigger, entry.lesson, entry.avoid, entry.applicability)).casefold()
                score = sum(term in text for term in terms)
                if score:
                    ranked.append((score, entry))
        ranked.sort(key=lambda item: (-item[0], item[1].memory_id))
        memories = [entry for _, entry in ranked[:limit]]
        fields = dict(snapshot_sha256=self.sha256, task_id=task.task_id, family_id=family_id,
                      owner_agent=task.assigned_agent, scope_id=task.scope_id, condition=condition,
                      query_sha256=hashlib.sha256(query.encode("utf-8")).hexdigest(),
                      retrieved_memory_ids=tuple(entry.memory_id for entry in memories))
        retrieval = MemoryRetrieval(retrieval_id="retrieval-" + hashlib.sha256(canonical_json(fields).encode()).hexdigest()[:32],
                                    **fields)
        return MemoryProjection(memories, retrieval)

    def project_context(self, task: TaskInput, context: AgentContext, **options) -> tuple[AgentContext, MemoryRetrieval]:
        context = AgentContext.model_validate(context)
        if any(message.scope_id != task.scope_id for message in context.messages):
            raise PermissionError("Context contains messages from an inaccessible scope.")
        projection = self.project(task, **options)
        result = context.model_copy(deep=True)
        # Replace, never append: the none condition must not inherit prior memory.
        result.memories = projection.memories
        return result, projection.retrieval


def freeze_training_snapshot(path: str | Path, entries: list[MemoryEntry], *,
                             training_tasks: list[TrainingTaskRecord], heldout_families: list[str],
                             forbidden_markers: Iterable[str] = ()) -> FrozenMemorySnapshot:
    payload = _SnapshotPayload(schema_version="frozen-memory-1", training_tasks=training_tasks,
                               heldout_families=heldout_families, entries=entries)
    _validate(payload, forbidden_markers)
    # Normalize top-level collection order; nested evidence order remains explicit.
    data = payload.model_dump(mode="json")
    data["training_tasks"].sort(key=lambda item: item["task_id"])
    data["heldout_families"].sort()
    data["entries"].sort(key=lambda item: item["memory_id"])
    content = (canonical_json(data) + "\n").encode("utf-8")
    if len(content) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Frozen memory snapshot exceeds its size limit.")
    path = _safe_path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _safe_path(path)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), 0o400)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return FrozenMemorySnapshot(content)


def load_frozen_snapshot(path: str | Path, expected_sha256: str, *,
                         forbidden_markers: Iterable[str] = ()) -> FrozenMemorySnapshot:
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ValueError("An independently recorded snapshot SHA256 is required.")
    path = _safe_path(path)
    with path.open("rb") as stream:
        content = stream.read(MAX_SNAPSHOT_BYTES + 1)
    if len(content) > MAX_SNAPSHOT_BYTES or hashlib.sha256(content).hexdigest() != expected_sha256:
        raise ValueError("Frozen memory snapshot size/hash verification failed.")
    payload = _SnapshotPayload.model_validate_json(content)
    _validate(payload, forbidden_markers)
    return FrozenMemorySnapshot(content)


def record_application(retrieval: MemoryRetrieval, applied_memory_ids: list[str], *,
                       evidence_event_ids: Iterable[str] = (), visible_event_ids: Iterable[str] = ()) -> dict:
    """Log the model's reported usage separately; do not infer usage from mentions."""
    if not isinstance(retrieval, MemoryRetrieval):
        raise ValueError("Application must refer to a controller-produced retrieval record.")
    applied = TypeAdapter(list[Identifier]).validate_python(applied_memory_ids, strict=True)
    evidence = [TypeAdapter(Identifier).validate_python(event) for event in evidence_event_ids]
    visible = {TypeAdapter(Identifier).validate_python(event) for event in visible_event_ids}
    if len(set(applied)) != len(applied) or not set(applied) <= set(retrieval.retrieved_memory_ids):
        raise PermissionError("Applied memory identifiers were not uniquely retrieved for this task.")
    if retrieval.condition == "none" and applied:
        raise PermissionError("The no-memory condition cannot apply memories.")
    if not set(evidence) <= visible:
        raise PermissionError("Application cites evidence absent from the current task.")
    return {"retrieval_id": retrieval.retrieval_id, "snapshot_sha256": retrieval.snapshot_sha256,
            "task_id": retrieval.task_id, "owner_agent": retrieval.owner_agent, "scope_id": retrieval.scope_id,
            "condition": retrieval.condition, "application_kind": "model_reported",
            "applied_memory_ids": applied, "evidence_event_ids": evidence,
            "causal_improvement_established": False}
