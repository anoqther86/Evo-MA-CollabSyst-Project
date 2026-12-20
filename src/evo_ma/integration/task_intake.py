"""Read one teacher packet without exposing other assignments to the team."""
from pathlib import Path, PurePosixPath
import re
from zipfile import ZipFile

from .packet_layout import TASK_FILE, check_location, ignored, is_roster, standalone, task_candidate, task_order
from .scenarios import TEACHER


_MAX_BYTES = 128 * 1024
_FENCE = re.compile(r"(?:#[^\n]*\n\s*)?```text[ \t]*\r?\n(.*?)\r?\n```", re.S)


def _prompt(data, name):
    if len(data) > _MAX_BYTES:
        raise ValueError("A task prompt exceeds 128 KiB")
    text = data.decode("utf-8-sig").strip()
    block = _FENCE.fullmatch(text)
    if "\0" in text:
        raise ValueError("Supply a UTF-8 text prompt.")
    if (standalone(name) and (text.startswith("#") or "```" in text)) or "```text" in text:
        if not block or re.search(r"(?m)^[ \t]*```", block[1]):
            raise ValueError("Supply one unambiguous fenced text block in a standalone task.")
    if block:
        text = block[1]
    if not text.strip():
        raise ValueError("Empty task prompt")
    return text


def read_task_prompt(path):
    path = Path(path)
    check_location(path)
    if not task_candidate(path.name) or path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_BYTES:
        raise ValueError("Choose a UTF-8 task file of at most 128 KiB")
    return _prompt(path.read_bytes(), path.name)


def _selection(entries, profile):
    """Resolve the directory before numbering tasks. Never concatenate sibling packets."""
    groups = {}
    for relative, entry in entries:
        if any(ignored(p) for p in relative.parts):
            continue
        if is_roster(relative.name) or task_candidate(relative.name):
            groups.setdefault(relative.parent, []).append((relative.name, entry))
    # Unrelated notes, materials and guides outside a packet must not become another task.
    roster_dirs = {p:g for p,g in groups.items() if any(is_roster(n) for n,_ in g)}
    named_dirs = {p:g for p,g in groups.items() if any(TASK_FILE.fullmatch(n) for n,_ in g)}
    groups = roster_dirs or named_dirs or groups
    if len(groups) > 1 and profile in TEACHER:
        folder = re.compile(re.escape(TEACHER[profile][0]) + r"(?: \d+)?")
        groups = {p:g for p,g in groups.items() if any(folder.fullmatch(part) for part in p.parts)}
    if len(groups) != 1:
        raise ValueError("Select one scenario folder or ZIP containing its tasks and instructor roster.")
    pairs = next(iter(groups.values()))
    if sum(is_roster(name) for name, _ in pairs) > 1:
        raise ValueError("Select one instructor roster in the scenario.")
    names = task_order(name for name, _ in pairs)
    selected = dict(pairs)
    return [selected[name] for name in names]


def read_task_pack(path, profile=None):
    path = Path(path)
    check_location(path)
    if path.is_dir():
        direct = list(path.iterdir())
        candidates = direct if any(is_roster(p.name) and p.is_file() for p in direct) else path.rglob("*")
        tasks = _selection(((p.relative_to(path), p) for p in candidates if p.is_file()), profile)
        return [read_task_prompt(file) for file in tasks]
    with ZipFile(path) as archive:
        tasks = _selection(((PurePosixPath(e.filename), e) for e in archive.infolist() if not e.is_dir()), profile)
        if any(item.file_size > _MAX_BYTES for item in tasks):
            raise ValueError("A task prompt exceeds 128 KiB")
        return [_prompt(archive.read(item), PurePosixPath(item.filename).name) for item in tasks]
