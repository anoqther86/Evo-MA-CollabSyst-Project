"""Prepare and publish reviewed artifacts with an approval-bound content hash."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
from uuid import uuid4


class GitPublisher:
    """Trusted publisher; generated code never controls its command arguments."""

    def __init__(self, publish_root: Path) -> None:
        self.publish_root = Path(publish_root).resolve()

    def prepare(self, source_root: Path, paths: list[str], repository: str, branch: str, base_sha: str, message: str) -> dict:
        if not message or not all(isinstance(item, str) and item and not Path(item).is_absolute() and ".." not in Path(item).parts for item in paths):
            raise ValueError("Publication paths and message must be explicit and relative.")
        publication_id = "pub-" + uuid4().hex
        manifest = {"publication_id": publication_id, "status": "PREPARED", "repository": repository, "branch": branch,
                    "base_sha": base_sha, "paths": sorted(paths), "message": message}
        contents = []
        for item in manifest["paths"]:
            data = (Path(source_root).resolve() / item).read_bytes()
            contents.append((item, hashlib.sha256(data).hexdigest()))
        manifest["diff_hash"] = hashlib.sha256(json.dumps({"manifest": manifest, "files": contents}, sort_keys=True).encode()).hexdigest()
        target = self.publish_root / publication_id
        target.mkdir(parents=True, exist_ok=False)
        (target / "publication.json").write_text(json.dumps(manifest, sort_keys=True, indent=2), encoding="utf-8")
        return manifest

    def publish(self, publication_id: str, action_hash: str) -> dict:
        target = self.publish_root / publication_id
        manifest_path = target / "publication.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest["status"] != "PREPARED" or action_hash != manifest["diff_hash"]:
            raise PermissionError("Publication requires the current prepared action hash.")
        # The controller supplies a clean preconfigured worktree.  Hooks and all
        # user-provided Git config are disabled for each invocation.
        worktree = target / "worktree"
        if not worktree.is_dir():
            raise RuntimeError("Trusted publisher must create and validate a clean worktree before publish.")
        command = ["git", "-c", "core.hooksPath=/dev/null", "commit", "-m", manifest["message"]]
        completed = subprocess.run(command, cwd=worktree, capture_output=True, text=True, shell=False)
        if completed.returncode:
            manifest["status"] = "FAILED"; manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2), encoding="utf-8")
            raise RuntimeError("Git commit failed in trusted publication worktree.")
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=worktree, capture_output=True, text=True, check=True).stdout.strip()
        pushed = subprocess.run(["git", "push", "origin", f"HEAD:refs/heads/{manifest['branch']}"], cwd=worktree, capture_output=True, text=True)
        manifest["status"] = "PUSHED" if pushed.returncode == 0 else "UNKNOWN"
        manifest["commit_sha"] = commit
        manifest_path.write_text(json.dumps(manifest, sort_keys=True, indent=2), encoding="utf-8")
        return manifest
