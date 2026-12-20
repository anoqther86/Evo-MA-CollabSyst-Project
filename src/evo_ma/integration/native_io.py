"""Bounded actor-local file operations executed inside the group member's private mount."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import sys
from tempfile import NamedTemporaryFile

MAX_BYTES = 128 * 1024


class WorkspaceFileMissing(ValueError):
    """A validated relative name has no file in the acting member's workspace."""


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
    if op not in ("read","write","open_input","delete"):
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
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(f"{op} requires a regular file: {name!r}.")
        if info.st_size > MAX_BYTES:
            raise ValueError(f"{op} cannot open {name!r}: it exceeds the 128 KiB file limit.")
        raw = path.read_bytes()
    except FileNotFoundError as error:
        raise WorkspaceFileMissing(f"{op} could not find {name!r} in this member's workspace.") from error
    except NotADirectoryError as error:
        raise ValueError(f"{op} cannot open {name!r}: a path component is not a directory.") from error
    digest = hashlib.sha256(raw).hexdigest()
    if op == "delete":
        if req.get("sha256") != digest:
            raise ValueError("The current draft differs from the selected version. No file removed.")
        path.unlink()
        return {"name":name, "sha256":digest, "size":len(raw), "deleted":True}
    return {"name":name, "sha256":digest, "size":len(raw), "text":raw.decode()}


def main(root):
    try:
        data = sys.stdin.buffer.read(6*MAX_BYTES + 4096)
        print(json.dumps(operate(root, json.loads(data))))
    except WorkspaceFileMissing as error:
        print(json.dumps({"code":"workspace_file_missing", "error":str(error)}))
        return 2
    except (ValueError, KeyError, OSError, RecursionError) as error:
        print(json.dumps({"error":str(error)[:320]}))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(Path("/work")))
