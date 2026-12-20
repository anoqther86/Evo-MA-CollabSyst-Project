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

from evo_ma.contracts import ArtifactRef, PreparedAction, canonical_json
from evo_ma.runtime.store import atomic_json
from evo_ma.runtime.fakes import _RoleDeadline, _RoleStepTimeout
from evo_ma.tools.git_publish import GitPublisher, _git_environment, validate_repository


def _git(directory, *args):
    try:
        result = subprocess.run(["git", "--literal-pathspecs", *args], cwd=directory, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True,
                                env=_git_environment(False))
    except subprocess.SubprocessError as exc:
        raise ValueError("Check the configured Git branch and pinned base in the local mirror.") from exc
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
    allow_new_files: bool = False

    def __post_init__(self):
        if (not isinstance(self.publisher, GitPublisher) or not re.fullmatch(r"[0-9a-f]{40}", self.base_sha)
                or not self.repository or self.repository.startswith("-") or not self.message.strip()
                or not self.branch or self.branch.startswith("-") or not self.destinations
                or type(self.allow_new_files) is not bool):
            raise ValueError("Invalid trusted Git release target")
        mirror = Path(self.base_mirror).resolve(strict=True)
        validate_repository(self.repository)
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
                "message": self.message, "destinations": dict(self.destinations),
                **({"allow_new_files": True} if self.allow_new_files else {})}

    def binding_hash(self):
        local = [self.binding(), str(self.publisher.publish_root), str(self.base_mirror)]
        return hashlib.sha256(canonical_json(local).encode()).hexdigest()

    def prepare(self, request, inputs, *, seconds):
        refs, files = [], {}
        for ref, contents in inputs:
            if len(contents) != 1:
                raise ValueError("Provide exactly one named artifact per release input")
            source, text = next(iter(contents.items()))
            name = self.destinations.get(source)
            if name is None or name in files:
                raise PermissionError("Artifact does not match a unique release destination")
            # Additions require a separately bound opt-in. The publisher also
            # checks each ancestor in the pinned checkout before copying.
            entry = _git(self.base_mirror, "ls-tree", "-z", self.base_sha, "--", name)
            regular = (entry.startswith((b"100644 blob ", b"100755 blob "))
                       and entry.partition(b"\t")[2] == name.encode() + b"\0")
            if not regular and (entry or not self.allow_new_files):
                raise ValueError("The pinned release target must be a tracked regular file")
            files[name] = text.encode("utf-8")
            ref = ArtifactRef.model_validate(ref)
            if ref.sha256 != hashlib.sha256(files[name]).hexdigest():
                raise ValueError("Artifact contents differ from the authorized version")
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
                prepared = self.publisher.prepare(src, list(files), self.repository, self.branch, self.base_sha,
                                                  self.message, allow_new_files=self.allow_new_files)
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
        if (saved["repository"] != self.repository or saved["base_sha"] != self.base_sha
                or saved["branch"] != self.branch or saved["message"] != self.message
                or not set(saved["paths"]).issubset(self.destinations.values())):
            raise PermissionError("Publication falls outside the configured target")
        self.publisher.verify_checkout(saved)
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
