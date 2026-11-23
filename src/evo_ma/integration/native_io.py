"""Bounded actor-local file operations executed inside the group member's private mount."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sys
from tempfile import NamedTemporaryFile

MAX_BYTES = 128 * 1024


def filename(name):
    if not isinstance(name, str) or not name or len(name.encode()) > 512 or not name.isprintable():
        raise ValueError("Choose a nonempty relative filename.")
    path = PurePosixPath(name)
    if (not path.parts or path.is_absolute() or name != path.as_posix() or ":" in name or "\\" in name
            or any(part.startswith(".") or len(part.encode()) > 255 for part in path.parts)):
        raise ValueError("File must stay inside the assigned workspace.")
    return name


def usable_text(text):
    if not isinstance(text, str) or len(text.encode()) > MAX_BYTES:
        raise ValueError("An individual UTF-8 handoff is limited to 128 KiB.")
    return text


def operate(root, req):
    op = req["op"]
    if op == "probe":
        interfaces = {line.split(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines() if ":" in line}
        return {"private": (not Path(req["controller_path"]).exists() and not os.environ.get("EVO_LLM_API_KEY")
                            and interfaces <= {"lo"}),
                "ns":{n:os.readlink(f"/proc/self/ns/{n}") for n in ("net","mnt","pid")},
                "markers":[p.name for p in root.glob("native-probe-*")]}
    if op not in ("read","write","open_input"):
        raise ValueError("Unknown actor file operation.")
    name = filename(req["name"])
    if op == "open_input":
        # Input bytes stay separate from same-name drafts in the author's space.
        raw = usable_text(req["text"]).encode()
        proof = hashlib.sha256(raw).hexdigest()
        if req["sha256"] != proof:
            raise ValueError("The received input differs from the pinned file.")
        root = root / ".handoffs" / proof
    path = root / name
    if path.resolve() != path:
        raise ValueError("Links are forbidden in a work-order path.")
    if op in ("write","open_input"):
        raw = usable_text(req["text"]).encode()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(raw)
        os.replace(tmp.name, path)
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("No bounded regular file with this name exists in the actor workspace.")
    raw = path.read_bytes()
    return {"name":name, "sha256":hashlib.sha256(raw).hexdigest(), "size":len(raw), "text":raw.decode()}


if __name__ == "__main__":
    try:
        data = sys.stdin.buffer.read(6*MAX_BYTES + 4096)
        print(json.dumps(operate(Path("/work"), json.loads(data))))
    except (ValueError, KeyError, OSError, RecursionError) as error:
        print(json.dumps({"error":str(error)[:320]}))
        sys.exit(2)
