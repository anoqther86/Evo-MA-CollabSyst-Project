"""Immutable, content-addressed artifact snapshots with explicit grants."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil

from evo_ma.contracts import ArtifactRef, RoleId


def _digest_files(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode("utf-8")); digest.update(b"\0")
        digest.update(files[name]); digest.update(b"\0")
    return digest.hexdigest()


class FileArtifactStore:
    """A role-bound view over on-disk immutable artifact versions."""

    def __init__(self, data_root: Path, workspace: Path, owner_agent: RoleId, scope_id: str) -> None:
        self.data_root, self.workspace = Path(data_root).resolve(), Path(workspace).resolve()
        self.owner_agent, self.scope_id = owner_agent, scope_id
        self.root = self.data_root / "artifacts"

    def export(self, paths: list[str]) -> ArtifactRef:
        if not paths:
            raise ValueError("An artifact requires at least one file.")
        files: dict[str, bytes] = {}
        for name in paths:
            rel = self._relative(name)
            source = (self.workspace / rel).resolve()
            if not source.is_file() or source.is_symlink():
                raise ValueError("Artifacts must be regular files in the bound workspace.")
            files[rel.as_posix()] = source.read_bytes()
        content_hash = _digest_files(files)
        artifact_id = "artifact-" + hashlib.sha256((self.owner_agent + "\0" + self.scope_id + "\0" + content_hash).encode()).hexdigest()[:24]
        version = 1
        target = self.root / artifact_id / str(version)
        target.mkdir(parents=True, exist_ok=True)
        for name, content in files.items():
            destination = target / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(content)
        manifest = {"owner": self.owner_agent, "scope_id": self.scope_id, "sha256": content_hash, "files": sorted(files), "recipients": []}
        self._manifest_path(target).write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
        return ArtifactRef(artifact_id=artifact_id, version=version, sha256=content_hash, media_type="application/vnd.evo-ma.artifact+json")

    def grant(self, ref: ArtifactRef, recipient: RoleId) -> None:
        target, manifest = self._verified(ref)
        if manifest["owner"] != self.owner_agent:
            raise PermissionError("Only the artifact owner may grant access.")
        if recipient not in manifest["recipients"]:
            manifest["recipients"].append(recipient)
            self._manifest_path(target).write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")

    def materialize(self, ref: ArtifactRef) -> dict[str, str]:
        target, manifest = self._verified(ref)
        if self.owner_agent != manifest["owner"] and self.owner_agent not in manifest["recipients"]:
            raise PermissionError("Artifact is not granted to this bound role.")
        result: dict[str, str] = {}
        for name in manifest["files"]:
            result[name] = (target / name).read_text(encoding="utf-8")
        return result

    def import_to_workspace(self, ref: ArtifactRef, destination: str = "inputs") -> list[str]:
        files = self.materialize(ref)
        base = self._relative(destination)
        written = []
        for name, content in files.items():
            output = (self.workspace / base / name).resolve()
            if self.workspace not in output.parents:
                raise ValueError("Artifact import escaped workspace.")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(content, encoding="utf-8")
            written.append(output.relative_to(self.workspace).as_posix())
        return written

    @staticmethod
    def _manifest_path(target: Path) -> Path:
        return target / "manifest.json"

    def _verified(self, ref: ArtifactRef) -> tuple[Path, dict]:
        target = self.root / ref.artifact_id / str(ref.version)
        manifest = json.loads(self._manifest_path(target).read_text(encoding="utf-8"))
        files = {name: (target / name).read_bytes() for name in manifest["files"]}
        if manifest["sha256"] != ref.sha256 or _digest_files(files) != ref.sha256:
            raise ValueError("Artifact manifest or content hash does not match its reference.")
        return target, manifest

    @staticmethod
    def _relative(value: str) -> PurePosixPath:
        path = PurePosixPath(value)
        if not value or "\\" in value or "\x00" in value or path.is_absolute() or ".." in path.parts or str(path) != value or ".git" in path.parts or any(p.startswith(".env") for p in path.parts):
            raise ValueError("Path must be normalized, workspace-relative, and exclude secrets and Git metadata.")
        return path
