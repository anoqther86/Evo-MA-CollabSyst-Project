"""Local paths and subprocess transport for the interactive classroom console.

This module also runs on the requester's Windows machine, without the team's Linux dependencies.
"""
from __future__ import annotations

from contextlib import ExitStack
from functools import lru_cache
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import tempfile
from zipfile import BadZipFile, ZipFile

from .packet_layout import ROSTER as _ROSTER, check_location, ignored, is_roster, task_candidate, task_order


class ConsoleError(ValueError):
    """A concise error suitable for the interactive terminal."""


@lru_cache(maxsize=1)
def _powershell():
    binary = shutil.which("pwsh")
    if binary:
        return binary
    official = Path(os.environ.get("ProgramFiles",r"C:\Program Files")) / "PowerShell/7/pwsh.exe"
    if official.is_file():
        return str(official)
    # File Explorer does not inherit Codex's private PATH. Resolve the installed package
    # through Windows so the shortcut also survives a runtime package update.
    windows_ps = Path(os.environ.get("SystemRoot",r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    query = "(Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*' | Select-Object -First 1).InstallLocation"
    if windows_ps.is_file():
        try:
            result = subprocess.run([str(windows_ps),"-NoProfile","-NonInteractive","-Command",query],
                                    capture_output=True, timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
            location = os.fsdecode(result.stdout).strip()
            if result.returncode == 0 and location and Path(location).is_absolute():
                packaged = Path(location) / "dependencies/native/powershell/pwsh.exe"
                if packaged.is_file():
                    return str(packaged)
        except (OSError,subprocess.TimeoutExpired):
            pass
    raise ConsoleError("The team launcher needs PowerShell 7 on this Windows computer.")


_GROUP = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
_TEXT_FILES = {"--message": "--message-file", "--answer": "--answer-file", "--goal": "--goal-file",
               "--feedback": "--feedback-file", "--explain": "--explain-file", "--work-change": "--work-change-file"}


def pasted_path(value: str | Path) -> Path:
    text = str(value).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1]
    if not text or "\0" in text:
        raise ConsoleError("Paste a file or folder path.")
    return Path(text).expanduser().absolute()


def validate_material(value: str | Path) -> Path:
    path = pasted_path(value)
    try:
        if not path.is_file() or path.stat().st_size > 65536:
            raise ConsoleError("Choose a UTF-8 material file of at most 64 KiB.")
        if "\0" in path.read_text(encoding="utf-8-sig"):
            raise ConsoleError("Choose a text material file.")
    except (OSError, UnicodeError) as exc:
        raise ConsoleError("The material cannot be read as UTF-8 text.") from exc
    return path


def _archive_members(archive):
    entries = archive.infolist()
    if len(entries) > 8192 or sum(e.file_size for e in entries) > 256 * 1024 * 1024:
        raise ConsoleError("This ZIP is too large to import. Select an extracted scenario folder.")
    seen = set()
    for item in entries:
        parts = item.filename.removesuffix("/").split("/")
        if any(part in {"", ".", ".."} or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
               or re.search(r'[<>:"\\|?*\x00-\x1f]', part) for part in parts):
            raise ConsoleError("The ZIP contains an invalid file path.")
        if any(ignored(part) for part in parts):
            continue
        kind = stat.S_IFMT(item.external_attr >> 16)
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ConsoleError("The ZIP contains a link or a non-regular file.")
        key = "/".join(parts).casefold()
        if key in seen:
            raise ConsoleError("The ZIP contains duplicate file paths.")
        seen.add(key)
        yield item, Path(*parts)


def _scene_folders(root):
    directories = []
    for folder, children, files in os.walk(root):
        parent = Path(folder)
        rosters = [n for n in files if is_roster(n)]
        if len(rosters) > 1:
            raise ConsoleError("Select one instructor roster per scenario folder.")
        if rosters and not (parent / rosters[0]).is_symlink():
            directories.append(parent)
            children.clear()
        else:
            children[:] = [name for name in children if not ignored(name)
                           and not (parent / name).is_symlink() and not getattr(
                               (parent / name).lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT]
    if not directories:
        raise ConsoleError(f"No scenario found. Look for a folder containing {_ROSTER}.")
    return sorted(directories, key=lambda p: str(p).casefold())


def discover_scenarios(source: str | Path, extract_root: Path) -> list[Path]:
    path = pasted_path(source)
    try:
        check_location(path)
    except ValueError as exc:
        raise ConsoleError(str(exc)) from exc
    if path.is_file() and (is_roster(path.name) or task_candidate(path.name)):
        files = [p for p in path.parent.iterdir() if p.is_file()]
        rosters = [p for p in files if is_roster(p.name)]
        if path.is_symlink() or len(rosters) != 1 or rosters[0].is_symlink():
            raise ConsoleError(f"The task and {_ROSTER} must be regular files in the same scenario folder.")
        if not is_roster(path.name):
            try:
                selected = task_order(p.name for p in files)
            except ValueError as exc:
                raise ConsoleError(str(exc)) from exc
            if path.name.casefold() not in {n.casefold() for n in selected}:
                raise ConsoleError("This document is not a task in the selected packet.")
        return [path.parent]
    if path.is_dir():
        return _scene_folders(path)
    if not path.is_file() or path.suffix.lower() != ".zip":
        raise ConsoleError("Select a scenario folder, a teacher role or task file, or a ZIP.")

    # Each import gets a fresh directory. No member can replace existing user files.
    staging = None
    try:
        with ZipFile(path) as archive:
            records = list(_archive_members(archive))
            extract_root = Path(extract_root).resolve()
            extract_root.mkdir(parents=True, exist_ok=True)
            staging = Path(tempfile.mkdtemp(prefix="packet-", dir=extract_root))
            for entry, relative in records:
                destination = staging / relative
                if entry.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as src, destination.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
            return _scene_folders(staging)
    except (OSError, BadZipFile, RuntimeError, ValueError) as exc:
        if staging is not None and staging.resolve().parent == extract_root:
            shutil.rmtree(staging)
        if isinstance(exc, ConsoleError):
            raise
        raise ConsoleError("Could not open the ZIP. Select the extracted scenario folder.") from exc


def _safe_message(value):
    first_line = str(value or "The command did not complete.").splitlines()[0]
    text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]|[\x00-\x1f\x7f]", "", first_line)
    return re.sub(r"(?i)\b(?:sk-[\w-]{8,}|bearer\s+[^\s,]+|(?:api[_ -]?key|token)\s*[:=]\s*[^\s,]+)",
                  "[redacted]", text)[:320]


class ConsoleBridge:
    def __init__(self, repo_root: str | Path | None = None):
        self.repo = Path(repo_root).resolve() if repo_root else Path(__file__).resolve().parents[3]

    def call(self, command: str, group: str, *arguments: str | Path) -> dict:
        if not re.fullmatch(r"[a-z][a-z-]*", command) or not _GROUP.fullmatch(group) or ".." in group:
            raise ConsoleError("Choose a valid group ID and command.")
        scripts = self.repo / "scripts" / "local"
        if os.name == "nt":
            binary = _powershell()
            argv = [binary, "-NoLogo", "-NoProfile", "-NonInteractive", "-File", str(scripts / "ScenarioTeam.ps1")]
        else:
            argv = ["bash", str(scripts / "scenario-team.sh")]
        argv.extend([command, group])
        with ExitStack() as stack:
            arglist = iter(str(a) for a in arguments)
            for arg in arglist:
                if arg in _TEXT_FILES:
                    content = next(arglist, None)
                    if content is None or not content.strip() or len(content.encode()) > 65536:
                        raise ConsoleError("Enter a message of 1 to 65536 UTF-8 bytes.")
                    # Close first so WSL/PowerShell can open the private file on Windows.
                    with tempfile.NamedTemporaryFile(suffix=".txt", mode="w", encoding="utf-8",
                                                     newline="", delete=False) as handle:
                        stack.callback(Path(handle.name).unlink, missing_ok=True)
                        handle.write(content)
                    argv.extend([_TEXT_FILES[arg], handle.name])
                else:
                    argv.append(arg)
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            try:
                proc = subprocess.run(argv, cwd=self.repo, stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
                                      creationflags=flags, start_new_session=os.name != "nt")
            except OSError as exc:
                raise ConsoleError("Could not launch the local team runtime.") from exc

        if command == "prepare" and proc.returncode == 0:
            return {"status":"PREPARED", "session_id":group}
        try:
            payload = json.loads(proc.stdout)
        except (ValueError, UnicodeError):
            payload = None
        if isinstance(payload, dict):
            if payload.get("ok") is False:
                error = payload.get("error")
                detail = error.get("message") if isinstance(error, dict) else error
                if "session.json" in str(detail) and "No such file" in str(detail):
                    raise ConsoleError("Group not found. Enter an existing group ID or create a new group.")
                raise ConsoleError(_safe_message(detail))
            if proc.returncode == 0 or (proc.returncode == 1 and payload.get("status") in {
                    "TIMED_OUT", "BLOCKED", "FAILED", "CANCELLED"}):
                saved = payload.get("saved_to")
                if os.name == "nt" and isinstance(saved, str) and (match := re.fullmatch(r"/mnt/([a-z])/(.*)", saved)):
                    payload["saved_to"] = str(PureWindowsPath(match[1].upper() + ":/", match[2]))
                return payload
        # The PowerShell launcher handles credentials. Raw stderr can contain process
        # and provider details, so only recognized startup errors are surfaced here.
        stderr = proc.stderr.decode("utf-8", "replace").replace("\0", "").lower()
        if "ubuntu user service manager unavailable" in stderr:
            raise ConsoleError("Ubuntu's user service manager is unavailable. In Ubuntu-24.04, check "
                               "that 'systemctl --user is-active default.target' reports active. "
                               "Then use /status in this group before retrying.")
        if "unable to start the group's verified execution service" in stderr:
            raise ConsoleError("The group's isolated code runner did not become ready. Check its "
                               "Ubuntu service and Apptainer setup, then use /status before retrying.")
        if "set-rolebkey" in stderr:
            raise ConsoleError("Save the course HKGAI key using the local key setup, then try again.")
        if "evo_team_python" in stderr:
            raise ConsoleError("The team Python environment is unavailable. Check the classroom setup.")
        if "ws l" in stderr or "wsl_e_" in stderr or "wsl/service" in stderr:
            raise ConsoleError("Could not start Ubuntu. Check that Ubuntu-24.04 is available in WSL.")
        raise ConsoleError(f"The team runtime could not complete {command}. Check the group status before retrying.")
