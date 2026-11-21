"""Bind team artifacts and an authenticated human decision to C's GitPublisher."""

from dataclasses import dataclass
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from tempfile import TemporaryDirectory
from types import MappingProxyType
from urllib.parse import urlsplit

from evo_ma.contracts import PreparedAction, canonical_json
from evo_ma.runtime.store import atomic_json
from evo_ma.runtime.fakes import _RoleDeadline, _RoleStepTimeout
from evo_ma.tools.git_publish import GitPublisher


def _git(directory, *args):
    result = subprocess.run(["git", "--literal-pathspecs", *args], cwd=directory, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True,
                            env={"PATH": os.defpath, "GIT_TERMINAL_PROMPT": "0"})
    return result.stdout


@contextmanager
def _release_deadline(seconds):
    if seconds <= 0:
        raise TimeoutError("The publication time budget has expired")
    try:
        timer = _RoleDeadline(min(seconds, 60))
        with timer:
            if not timer.timer_enabled:
                raise RuntimeError("A bounded Git operation requires the controller's main thread on Linux")
            yield
    except _RoleStepTimeout as error:
        raise TimeoutError("The Git operation exceeded its time budget") from error


@dataclass(frozen=True)
class GitReleaseTarget:
    """Trusted startup configuration. The base mirror must contain the pinned remote commit."""

    publisher: GitPublisher
    repository: str
    branch: str
    base_sha: str
    base_mirror: Path
    destinations: dict[str, str]
    message: str

    def __post_init__(self):
        if (not isinstance(self.publisher, GitPublisher) or not re.fullmatch(r"[0-9a-f]{40}", self.base_sha)
                or not self.repository or self.repository.startswith("-") or not self.message.strip()
                or not self.branch or self.branch.startswith("-") or not self.destinations):
            raise ValueError("Invalid trusted Git release target")
        mirror = Path(self.base_mirror).resolve(strict=True)
        if not Path(self.repository).is_absolute():
            route = urlsplit(self.repository)
            if (route.scheme not in {"https", "ssh"} or not route.hostname or route.password or route.query
                    or route.fragment or (route.scheme == "https" and route.username)):
                raise ValueError("Use a trusted local repository path or a credential-free HTTPS/SSH URL")
        _git(mirror, "check-ref-format", "--branch", self.branch)
        object.__setattr__(self, "base_mirror", mirror)
        destinations = dict(self.destinations)
        if len(set(destinations.values())) != len(destinations):
            raise ValueError("Release destinations must be unique")
        for name in destinations.values():
            path = PurePosixPath(name)
            if not path.parts or path.is_absolute() or str(path) != name or any(
                    not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", part) for part in path.parts):
                raise ValueError("Invalid release destination")
        object.__setattr__(self, "destinations", MappingProxyType(destinations))

    def binding(self):
        return {"repository": self.repository, "branch": self.branch, "base_sha": self.base_sha,
                "author_name": self.publisher.author_name, "author_email": self.publisher.author_email,
                "message": self.message, "destinations": dict(self.destinations)}

    def binding_hash(self):
        local = [self.binding(), str(self.publisher.publish_root), str(self.base_mirror)]
        return hashlib.sha256(canonical_json(local).encode()).hexdigest()

    def prepare(self, request, inputs, *, seconds):
        refs, files = [], {}
        for ref, contents in inputs:
            source, text = next(iter(contents.items()))
            name = self.destinations.get(source)
            if name is None or name in files:
                raise PermissionError("Artifact does not match a unique release destination")
            # C's prepare uses git diff on tracked files. Check the trusted base
            # before any copy so the diff covers every file and symlinks are excluded.
            entry = _git(self.base_mirror, "ls-tree", "-z", self.base_sha, "--", name)
            if not entry.startswith((b"100644 blob ", b"100755 blob ")) or entry.partition(b"\t")[2] != name.encode() + b"\0":
                raise ValueError("The pinned release target must be a tracked regular file")
            files[name] = text.encode("utf-8")
            refs.append(ref)
        if not files:
            raise ValueError("The publication requires assigned artifact versions")
        with TemporaryDirectory(dir=self.publisher.publish_root) as directory:
            src = Path(directory)
            for name, data in files.items():
                target = src / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            with _release_deadline(seconds):
                prepared = self.publisher.prepare(src, list(files), self.repository, self.branch, self.base_sha, self.message)
        hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        if prepared["file_sha256"] != hashes:
            raise ValueError("Prepared bytes differ from the selected versions")
        return PreparedAction(action_ref="action-" + request.request_id, kind="publish", run_id=request.run_id,
            task_id=request.task_id, scope_id=request.scope_id, artifact_refs=refs, purpose=self.message,
            details={"target": self.binding(), "prepared": prepared})

    def publish(self, authorized, *, seconds):
        action = PreparedAction.model_validate(authorized)
        prepared = action.details["prepared"]
        publication = prepared["publication_id"]
        if (action.kind != "publish" or action.details["target"] != self.binding()
                or not re.fullmatch(r"pub-[0-9a-f]{32}", publication)):
            raise PermissionError("Deployment or prepared publication has changed")
        directory = self.publisher.publish_root / publication
        saved = json.loads((directory / "publication.json").read_bytes())
        if saved != prepared or saved["status"] != "PREPARED":
            raise PermissionError("Publication no longer matches its approval")
        checkout = directory / "worktree"
        # Verify the complete index, base, push URL, authorized paths, file bytes
        # and diff immediately before passing the original hash to C's publisher.
        if (_git(checkout, "rev-parse", "HEAD").decode().strip() != self.base_sha
                or _git(checkout, "remote", "get-url", "--push", "origin").decode().strip() != self.repository
                or _git(checkout, "diff", "--cached", "--name-only", "-z")
                or _git(checkout, "diff", "--binary", "--", *saved["paths"]).decode().strip() != saved["diff"]):
            raise PermissionError("Prepared checkout changed")
        for name, digest in saved["file_sha256"].items():
            path = checkout / name
            if (path.resolve() != path or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest):
                raise PermissionError("Prepared file bytes changed")
        # Exclusive and persistent across tasks/runs. An ambiguous push may have
        # reached the remote and requires explicit operator reconciliation.
        key = hashlib.sha256(canonical_json([self.repository, self.branch, self.base_sha]).encode()).hexdigest()
        claim = self.publisher.publish_root / (".team-publication-" + key + ".json")
        try:
            with claim.open("x") as handle:
                json.dump({"action_hash": action.action_hash, "status": "PUBLISHING"}, handle)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError as error:
            raise PermissionError("This pinned base already has a publication attempt") from error
        try:
            with _release_deadline(seconds):
                self.publisher.approve(publication, saved["action_hash"])
                receipt = self.publisher.publish(publication)
            status = receipt["status"] if receipt["status"] == "VERIFIED" else "UNKNOWN"
            commit = receipt.get("commit_sha")
            if status == "VERIFIED" and not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
                status = "UNKNOWN"
        except (OSError, RuntimeError, ValueError, IndexError, KeyError, subprocess.SubprocessError):
            status, commit = "UNKNOWN", None
        result = {"action_hash": action.action_hash, "publication_id": publication,
                  "status": status, "commit_sha": commit}
        atomic_json(claim, result)
        return result
