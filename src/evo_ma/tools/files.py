"""Optimistic-concurrency file operations scoped to one workspace."""

from __future__ import annotations

import hashlib
from pathlib import Path, PurePosixPath


class WorkspaceFiles:
    def __init__(self, root: Path, *, max_bytes: int = 1024 * 1024) -> None:
        self.root, self.max_bytes = Path(root).resolve(), max_bytes

    def read(self, path: str, limit: int | None = None) -> dict:
        source = self._path(path, require_file=True)
        data = source.read_bytes()
        bound = min(self.max_bytes, limit if limit is not None else self.max_bytes)
        if bound < 0:
            raise ValueError("limit must be nonnegative")
        return {"text": data[:bound].decode("utf-8", errors="replace"), "sha256": self._hash(data), "truncated": len(data) > bound, "size": len(data)}

    def write(self, path: str, content: str, mode: str, expected_hash: str | None = None) -> dict:
        if mode not in {"create", "update"} or not isinstance(content, str):
            raise ValueError("write requires text content and create or update mode")
        target = self._path(path)
        exists = target.exists()
        if mode == "create" and exists:
            raise FileExistsError("File already exists")
        if mode == "update" and not exists:
            raise FileNotFoundError("File does not exist")
        if mode == "update" and expected_hash != self._hash(target.read_bytes()):
            raise ValueError("VERSION_CONFLICT")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        data = target.read_bytes()
        return {"sha256": self._hash(data), "size": len(data)}

    def delete(self, path: str, expected_hash: str) -> dict:
        target = self._path(path, require_file=True)
        if expected_hash != self._hash(target.read_bytes()):
            raise ValueError("VERSION_CONFLICT")
        target.unlink()
        return {"deleted": True}

    def _path(self, value: str, *, require_file: bool = False) -> Path:
        rel = PurePosixPath(value)
        if not value or "\\" in value or "\x00" in value or rel.is_absolute() or ".." in rel.parts or str(rel) != value or ".git" in rel.parts:
            raise ValueError("Path must be normalized and workspace-relative")
        target = (self.root / rel).resolve()
        if self.root not in target.parents and target != self.root:
            raise ValueError("Path escaped workspace")
        if target.is_symlink() or (require_file and not target.is_file()):
            raise ValueError("Only regular workspace files are allowed")
        return target

    @staticmethod
    def _hash(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()
