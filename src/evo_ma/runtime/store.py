"""Atomic snapshots and single-writer locking; events are an audit projection.

This is a local/NFS scaffold, not a transactional database or power-loss guarantee.
An OS lock is never removed to 'recover' an apparently stale dispatcher.
"""
from __future__ import annotations

from contextlib import contextmanager
try:
    import fcntl
except ImportError:  # Windows development hosts do not provide fcntl.
    fcntl = None
    import msvcrt
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Iterator


class RunBusyError(RuntimeError):
    pass


def safe_id(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value) or ".." in value:
        raise ValueError("Invalid run/request identifier")
    return value


def atomic_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".snapshot-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, allow_nan=False, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
        if hasattr(os, "O_DIRECTORY"):
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


class StateStore:
    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir).expanduser().resolve()

    def run_dir(self, run_id: str) -> Path:
        path = self.data_dir / "runs" / safe_id(run_id)
        if path.is_symlink():
            raise ValueError("Symlink run directory is not allowed")
        return path

    @contextmanager
    def lock(self, run_id: str) -> Iterator[None]:
        path = self.run_dir(run_id)
        path.mkdir(parents=True, exist_ok=True)
        lock_path = path / "dispatcher.lock"
        lock_path.touch(exist_ok=True)
        with lock_path.open("r+") as handle:
            try:
                if fcntl is not None:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    handle.seek(0)
                    handle.write("0")
                    handle.flush()
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except (BlockingIOError, OSError) as exc:
                raise RunBusyError("Another dispatcher owns this run") from exc
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(handle, fcntl.LOCK_UN)
                else:
                    handle.seek(1)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

    def load(self, run_id: str) -> dict:
        with (self.run_dir(run_id) / "state.json").open(encoding="utf-8") as handle:
            state = json.load(handle)
        if state.get("schema_version") != "1" or state.get("run_id") != run_id or state.get("mode") not in {"mock", "real"}:
            raise ValueError("Unsupported or inconsistent run snapshot")
        return state

    def save(self, state: dict) -> None:
        atomic_json(self.run_dir(state["run_id"]) / "state.json", state)
        # state owns event IDs. A crash between writes is detected and repaired
        # from that authoritative snapshot, not used to infer task success.
        path = self.run_dir(state["run_id"]) / "events.jsonl"
        malformed = False
        try:
            contents = path.read_text(encoding="utf-8")
            existing = [json.loads(line) for line in contents.splitlines() if line]
            malformed = bool(contents) and not contents.endswith("\n")
        except FileNotFoundError:
            existing = []
        except (json.JSONDecodeError, UnicodeDecodeError):
            existing, malformed = [], True
        events = state["events"]
        if not malformed and existing == events[:len(existing)] and len(existing) <= len(events):
            with path.open("a", encoding="utf-8") as handle:
                if hasattr(os, "fchmod"):
                    os.fchmod(handle.fileno(), 0o600)
                for event in events[len(existing):]:
                    handle.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
        else:
            # Preserve the damaged projection for inspection; do not infer a new ledger.
            damaged = path.with_name("events.inconsistent.jsonl")
            if path.exists() and not damaged.exists():
                damaged.write_bytes(path.read_bytes())
            fd, replacement = tempfile.mkstemp(prefix=".audit-", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    for event in events:
                        handle.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(replacement, path)
            finally:
                if os.path.exists(replacement):
                    os.unlink(replacement)

    def inbox_dir(self, run_id: str) -> Path:
        return self.data_dir / "inbox" / safe_id(run_id)

    def put_reply(self, reply: dict) -> Path:
        path = self.inbox_dir(reply["run_id"]) / (safe_id(reply["reply_id"]) + ".json")
        if path.exists():
            raise ValueError("Reply already exists")
        atomic_json(path, reply)
        return path
