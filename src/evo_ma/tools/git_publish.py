"""Approval-bound Git publication in a clean, disposable worktree."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
from uuid import uuid4


def _run(args: list[str], cwd: Path) -> str:
    completed = subprocess.run(
        args, cwd=cwd, text=True, capture_output=True, shell=False,
        env={"PATH": os.environ.get("PATH", ""), "GIT_TERMINAL_PROMPT": "0"},
    )
    if completed.returncode:
        raise RuntimeError(f"Git command failed: {' '.join(args[:2])}")
    return completed.stdout.strip()


class GitPublisher:
    """Prepare an exact diff, bind approval to it, then push without force."""

    def __init__(self, publish_root: Path, *, author_name: str, author_email: str) -> None:
        if not author_name.strip() or "@" not in author_email:
            raise ValueError("A trusted Git author name and email are required.")
        self.publish_root = Path(publish_root).resolve()
        self.publish_root.mkdir(parents=True, exist_ok=True)
        self.author_name, self.author_email = author_name, author_email

    def prepare(self, source_root: Path, paths: list[str], repository: str,
                branch: str, base_sha: str, message: str) -> dict:
        source_root = Path(source_root).resolve()
        if not repository or not branch or not base_sha or not message or not paths:
            raise ValueError("Repository, branch, base SHA, message and paths are required.")
        normalized = [self._relative(item) for item in paths]
        if len(set(normalized)) != len(normalized):
            raise ValueError("Publication paths must be unique.")
        publication_id = "pub-" + uuid4().hex
        target, worktree = self.publish_root / publication_id, self.publish_root / publication_id / "worktree"
        target.mkdir(parents=True, exist_ok=False)
        try:
            _run(["git", "-c", f"core.hooksPath={os.devnull}", "-c", "protocol.file.allow=always", "clone", "--no-local", "--branch", branch,
                  "--single-branch", repository, str(worktree)], target)
            actual_base = _run(["git", "rev-parse", "HEAD"], worktree)
            if actual_base != base_sha:
                raise ValueError("Remote branch no longer matches the requested base SHA.")
            for relative in normalized:
                source = (source_root / relative).resolve()
                if source_root not in source.parents or not source.is_file() or source.is_symlink():
                    raise ValueError("Publication source must be a regular file under source_root.")
                destination = worktree / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
            diff = _run(["git", "diff", "--binary", "--", *normalized], worktree)
            if not diff:
                raise ValueError("Prepared publication contains no changes.")
            manifest = {
                "publication_id": publication_id, "status": "PREPARED", "repository": repository,
                "branch": branch, "base_sha": base_sha, "paths": normalized, "message": message,
                "file_sha256": {item: hashlib.sha256((worktree / item).read_bytes()).hexdigest() for item in normalized},
                "diff": diff,
            }
            manifest["action_hash"] = hashlib.sha256(
                json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()
            self._save(target, manifest)
            return manifest.copy()
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise

    def approve(self, publication_id: str, action_hash: str) -> dict:
        target, manifest = self._load(publication_id)
        if manifest["status"] != "PREPARED" or action_hash != manifest["action_hash"]:
            raise PermissionError("Approval must match the current prepared action hash.")
        manifest["status"] = "APPROVED"
        self._save(target, manifest)
        return manifest.copy()

    def publish(self, publication_id: str) -> dict:
        target, manifest = self._load(publication_id)
        if manifest["status"] != "APPROVED":
            raise PermissionError("Publication has not been approved.")
        worktree = target / "worktree"
        _run(["git", "-c", f"core.hooksPath={os.devnull}", "add", "--", *manifest["paths"]], worktree)
        _run(["git", "-c", f"core.hooksPath={os.devnull}", "-c", f"user.name={self.author_name}",
              "-c", f"user.email={self.author_email}", "commit", "-m", manifest["message"]], worktree)
        commit = _run(["git", "rev-parse", "HEAD"], worktree)
        manifest.update(status="COMMITTED", commit_sha=commit)
        self._save(target, manifest)
        pushed = subprocess.run(
            ["git", "push", "origin", f"HEAD:refs/heads/{manifest['branch']}"], cwd=worktree,
            text=True, capture_output=True, shell=False,
            env={"PATH": os.environ.get("PATH", ""), "GIT_TERMINAL_PROMPT": "0"},
        )
        if pushed.returncode:
            manifest["status"] = "UNKNOWN"
            self._save(target, manifest)
            return manifest.copy()
        manifest["status"] = "PUSHED"
        self._save(target, manifest)
        remote = _run(["git", "ls-remote", "origin", f"refs/heads/{manifest['branch']}"], worktree).split()[0]
        manifest["status"] = "VERIFIED" if remote == commit else "UNKNOWN"
        self._save(target, manifest)
        return manifest.copy()

    def _load(self, publication_id: str) -> tuple[Path, dict]:
        if not publication_id.startswith("pub-") or not publication_id[4:].isalnum():
            raise ValueError("Invalid publication ID.")
        target = self.publish_root / publication_id
        return target, json.loads((target / "publication.json").read_text(encoding="utf-8"))

    @staticmethod
    def _save(target: Path, value: dict) -> None:
        (target / "publication.json").write_text(
            json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8"
        )

    @staticmethod
    def _relative(value: str) -> str:
        path = PurePosixPath(value)
        if not value or "\\" in value or path.is_absolute() or ".." in path.parts or ".git" in path.parts or str(path) != value:
            raise ValueError("Publication paths must be normalized and repository-relative.")
        return value
