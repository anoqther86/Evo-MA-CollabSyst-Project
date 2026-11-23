"""Read an ordered task packet without exposing future prompts to the team."""
from pathlib import Path, PurePosixPath
import re
from zipfile import ZipFile

from .scenarios import TEACHER


_TASK = re.compile(r"(?:\d+[_ -])?task[_ -]?(\d+)\.(?:md|txt)", re.I)
_MAX_BYTES = 128 * 1024


def _prompt(data):
    if len(data) > _MAX_BYTES:
        raise ValueError("A task prompt exceeds 128 KiB")
    text = data.decode("utf-8-sig").strip()
    taught = re.fullmatch(r"#[^\n]*\r?\n\s*```text[^\S\n]*\n(.*?)\r?\n```\s*", text, re.S)
    text = (taught[1] if taught else text).strip()
    if not text:
        raise ValueError("Empty task prompt")
    return text


def read_task_prompt(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > _MAX_BYTES:
        raise ValueError("Choose a UTF-8 task file of at most 128 KiB")
    return _prompt(path.read_bytes())


def read_task_pack(path, profile=None):
    path = Path(path)
    directory = TEACHER[profile][0] if profile in TEACHER else None
    tasks = {}

    def number(relative):
        name = PurePosixPath(relative)
        if "__MACOSX" in name.parts or any(p.startswith(".") for p in name.parts):
            return None
        hit = _TASK.fullmatch(name.name)
        if not hit:
            return None
        if directory and len(name.parts) > 1 and not any(
            re.fullmatch(re.escape(directory) + r"(?: \d+)?", p) for p in name.parts[:-1]
        ):
            return None
        ordinal = int(hit[1])
        if ordinal < 1 or ordinal in tasks:
            raise ValueError("Select one scenario with one file per positive task number")
        return ordinal

    if path.is_dir():
        for file in path.rglob("*"):
            if file.is_file() and (index := number(file.relative_to(path).as_posix())) is not None:
                tasks[index] = read_task_prompt(file)
    else:
        with ZipFile(path) as archive:
            for item in archive.infolist():
                if not item.is_dir() and (index := number(item.filename)) is not None:
                    if item.file_size > _MAX_BYTES:
                        raise ValueError("A task prompt exceeds 128 KiB")
                    tasks[index] = _prompt(archive.read(item))
    if not tasks or sorted(tasks) != list(range(1, len(tasks) + 1)):
        raise ValueError("Task numbers in the selected scenario must start at 1 and be consecutive")
    return [tasks[i] for i in sorted(tasks)]
