"""Approval-bound Git publication in a clean, disposable worktree."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
from urllib.parse import urlsplit
from uuid import uuid4


def _git_environment(authenticate: bool) -> dict[str, str]:
    # Only the trusted controller's network operations may use its configured
    # credential helper or SSH agent. Never propagate tokens, traces or askpass.
    keep = ["PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"]
    if authenticate:
        keep += ["HOME", "USERPROFILE", "XDG_CONFIG_HOME", "SSH_AUTH_SOCK", "LOCALAPPDATA", "APPDATA"]
    env = {key: os.environ[key] for key in keep if key in os.environ}
    if not authenticate:
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_SSH_COMMAND="ssh -o BatchMode=yes",
               GIT_ALLOW_PROTOCOL="https:ssh" if authenticate else "file")
    return env


def _run(args: list[str], cwd: Path, *, authenticate=False) -> str:
    completed = subprocess.run(
        ["git", "--literal-pathspecs", "-c", f"core.hooksPath={os.devnull}",
         "-c", "core.fsmonitor=false", "-c", "core.longpaths=true", "-c", "http.followRedirects=false", *args[1:]],
        cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, shell=False,
        env=_git_environment(authenticate),
    )
    if completed.returncode:
        raise RuntimeError(f"Git command failed: {' '.join(args[:2])}")
    return completed.stdout.decode("utf-8").rstrip("\n")


def validate_repository(repository: str) -> None:
    if not repository or repository.startswith(("//", "\\\\")) or any(ord(c) < 32 for c in repository):
        raise ValueError("Invalid publication repository")
    if not Path(repository).is_absolute():
        route = urlsplit(repository)
        if (route.scheme not in {"https", "ssh"} or not route.hostname or route.password is not None
                or route.query or route.fragment or (route.scheme == "https" and route.username is not None)):
            raise ValueError("Use a trusted local repository path or a credential-free HTTPS/SSH URL")


def _diff(worktree: Path, *, staged=False) -> str:
    # Compare the whole candidate, including additions, without invoking drivers.
    return _run(["git", "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames",
                 "--ita-invisible-in-index", "--binary", *(["--cached"] if staged else []), "--"], worktree)


def _manifest_hash(manifest: dict) -> str:
    body = {**manifest, "status": "PREPARED"}
    body.pop("action_hash", None)
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


class GitPublisher:
    """Prepare an exact diff and publish one approved fast-forward from the pinned base."""

    def __init__(self, publish_root: Path, *, author_name: str, author_email: str) -> None:
        if not author_name.strip() or "@" not in author_email:
            raise ValueError("A trusted Git author name and email are required.")
        self.publish_root = Path(publish_root).resolve()
        self.publish_root.mkdir(parents=True, exist_ok=True)
        self.author_name, self.author_email = author_name, author_email

    def prepare(self, source_root: Path, paths: list[str], repository: str,
                branch: str, base_sha: str, message: str, *, allow_new_files: bool = False) -> dict:
        source_root = Path(source_root).resolve()
        validate_repository(repository)
        if (not branch or branch.startswith("-") or not re.fullmatch(r"[0-9a-f]{40}", base_sha)
                or not message or not paths or type(allow_new_files) is not bool):
            raise ValueError("Repository, branch, base SHA, message and paths are required.")
        normalized = [self._relative(item) for item in paths]
        if len(set(normalized)) != len(normalized):
            raise ValueError("Publication paths must be unique.")
        publication_id = "pub-" + uuid4().hex
        target, worktree = self.publish_root / publication_id, self.publish_root / publication_id / "worktree"
        target.mkdir(parents=True, exist_ok=False)
        try:
            remote = not Path(repository).is_absolute()
            _run(["git", "check-ref-format", "refs/heads/" + branch], target)
            if remote and _run(["git", "ls-remote", "--get-url", repository], target, authenticate=True) != repository:
                raise PermissionError("Git configuration remaps the publication repository")
            _run(["git", "clone", "--no-local", "--no-checkout", "--branch", branch,
                  "--single-branch", "--", repository, str(worktree)], target, authenticate=remote)
            actual_base = _run(["git", "rev-parse", "HEAD"], worktree)
            if actual_base != base_sha:
                raise ValueError("Remote branch no longer matches the requested base SHA.")
            _run(["git", "checkout", "--detach", base_sha], worktree)
            additions = []
            for relative in normalized:
                source = source_root / relative
                if source.resolve() != source or not source.is_file():
                    raise ValueError("Publication source must be a regular file under source_root.")
                destination = worktree / relative
                if destination.resolve() != destination:
                    raise ValueError("Publication path follows a symlink")
                entry = _run(["git", "ls-tree", "-z", base_sha, "--", relative], worktree)
                if entry:
                    if not entry.startswith(("100644 blob ", "100755 blob ")) or not destination.is_file():
                        raise ValueError("Publication target must be a regular file")
                elif allow_new_files and not destination.exists():
                    for parent in PurePosixPath(relative).parents:
                        if parent == PurePosixPath("."):
                            break
                        tree = _run(["git", "ls-tree", "-z", base_sha, "--", str(parent)], worktree)
                        if tree and not tree.startswith("040000 tree "):
                            raise ValueError("Publication parent is not a regular directory")
                    additions.append(relative)
                else:
                    raise ValueError("Publication target must be tracked")
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
            if additions:
                _run(["git", "add", "--intent-to-add", "--", *additions], worktree)
            diff = _diff(worktree)
            if not diff:
                raise ValueError("Prepared publication contains no changes.")
            manifest = {
                "publication_id": publication_id, "status": "PREPARED", "repository": repository,
                "branch": branch, "base_sha": base_sha, "paths": normalized, "message": message,
                "file_sha256": {item: hashlib.sha256((worktree / item).read_bytes()).hexdigest() for item in normalized},
                "diff": diff,
            }
            manifest["action_hash"] = _manifest_hash(manifest)
            self._save(target, manifest)
            return manifest.copy()
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise

    def approve(self, publication_id: str, action_hash: str) -> dict:
        target, manifest = self._load(publication_id)
        if (manifest["status"] != "PREPARED" or action_hash != manifest["action_hash"]
                or action_hash != _manifest_hash(manifest)):
            raise PermissionError("Approval must match the current prepared action hash.")
        manifest["status"] = "APPROVED"
        self._save(target, manifest)
        return manifest.copy()

    def verify_checkout(self, manifest: dict) -> None:
        if not re.fullmatch(r"pub-[0-9a-f]{32}", manifest["publication_id"]):
            raise ValueError("Invalid publication ID.")
        worktree = self.publish_root / manifest["publication_id"] / "worktree"
        repository = manifest["repository"]
        validate_repository(repository)
        remote = not Path(repository).is_absolute()
        if (worktree.resolve() != worktree or manifest["action_hash"] != _manifest_hash(manifest)
                or _run(["git", "rev-parse", "HEAD"], worktree) != manifest["base_sha"]
                or _run(["git", "remote", "get-url", "--all", "origin"], worktree, authenticate=remote) != repository
                or _run(["git", "remote", "get-url", "--push", "--all", "origin"], worktree, authenticate=remote) != repository
                or _diff(worktree, staged=True) or _diff(worktree) != manifest["diff"]):
            raise PermissionError("Prepared checkout changed")
        for name, digest in manifest["file_sha256"].items():
            path = worktree / self._relative(name)
            if path.resolve() != path or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise PermissionError("Prepared file bytes changed")

    def publish(self, publication_id: str) -> dict:
        target, manifest = self._load(publication_id)
        if manifest["status"] != "APPROVED":
            raise PermissionError("Publication has not been approved.")
        worktree = target / "worktree"
        self.verify_checkout(manifest)
        remote = not Path(manifest["repository"]).is_absolute()
        ref = "refs/heads/" + manifest["branch"]
        if _run(["git", "ls-remote", "origin", ref], worktree, authenticate=remote) != manifest["base_sha"] + "\t" + ref:
            raise PermissionError("Remote branch changed after preparation")
        _run(["git", "add", "--", *manifest["paths"]], worktree)
        if _diff(worktree, staged=True) != manifest["diff"]:
            raise PermissionError("Staged changes differ from approval")
        for name in manifest["paths"]:
            if _run(["git", "rev-parse", "--verify", ":" + name], worktree) != _run(
                    ["git", "hash-object", "--no-filters", "--", name], worktree):
                raise PermissionError("Git altered the approved file bytes")
        _run(["git", "-c", f"user.name={self.author_name}",
              "-c", f"user.email={self.author_email}", "commit", "-m", manifest["message"]], worktree)
        commit = _run(["git", "rev-parse", "HEAD"], worktree)
        # A lease alone can allow history rewrites. Prove this commit advances
        # the approved parent by exactly one step and push that immutable ID.
        if _run(["git", "show", "-s", "--format=%P", commit], worktree) != manifest["base_sha"]:
            raise PermissionError("The approved base must be the only parent of the release commit.")
        manifest.update(status="COMMITTED", commit_sha=commit)
        self._save(target, manifest)
        try:
            # Check the old SHA at push time too, including deletion or rewind
            # between ls-remote and push. Never infer a lease from a tracking ref.
            expected = "--force-with-lease=" + ref + ":" + manifest["base_sha"]
            _run(["git", "push", "--no-follow-tags", "--recurse-submodules=no", expected, "origin", commit + ":" + ref],
                 worktree, authenticate=remote)
            manifest["status"] = "PUSHED"
            self._save(target, manifest)
            actual = _run(["git", "ls-remote", "origin", ref], worktree, authenticate=remote)
        except RuntimeError:
            manifest["status"] = "UNKNOWN"
            self._save(target, manifest)
            return manifest.copy()
        manifest["status"] = "VERIFIED" if actual == commit + "\t" + ref else "UNKNOWN"
        self._save(target, manifest)
        return manifest.copy()

    def _load(self, publication_id: str) -> tuple[Path, dict]:
        if not re.fullmatch(r"pub-[0-9a-f]{32}", publication_id):
            raise ValueError("Invalid publication ID.")
        target = self.publish_root / publication_id
        manifest = json.loads((target / "publication.json").read_text(encoding="utf-8"))
        if publication_id != manifest["publication_id"]:
            raise PermissionError("Publication identity changed")
        return target, manifest

    @staticmethod
    def _save(target: Path, value: dict) -> None:
        (target / "publication.json").write_text(
            json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8"
        )

    @staticmethod
    def _relative(value: str) -> str:
        path = PurePosixPath(value)
        if (not path.parts or "\\" in value or ":" in value or path.is_absolute() or ".." in path.parts
                or any(part.lower().rstrip(" .") == ".git" for part in path.parts) or str(path) != value):
            raise ValueError("Publication paths must be normalized and repository-relative.")
        return value
