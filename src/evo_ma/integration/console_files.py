"""Download only receipted bytes; present original names together in one local directory."""
import hashlib
import os
import re
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def _relative(name):
    parts = name.split("/")
    if any(not p or p in {".", ".."} or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved()
           or re.search(r'[<>:"\\|?*\x00-\x1f]', p) for p in parts):
        raise ValueError("A submitted filename cannot be saved on this computer.")
    return Path(*parts)


def _matches(data, ref):
    return len(data) == ref["size"] and hashlib.sha256(data).hexdigest() == ref["sha256"]


def current_packet(state):
    if state.get("human_override_offer"):
        return state["human_override_offer"]
    if state.get("status") in {"BLOCKED", "TIMED_OUT", "CONTINUED_UNSIGNED"}:
        return {}
    return state.get("delivery") or {}


def disk_path(path, *, long_children=False):
    path = Path(path).absolute()
    if os.name == "nt" and (long_children or len(str(path)) >= 245) and not str(path).startswith("\\\\?\\"):
        value = str(path)
        return Path("\\\\?\\UNC\\"+value[2:] if value.startswith("\\\\") else "\\\\?\\"+value)
    return path


def check_download(folder, delivery):
    for ref in delivery["files"]:
        path = disk_path(folder / _relative(ref["name"]))
        if not path.is_file() or not _matches(path.read_bytes(),ref):
            raise ValueError(f"The local copy of {ref['name']} is missing or changed. "
                             "Use /files to retrieve the offered version before signing.")


def staged_path(parent, ref):
    label = hashlib.sha256(ref["artifact_id"].encode()).hexdigest()[:12]
    return parent / f"{label}-v{int(ref['version'])}" / _relative(ref["name"])


def verified_folder(ref, staged_root, delivery_root=None):
    candidates = []
    if delivery_root is not None:
        candidates.append(delivery_root / _relative(ref["name"]))
    if staged_root is not None:
        candidates.append(staged_path(staged_root, ref))
    for path in candidates:
        local = disk_path(path)
        if local.is_file() and _matches(local.read_bytes(), ref):
            return path.parent
    return None


def fetch_delivery(bridge, group, state, root):
    delivery = current_packet(state)
    receipt = delivery["delivery_id"]
    if not re.fullmatch("[a-f0-9]{64}", receipt):
        raise ValueError("Invalid delivery receipt.")
    parent = root / group / f"task-{int(state['task_number'])}"
    destination = parent / ("delivery-" + receipt[:16])
    entries = {r["name"]: r for r in delivery["files"]}
    paths = {name: _relative(name) for name in entries}
    if len({p.as_posix().casefold() for p in paths.values()}) != len(delivery["files"]):
        raise ValueError("Multiple files have the same Windows name. Use /staged to save each version.")
    preferred = destination
    copy_number = 1
    while destination.exists():
        try:
            check_download(destination,delivery)
            return destination
        except ValueError:
            copy_number += 1
            destination = preferred.with_name(f"{preferred.name}-copy-{copy_number}")
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=disk_path(parent,long_children=True)) as scratch:
        temp = Path(scratch)
        bridge.call("export", group, "--delivery-id", receipt, "--download-dir", str(parent/temp.name))
        with ZipFile(disk_path(temp / f"delivery-{receipt}.zip")) as archive:
            if sorted(archive.namelist()) != sorted(entries):
                raise ValueError("The downloaded package differs from the formal offer.")
            contents = temp / "contents"
            for name,ref in entries.items():
                if archive.getinfo(name).file_size != ref["size"]:
                    raise ValueError("The downloaded file size differs from the receipt.")
                data = archive.read(name)
                if not _matches(data, ref):
                    raise ValueError("The downloaded version differs from its review receipt.")
                target = disk_path(contents / paths[name])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        contents.rename(destination)
    return destination


def fetch_staged(bridge, group, state, root):
    refs = [*state.get("staged_files", []), *state.get("exported_files", [])]
    if not refs:
        raise ValueError("There are no submitted files for this task yet.")
    parent = root / group / f"task-{int(state['task_number'])}" / "staged"
    for ref in refs:
        target = disk_path(staged_path(parent, ref))
        if target.exists():
            if target.is_file() and _matches(target.read_bytes(), ref):
                continue
            raise ValueError(f"Move your changed local copy of {target.name} before fetching that version again.")
        row = bridge.call("artifact", group, "--artifact-id", ref["artifact_id"], "--version", str(ref["version"]))
        data = row["files"][ref["name"]].encode("utf-8")
        if row["ref"] != ref or not _matches(data, ref):
            raise ValueError("The staged file differs from its submission receipt.")
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as scratch:
            temp = Path(scratch) / "file"
            temp.write_bytes(data)
            os.replace(temp, target)
    return parent
