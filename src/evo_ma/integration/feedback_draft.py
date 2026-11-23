"""Persist the requester's editing intervals independently of long-running agent calls."""
from contextlib import contextmanager
import json
from uuid import uuid4

from evo_ma.runtime.store import atomic_json
from .session import _locked


class ComposingFeedback(RuntimeError):
    pass


def intervals(folder):
    try:
        return json.loads((folder / "feedback-clock").read_bytes())
    except FileNotFoundError:
        return []


def active(rows):
    return rows[-1] if rows and "ended_at" not in rows[-1] else None


def paused_seconds(rows, now):
    return sum(max(0, min(now, r.get("ended_at", now)) - r["started_at"]) for r in rows)


def change(folder, rows, action, run_id, draft_id, message, now, *, base=None):
    current = active(rows)
    if action == "begin":
        if message or draft_id:
            raise ValueError("Start a feedback draft without text or a previous draft ID.")
        if current:
            if base and current.get("base") != base:
                raise ValueError("A different feedback draft is already open. Submit or cancel it first.")
            return
        rows.append({"id":uuid4().hex, "run_id":run_id, "started_at":now})
        if base:
            rows[-1]["base"] = base
    else:
        if not draft_id or action not in {"submit","cancel"}:
            raise ValueError("Select the open feedback draft to submit or cancel.")
        if (action == "submit") != bool(message.strip()):
            raise ValueError("Submit requires feedback text. Cancel takes no text.")
        record = next((r for r in rows if r["id"] == draft_id), None)
        if record is None:
            raise ValueError("This feedback draft does not belong to this task.")
        if record is not current:
            if record.get("action") == action and record.get("message", "") == message:
                return
            raise ValueError("This feedback draft has already been closed.")
        record.update(action=action, ended_at=now)
        if action == "submit":
            record["message"] = message
    atomic_json(folder / "feedback-clock", rows)


def updates(folder, rows):
    # Closing the pause and queueing its instruction are a single atomic disk write.
    messages = [json.loads(p.read_bytes()) for p in folder.glob("*.json")]
    messages.extend({"id":"draft-"+r["id"], "message":r["message"], "time":r["ended_at"], "base":r.get("base")}
                    for r in rows if r.get("action") == "submit")
    return sorted(messages, key=lambda row:row.get("time", 0))


class WorkGate:
    """Serialize task changes with the editing clock. Release the lock during remote work."""
    def __init__(self, folder):
        self.folder = folder
        self.lock = None

    def __enter__(self):
        self.lock = _locked(self.folder, wait=True)
        self.lock.__enter__()
        return self

    def __exit__(self, *exc):
        self.lock.__exit__(*exc)

    @contextmanager
    def outside(self):
        self.__exit__(None, None, None)
        try:
            yield
        finally:
            self.__enter__()
