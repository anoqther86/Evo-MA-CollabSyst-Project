"""Teacher packet naming shared by the standalone Windows console and the runtime."""
import re
from pathlib import Path


ROSTER = "01_role_initialization.md"
_DOC = r"(?:md|markdown|txt)"
_PREFIX = r"(?:\d+[\s_.–—-]*)?"
_TITLE = r"(?:[\s_.–—-]+[^\r\n]+)?"
TASK_FILE = re.compile(_PREFIX + r"task(?:[\s_.–—-]*(\d+))?" + _TITLE + r"\." + _DOC, re.I)
_ROLE_FILE = re.compile(_PREFIX + r"(?:roles?[\s_.–—-]*initiali[sz]ation" + _TITLE +
                        r"|roles?|(?:team[\s_.–—-]+)?roster)\." + _DOC, re.I)
_ARCHIVES = {"_original_tasks", "original_tasks", "history", "archive", "archives", "backup", "backups", "__macosx"}
_RESERVED = re.compile(
    _PREFIX + r"(?:read[\s_-]*me|roles?|roster|agents?|history|archive[sd]?|backup|original|"
    r"changelog|manifest|results?|answers?|solutions?|grading|rubric|credentials?|secrets?|passwords?)"
    r"(?:[\s_.–—-]|$)|(?:\d+[\s_.–—-]*)?(?:说明文件|角色|历史|存档|备份|旧版)", re.I)
_OLD_COPY = re.compile(r"[\s_.–—-](?:backup|old|previous|original|archived?|history|bak)(?:[\s_.–—-]\d+)?$", re.I)


def ignored(name):
    return name.startswith(".") or name.casefold() in _ARCHIVES


def check_location(path):
    if any(p.casefold() in _ARCHIVES for p in Path(path).resolve().parts):
        raise ValueError("Choose a current scenario outside archived folders such as _original_tasks.")


def is_roster(name):
    return bool(_ROLE_FILE.fullmatch(name) and not _OLD_COPY.search(Path(name).stem))


def task_candidate(name):
    """Allow an unfamiliar document name only as a last resort, never metadata or an old copy."""
    path = Path(name)
    return (not ignored(name) and path.suffix.casefold() in {".md", ".markdown", ".txt"}
            and not is_roster(name) and not _RESERVED.match(path.stem) and not _OLD_COPY.search(path.stem))


def standalone(name):
    match = TASK_FILE.fullmatch(name)
    return not match or match[1] is None


def task_order(names):
    """The leading number is the document position. Only the suffix orders tasks."""
    tasks = {}
    other = []
    for name in names:
        if not task_candidate(name):
            continue
        match = TASK_FILE.fullmatch(name)
        if not match:
            other.append(name)
            continue
        index = int(match[1]) if match[1] else None
        if index in tasks or index == 0:
            raise ValueError("Select one scenario with a single unnumbered task or one file per positive task number.")
        tasks[index] = name
    if not tasks and other:
        if len(other) != 1:
            raise ValueError("Select one task document or give each task an unambiguous numbered filename.")
        return other
    if None in tasks:
        if len(tasks) != 1:
            raise ValueError("Do not mix numbered and unnumbered tasks in a scenario.")
        return [tasks[None]]
    if not tasks or sorted(tasks) != list(range(1, len(tasks) + 1)):
        raise ValueError("Task numbers in the selected scenario must start at 1 and be consecutive")
    return [tasks[i] for i in sorted(tasks)]
