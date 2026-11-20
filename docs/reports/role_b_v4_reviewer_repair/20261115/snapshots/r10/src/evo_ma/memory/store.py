"""Small JSONL store with bound ownership, evidence validation and atomic writes."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import os
from pathlib import Path
import re
import tempfile
from typing import Iterable

from pydantic import TypeAdapter

from evo_ma.contracts import ArtifactRef, ExperienceProposal, Identifier, MemoryEntry, RoleId, canonical_json

MAX_STORE_BYTES = 8 * 1024 * 1024


class JsonlBoundMemoryStore:
    """Trusted caller binds identity and visible evidence; agents receive retrieved views."""

    def __init__(self, data_dir: str | Path, owner_agent: str, scope_id: str, *,
                 source_task_id: str, evidence_event_ids: Iterable[str] = (),
                 source_artifacts: Iterable[ArtifactRef] = (), read_only: bool = False):
        self.owner_agent = TypeAdapter(RoleId).validate_python(owner_agent)
        self.scope_id = TypeAdapter(Identifier).validate_python(scope_id)
        self.source_task_id = TypeAdapter(Identifier).validate_python(source_task_id)
        self._evidence = frozenset(TypeAdapter(Identifier).validate_python(value) for value in evidence_event_ids)
        self._artifacts = [ArtifactRef.model_validate(ref).model_copy(deep=True) for ref in source_artifacts]
        self.read_only = read_only
        root = Path(data_dir).expanduser().resolve()
        scope_key = hashlib.sha256(scope_id.encode()).hexdigest()
        self.directory = root / "private" / self.owner_agent / scope_key
        current = root
        for part in ("private", self.owner_agent, scope_key):
            current = current / part
            if current.is_symlink():
                raise ValueError("Memory paths cannot contain symbolic links.")
        self.path = self.directory / "memory.jsonl"

    @contextmanager
    def _lock(self):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.directory / "memory.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def _read(self) -> list[MemoryEntry]:
        if self.path.is_symlink():
            raise ValueError("Memory files cannot be symbolic links.")
        try:
            with self.path.open("rb") as handle:
                content = handle.read(MAX_STORE_BYTES + 1)
        except FileNotFoundError:
            return []
        if len(content) > MAX_STORE_BYTES:
            raise ValueError("Memory store exceeds its size limit.")
        if content and not content.endswith(b"\n"):
            raise ValueError("Memory store is incomplete; inspect it before continuing.")
        entries = [MemoryEntry.model_validate_json(line) for line in content.splitlines() if line.strip()]
        if len({entry.memory_id for entry in entries}) != len(entries):
            raise ValueError("Memory store contains duplicate identifiers.")
        return entries

    def retrieve(self, query: str, limit: int = 5) -> list[MemoryEntry]:
        if not isinstance(query, str) or isinstance(limit, bool) or not isinstance(limit, int) or not 0 <= limit <= 50:
            raise ValueError("Memory retrieval requires text and a limit of 0..50.")
        words = set(re.findall(r"[a-z0-9_]+", query.casefold()))
        for segment in re.findall(r"[\u3400-\u9fff]+", query):
            words.update(segment[index:index + 2] for index in range(max(1, len(segment) - 1)))
        if not words or limit == 0:
            return []
        # Writers publish complete snapshots through os.replace, so readers can
        # read the old or new file without modifying a frozen snapshot's lock.
        entries = self._read()
        ranked = []
        for entry in entries:
            if entry.owner_agent != self.owner_agent or entry.scope_id != self.scope_id or entry.status != "verified":
                continue
            text = " ".join((entry.trigger, entry.lesson, entry.avoid, entry.applicability)).casefold()
            score = sum(word in text for word in words)
            if score:
                ranked.append((score, entry))
        ranked.sort(key=lambda item: (-item[0], item[1].memory_id))
        return [entry.model_copy(deep=True) for _, entry in ranked[:limit]]

    def add_verified(self, proposal: ExperienceProposal) -> MemoryEntry:
        if self.read_only:
            raise PermissionError("Frozen memory is read-only.")
        proposal = ExperienceProposal.model_validate(proposal)
        if not set(proposal.evidence_event_ids) <= self._evidence:
            raise PermissionError("Experience cites evidence outside the bound visible event set.")
        normalized = {field: " ".join(getattr(proposal, field).casefold().split())
                      for field in ("trigger", "lesson", "avoid")}
        memory_id = "memory-" + hashlib.sha256(canonical_json({
            "owner": self.owner_agent, "scope": self.scope_id, **normalized}).encode()).hexdigest()[:32]
        with self._lock():
            entries = self._read()
            for existing in entries:
                if existing.memory_id == memory_id:
                    if existing.owner_agent != self.owner_agent or existing.scope_id != self.scope_id:
                        raise ValueError("Memory identifier has inconsistent ownership.")
                    return existing.model_copy(deep=True)
            entry = MemoryEntry(memory_id=memory_id, owner_agent=self.owner_agent, scope_id=self.scope_id,
                source_task_id=self.source_task_id, **proposal.model_dump(mode="json"),
                created_at=datetime.now(timezone.utc).isoformat(), source_artifacts=self._artifacts,
                applicability=proposal.trigger)
            content = "".join(item.model_dump_json() + "\n" for item in [*entries, entry]).encode("utf-8")
            if len(content) > MAX_STORE_BYTES:
                raise ValueError("Memory store would exceed its size limit.")
            descriptor, temporary = tempfile.mkstemp(prefix=".memory-", dir=self.directory)
            try:
                with os.fdopen(descriptor, "wb") as handle:
                    handle.write(content)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, self.path)
                directory = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        return entry.model_copy(deep=True)
