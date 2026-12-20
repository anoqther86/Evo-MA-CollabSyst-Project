"""A member's private, named UTF-8 notes across assignments in the same group."""
from hashlib import sha256
import json
from pathlib import PurePosixPath

from evo_ma.runtime.store import atomic_json


def use_notebook(path, arguments):
    """The caller binds path to a role and scope and holds the gateway lock."""
    operation = arguments.get("operation")
    notes = json.loads(path.read_bytes()) if path.exists() else {}
    if operation == "list" and set(arguments) == {"operation"}:
        return {"names": sorted(notes)}
    name = arguments.get("name")
    if (not isinstance(name, str) or not name.strip() or len(name.encode()) > 160
            or PurePosixPath(name).name != name or name.startswith(".") or "\\" in name
            or not name.isprintable()):
        raise ValueError("Choose a plain, visible note name.")
    current = notes.get(name)
    if operation == "read" and set(arguments) == {"operation", "name"}:
        if current is None:
            raise FileNotFoundError("No such note in this member's notebook.")
        return dict(current)
    if operation != "write" or set(arguments) - {"operation", "name", "text", "expected_sha256"}:
        raise ValueError("Use list, read or write for a private note.")
    body = arguments.get("text")
    if not isinstance(body, str) or len(body.encode()) > 16384:
        raise ValueError("A private note holds up to 16 KiB of UTF-8 text.")
    if arguments.get("expected_sha256") != (current["sha256"] if current else None):
        raise ValueError("VERSION_CONFLICT")
    if current is None and len(notes) >= 128:
        raise ValueError("This member's notebook already has 128 entries.")
    digest = sha256(body.encode()).hexdigest()
    notes[name] = {"text": body, "sha256": digest}
    atomic_json(path, notes)
    return {"sha256": digest}
