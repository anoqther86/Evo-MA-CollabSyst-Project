"""Bind teammate file, artifact, search and memory services to trusted task inputs."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import mimetypes
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from types import MappingProxyType
import time

from evo_ma.agents.local_materials import local_material_context
from evo_ma.agents.requirements import requirement_fingerprint
from evo_ma.agents.researcher.handoff import LOCAL_GAP_CHAR_LIMIT, DEFAULT_GAP_CHAR_LIMIT, validate_handoff
from evo_ma.agents.researcher.proposal_audit import AUDIT_VERSION, audit_source_fingerprint
from evo_ma.agents.researcher.v3 import _latest_mutable_hash
from evo_ma.agents.researcher.v2 import validate_claims
from evo_ma.artifacts.store import FileArtifactStore
from evo_ma.contracts import ArtifactRef, BoundToolRequest, ErrorInfo, TaskInput, ToolResult
from evo_ma.memory.store import JsonlBoundMemoryStore
from evo_ma.runtime.store import atomic_json
from evo_ma.tools.files import WorkspaceFiles
from evo_ma.tools.research_search import ResearchSearchTools
from .code_runner import verified_assertion_failures


def _id(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _safe_relative(name):
    rel = FileArtifactStore._relative(name)
    if not rel.parts or any(part.startswith(".") for part in rel.parts) or name == "manifest.json":
        raise ValueError("Expected a visible, non-reserved workspace file.")
    return rel


def _media(name):
    special = {".py": "text/x-python", ".md": "text/markdown", ".html": "text/html", ".txt": "text/plain"}
    return special.get(Path(name).suffix.lower()) or mimetypes.guess_type(name)[0] or "text/plain"


class PhaseToolGateway:
    """Only the trusted dispatcher binds tasks, approves scoped grants and inspects outputs."""

    real_artifacts = True
    isolation_verified = False

    def __init__(self, data_dir, *, network=False, search=None, code_runner=None,
                 local_policy_hash=None, publication_target=None):
        self.data_dir = Path(data_dir).resolve()
        self.root = self.data_dir / "integration-tools"
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        # The deployment operator supplies this backend only after a platform probe.
        # It receives verified file content, never framework paths or service credentials.
        self.code_runner = code_runner if (getattr(code_runner, "isolation_verified", False) is True
            and isinstance(getattr(code_runner, "verification_id", None), str)
            and code_runner.verification_id.strip() and callable(getattr(code_runner, "run_snapshot", None))) else None
        self.bound = {}
        self.publication_target = publication_target
        self.prepared_publications = {}
        self.claim_publication = None
        self.contexts = {}
        self.search = (search or ResearchSearchTools()) if network and local_policy_hash is None else None
        self.local_policy_hash = local_policy_hash

    def catalog(self, role):
        tools = ["files.read", "artifacts.import"]
        if role != "reviewer":
            tools += ["files.write", "files.delete", "artifacts.export"]
        if self.search is not None and role in {"researcher", "reviewer"}:
            tools += ["search.query", "search.fetch"]
        if self.publication_target is not None and role == "coder":
            tools += ["git.prepare", "git.publish"]
        if self.code_runner is not None and role in {"coder", "reviewer"}:
            tools.append("code.test")
            if role == "coder":
                tools.append("code.run")
        return tools

    def bind_task(self, task, *, context=None):
        task = TaskInput.model_validate(task)
        key = task.run_id, task.task_id, task.scope_id, task.assigned_agent
        self.bound[key] = {ref.model_dump_json() for ref in task.inputs}
        if context is not None:
            for obs in context.observations:
                # The dispatcher's notification identifies a completed child.
                # A message/resume_state containing the same JSON confers no access.
                if (obs.type in {"child", "dependency"} and obs.status == "success"
                        and obs.payload.get("status") == "DONE" and obs.payload.get("task_id")
                        and obs.payload["task_id"] != task.task_id):
                    for raw in obs.payload.get("artifact_refs", []):
                        ref = ArtifactRef.model_validate(raw)
                        self._version(ref, task.scope_id)
                        self.bound[key].add(ref.model_dump_json())
                    continue
                if (obs.type != "tool" or obs.status != "success" or not obs.evidence_event_ids
                        or not obs.payload.get("ok") or obs.payload.get("request_id") != obs.request_id
                        or obs.payload.get("data", {}).get("tool_name") != "artifacts.export"):
                    continue
                for raw in obs.payload.get("artifact_refs", []):
                    ref = ArtifactRef.model_validate(raw)
                    manifest, _ = self._version(ref, task.scope_id)
                    if manifest["owner"] == task.assigned_agent:
                        self.bound[key].add(ref.model_dump_json())
        self.contexts[key] = (task, context)

    def memory_for(self, role, scope_id, *, task_id="retrieval", evidence_event_ids=(),
                   source_artifacts=(), read_only=True):
        return JsonlBoundMemoryStore(self.root, role, scope_id, source_task_id=task_id,
            evidence_event_ids=evidence_event_ids, source_artifacts=source_artifacts, read_only=read_only)

    def _workspace(self, request):
        # The same actor may have concurrent tasks in separate runs or groups.
        directory = self.root / "workspaces" / _id(request.scope_id, request.run_id, request.task_id, request.caller)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        return directory

    @contextmanager
    def _locked(self):
        with (self.root / "artifacts.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _index(self, artifact_id):
        # String IDs never become directory components.
        return self.root / "versions" / (_id(artifact_id) + ".json")

    def _version(self, ref, scope_id):
        ref = ArtifactRef.model_validate(ref)
        idx = self._index(ref.artifact_id)
        if not idx.is_file():
            raise FileNotFoundError("Unknown immutable artifact.")
        manifest = json.loads(idx.read_text(encoding="utf-8"))
        rows = manifest["versions"]
        if ref.version > len(rows) or rows[ref.version-1]["ref"] != ref.model_dump(mode="json"):
            raise ValueError("VERSION_CONFLICT")
        row = rows[ref.version-1]
        if scope_id not in row["scopes"]:
            raise PermissionError("Artifact version is outside the bound group.")
        return manifest, row

    def authorize_scope(self, ref, source_scope, target_scope):
        with self._locked():
            ref = ArtifactRef.model_validate(ref)
            manifest, row = self._version(ref, source_scope)
            if target_scope not in row["scopes"]:
                row["scopes"].append(target_scope)
                atomic_json(self._index(ref.artifact_id), manifest)

    def inspect(self, ref, scope_id):
        """Control-plane view of exact UTF-8 file bytes, independently hash checked."""
        ref = ArtifactRef.model_validate(ref)
        with self._locked():
            manifest, row = self._version(ref, scope_id)
            bundle = ArtifactRef.model_validate(row["bundle"])
            store = FileArtifactStore(self.root, self.root, manifest["owner"], manifest["origin_scope"])
            # FileArtifactStore validates the bundle digest (names + bytes).
            target, _ = store._verified(bundle)
            name = manifest["path"]
            raw = (target / _safe_relative(name)).read_bytes()
            if hashlib.sha256(raw).hexdigest() != ref.sha256:
                raise ValueError("VERSION_CONFLICT")
            return {name: raw.decode("utf-8")}

    def supplied_file(self, run_id, scope, name, text, kind):
        """Publish exact requester bytes separately from every agent's writable files."""
        rel = _safe_relative(name)
        raw = text.encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        ref = ArtifactRef(artifact_id="input-" + _id(run_id, scope, kind, name, digest)[:32],
                          version=1, sha256=digest, media_type=_media(name))
        with self._locked(), TemporaryDirectory(dir=self.root) as temp:
            path = Path(temp) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            bundle = FileArtifactStore(self.root, Path(temp), "human", scope).export([name])
            row = {"ref": ref.model_dump(), "bundle": bundle.model_dump(), "scopes": [scope]}
            atomic_json(self._index(ref.artifact_id), {"owner": "human", "origin_scope": scope,
                        "path": name, "versions": [row]})
        return ref.model_dump()

    def _export(self, request, workspace, names):
        for name in names:
            self._file(workspace, name, require=True)
        refs = []
        with self._locked():
            store = FileArtifactStore(self.root, workspace, request.caller, request.scope_id)
            for name in names:
                raw = (workspace / name).read_bytes()
                raw.decode("utf-8")
                digest = hashlib.sha256(raw).hexdigest()
                artifact_id = "file-" + _id(request.scope_id, request.caller, request.run_id, request.task_id, name)[:32]
                idx = self._index(artifact_id)
                manifest = (json.loads(idx.read_text()) if idx.exists() else
                            {"owner": request.caller, "origin_scope": request.scope_id, "path": name, "versions": []})
                versions = manifest["versions"]
                if versions and versions[-1]["ref"]["sha256"] == digest:
                    refs.append(ArtifactRef.model_validate(versions[-1]["ref"]))
                    continue
                bundle = store.export([name])
                ref = ArtifactRef(artifact_id=artifact_id, version=len(versions)+1, sha256=digest, media_type=_media(name))
                versions.append({"ref": ref.model_dump(mode="json"), "bundle": bundle.model_dump(mode="json"),
                                 "scopes": [request.scope_id]})
                atomic_json(idx, manifest)
                refs.append(ref)
        return refs

    @staticmethod
    def _file(workspace, name, *, require=False):
        rel = _safe_relative(name)
        cur = workspace
        for part in rel.parts:
            cur = cur / part
            if cur.is_symlink():
                raise PermissionError("Symbolic links are outside workspace policy.")
        if require and not cur.is_file():
            raise FileNotFoundError("Workspace file does not exist.")
        if cur.exists() and (not cur.is_file() or cur.stat().st_size > 1024*1024):
            raise ValueError("Expected a regular file of at most one MiB.")
        return cur

    def _search(self, request):
        # B's discovery registry maps returned source IDs to URLs. After restart
        # restore only those rows actually issued by this gateway to this task.
        token = (request.run_id, request.caller, request.scope_id)
        index = self.root / "discovery" / (_id(*token, request.task_id) + ".json")
        if not isinstance(self.search, ResearchSearchTools):
            return self.search.execute(request)
        rows = json.loads(index.read_text()) if index.is_file() else {}
        self.search.sources = {(token, name): row for name, row in rows.items()}
        receipt = self.search.execute(request)
        if receipt.ok:
            rows = {sid: row for (binding, sid), row in self.search.sources.items() if binding == token}
            atomic_json(index, rows)
        return receipt

    def _research_write_evidence(self, key, text):
        task, context = self.contexts[key]
        if context is None or task.assigned_agent != "researcher":
            return {}
        actor = next((r for r in context.scenario.get("actors", []) if r["slot"] == "researcher"), {})
        if actor.get("implementation", "researcher") != "researcher":
            return {}
        local = self.local_policy_hash is not None
        if local:
            context = local_material_context(task, context)
        claims = validate_claims(context.resume_state.get("claims"), text, context)
        evidence = {"validated_claims": claims}
        handoff = validate_handoff(context.resume_state.get("handoff"), task,
                                   gap_char_limit=LOCAL_GAP_CHAR_LIMIT if local else DEFAULT_GAP_CHAR_LIMIT)
        if handoff is not None:
            evidence["validated_handoff"] = handoff
        if local:
            stamp = context.resume_state.get("proposal_audit")
            expected = {"verdict": "pass", "critic_version": AUDIT_VERSION,
                        "evidence_policy_fingerprint": self.local_policy_hash,
                        "requirements_fingerprint": requirement_fingerprint(task, context),
                        "source_fingerprint": audit_source_fingerprint(context),
                        "report_sha256": hashlib.sha256(text.encode()).hexdigest()}
            if not isinstance(stamp, dict) or any(stamp.get(k) != v for k, v in expected.items()):
                raise ValueError("The audited write does not match its sources, requirements or bytes.")
            evidence["validated_proposal_audit"] = expected
        return evidence

    def _input(self, args, key):
        ref = ArtifactRef.model_validate(args.get("artifact_ref", args.get("ref")))
        if ref.model_dump_json() not in self.bound[key]:
            raise PermissionError("Exact artifact version was not assigned to this task.")
        return ref, self.inspect(ref, key[2])

    def _read_input(self, args, key):
        raw = args.get("artifact_ref", args.get("ref"))
        if isinstance(raw, str):
            # Only inspect the references already granted to this exact task.
            pinned = (json.loads(value) for value in self.bound[key])
            matches = [ref for ref in pinned if ref["artifact_id"] == raw]
            if not matches:
                raise PermissionError("The requested artifact was not assigned")
            if len(matches) != 1:
                raise ValueError("VERSION_CONFLICT")
            raw = matches[0]
        return self._input({"artifact_ref": raw}, key)

    def _edit_content(self, args, key, files):
        edit = args["edit"]
        if ("content" in args or not isinstance(edit, dict) or set(edit) != {"old", "new"}
                or not isinstance(edit["old"], str) or not edit["old"] or not isinstance(edit["new"], str)):
            raise ValueError("Invalid literal edit")
        base = args.get("base_ref")
        if base is not None:
            if args.get("mode", "create") != "create":
                raise ValueError("An assigned base is only valid when creating a new file")
            pinned, existing = self._input({"artifact_ref": base}, key)
            supplied_hash = args.get("expected_hash", args.get("expected_sha256"))
            if supplied_hash is not None and supplied_hash != pinned.sha256:
                raise ValueError("VERSION_CONFLICT")
            original = next(iter(existing.values()))
        else:
            if args.get("mode") != "update":
                raise ValueError("An existing workspace file requires update mode")
            prior = files.read(args["path"])
            if prior["truncated"] or args.get("expected_hash", args.get("expected_sha256")) != prior["sha256"]:
                raise ValueError("VERSION_CONFLICT")
            original = prior["text"]
            if hashlib.sha256(original.encode()).hexdigest() != prior["sha256"]:
                raise ValueError("Literal edits require UTF-8 text")
        location = original.find(edit["old"])
        if location < 0 or original.rfind(edit["old"]) != location:
            raise ValueError("Edit must match one literal location")
        return original.replace(edit["old"], edit["new"], 1)

    def _code(self, request, key):
        args = request.arguments
        proposed = args.get("artifact_refs", [])
        if not isinstance(proposed, list):
            raise ValueError("artifact_refs must be a list.")
        if "artifact_ref" in args:
            proposed = [args["artifact_ref"], *proposed]
        if not 1 <= len(proposed) <= 16:
            raise ValueError("Execution requires explicit pinned artifact versions.")
        if set(args) - {"artifact_ref", "artifact_refs", "suite", "entry", "timeout_s"}:
            raise ValueError("Unknown pinned execution argument.")
        files, refs = {}, []
        for raw in proposed:
            ref, content = self._input({"ref": raw}, key)
            for name, text in content.items():
                if name in files:
                    raise ValueError("Duplicate path in execution snapshot.")
                files[name] = text.encode()
            refs.append(ref)
        if request.tool_name == "code.test" and args.get("suite", "public") != "public":
            raise ValueError("Only a trusted public test suite is admitted.")
        if request.tool_name == "code.run" and args.get("entry") not in files:
            raise ValueError("Entry must identify one of the pinned files.")
        timeout = args.get("timeout_s", 60)
        if type(timeout) is not int or not 1 <= timeout <= 120:
            raise ValueError("Execution timeout must be in 1..120 seconds.")
        result = ToolResult.model_validate(self.code_runner.run_snapshot(request, MappingProxyType(files)))
        if result.request_id != request.request_id or result.artifact_refs:
            raise ValueError("Mismatched execution receipt.")
        # The fixed runner attests to executing these bytes; independent tests
        # still need a positive test count, exit code and public suite result.
        data = {k: result.data[k] for k in ("exit_code", "passed", "tests_run", "output", "suite_hashes") if k in result.data}
        if result.ok and not result.truncated and request.tool_name == "code.test":
            failures = verified_assertion_failures(result.data)
            if failures:
                data["assertion_failures"] = failures
        if result.ok and type(data.get("exit_code")) is not int:
            raise ValueError("Execution receipt is missing an exit status.")
        data.update(tool_name=request.tool_name, artifact_refs=[r.model_dump(mode="json") for r in refs],
                    sandbox_verification_id=self.code_runner.verification_id)
        if len(refs) == 1:
            data["source_sha256"] = refs[0].sha256
        return result.model_copy(update={"data": data})

    def execute(self, request):
        request = BoundToolRequest.model_validate(request)
        started = time.monotonic()
        key = request.run_id, request.task_id, request.scope_id, request.caller
        tool, args = request.tool_name, request.arguments
        def result(data=None, *, refs=(), err=None, truncated=False):
            return ToolResult(request_id=request.request_id, ok=err is None,
                data={"tool_name": tool, **(data or {})}, artifact_refs=list(refs), error=err,
                truncated=truncated, elapsed_ms=(time.monotonic()-started)*1000)
        try:
            if key not in self.bound:
                raise PermissionError("Tool request does not match a trusted task binding.")
            if tool in {"code.test", "code.run"} and self.code_runner is None:
                return result(err=ErrorInfo(code="SANDBOX_UNAVAILABLE", message="A verified execution sandbox is required."))
            if tool not in self.catalog(request.caller):
                raise PermissionError("Tool is not enabled for this role.")
            if tool == "git.prepare":
                refs = args.get("artifact_refs")
                if set(args) != {"artifact_refs"} or not isinstance(refs, list) or not 1 <= len(refs) <= 16:
                    raise ValueError("Select 1 to 16 authorized artifact versions")
                inputs = [self._input({"ref": ref}, key) for ref in refs]
                seconds = self.contexts[key][1].remaining_budget.remaining_seconds
                action = self.publication_target.prepare(request, inputs, seconds=seconds)
                self.prepared_publications[request.request_id] = action
                return result({"action_ref": action.action_ref, "status": "PREPARED"})
            if tool == "git.publish":
                if (set(args) - {"action_ref"} or ("action_ref" in args and not isinstance(args["action_ref"], str))
                        or self.claim_publication is None):
                    raise PermissionError("Publication requires a controller-approved action")
                authorized = self.claim_publication(request, args.get("action_ref"))
                seconds = self.contexts[key][1].remaining_budget.remaining_seconds
                published = self.publication_target.publish(authorized, seconds=seconds)
                error = (None if published["status"] == "VERIFIED" else ErrorInfo(
                    code="PUBLICATION_UNKNOWN", message="Remote outcome unknown; reconcile before further publication."))
                return result(published, err=error)
            if tool in {"code.test", "code.run"}:
                return self._code(request, key)
            if tool.startswith("search."):
                return self._search(request)
            workspace = self._workspace(request)
            files = WorkspaceFiles(workspace)
            if tool == "artifacts.export":
                # Some scenario personas use the single-file form from files.read/write.
                # Normalize it only when the canonical list is absent.
                names = args["paths"] if "paths" in args else [args.get("path")]
                if (not isinstance(names, list) or not 1 <= len(names) <= 16
                        or not all(isinstance(name, str) and name.strip() for name in names)
                        or len(set(names)) != len(names)):
                    return result(err=ErrorInfo(code="TOOL_ERROR", recoverable=True,
                        message='Use artifacts.export with {"paths":["relative/name.md"]}; '
                                'provide 1 to 16 distinct workspace file names.'))
                refs = self._export(request, workspace, names)
                rows = [r.model_dump(mode="json") for r in refs]
                return result({"paths": names, "file_sha256": dict(zip(names, [r.sha256 for r in refs])),
                               "artifact_refs": rows,
                               **({"artifact_ref": rows[0]} if len(rows)==1 else {})}, refs=refs)
            if tool == "artifacts.import":
                ref, content = self._input(args, key)
                destination = args.get("destination", "inputs/" + ref.artifact_id + "/v" + str(ref.version))
                base = Path(".") if request.caller == "coder" and destination == "." else _safe_relative(destination)
                paths = []
                with self._locked():
                    for name, text in content.items():
                        dest = (base / name).as_posix()
                        target = self._file(workspace, dest)
                        raw = text.encode("utf-8")
                        if target.exists():
                            if target.read_bytes() != raw:
                                raise ValueError("VERSION_CONFLICT")
                        else:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with NamedTemporaryFile(dir=target.parent, prefix=".import-") as staged:
                                staged.write(raw)
                                staged.flush()
                                os.link(staged.name, target)
                        paths.append(dest)
                return result({"paths": paths, "artifact_ref": ref.model_dump(mode="json")})
            if tool == "files.read":
                limit = args.get("limit", args.get("max_bytes", 65536))
                if type(limit) is not int or not 1 <= limit <= 262144:
                    raise ValueError("Read limit must be between 1 and 262144 bytes.")
                if args.get("artifact_ref") is not None or args.get("ref") is not None:
                    try:
                        ref, content = self._read_input(args, key)
                    except ValueError as error:
                        code = "VERSION_CONFLICT" if str(error) == "VERSION_CONFLICT" else "TOOL_ERROR"
                        return result(err=ErrorInfo(code=code, recoverable=True,
                            message="Use the exact assigned artifact_ref with artifact_id, version, sha256 and media_type."))
                    name, text = next(iter(content.items()))
                    if "path" in args and args["path"] != name:
                        raise PermissionError("Requested path is not the bound artifact file.")
                    raw = text.encode()
                    truncated = len(raw)>limit
                    return result({"path": name, "text": raw[:limit].decode("utf-8", errors="replace"),
                        "sha256": ref.sha256, "size": len(raw), "artifact_ref":ref.model_dump(mode="json"),
                        "truncated": truncated}, truncated=truncated)
                self._file(workspace, args["path"], require=True)
                data = files.read(args["path"], limit=limit)
                return result({"path": args["path"], **data}, truncated=data["truncated"])
            name = args["path"]
            self._file(workspace, name)
            expected = args.get("expected_hash", args.get("expected_sha256"))
            if tool == "files.write":
                if "edit" in args:
                    try:
                        text = self._edit_content(args, key, files)
                    except ValueError as error:
                        code = "VERSION_CONFLICT" if str(error) == "VERSION_CONFLICT" else "TOOL_ERROR"
                        return result(err=ErrorInfo(code=code, recoverable=True,
                            message="Use one unique literal edit {old,new}. Create from an assigned base_ref "
                                    "or update a workspace file using its current expected_hash."))
                else:
                    text = args["content"]
                if not isinstance(text, str) or len(text.encode()) > 1024*1024:
                    raise ValueError("File writes require at most one MiB of UTF-8 text.")
                mode = args.get("mode", "create")
                local_author = self.local_policy_hash is not None and request.caller == "researcher"
                if local_author:
                    if mode == "write" and expected is None:
                        mode = "create"
                    if mode not in ("create", "update") or (mode == "create" and expected is not None):
                        return result(err=ErrorInfo(code="TOOL_ERROR", message=
                            "Use create for a new report. To change an existing report, read it and use update with its expected_hash."))
                    context = self.contexts[key][1]
                    if mode == "update" and (not expected or context is None or
                            _latest_mutable_hash(name, context) != expected):
                        return result(err=ErrorInfo(code="VERSION_CONFLICT", message=
                            "Read the current workspace path and use its returned sha256 as expected_hash in update mode."))
                try:
                    evidence = self._research_write_evidence(key, text)
                except ValueError:
                    return result(err=ErrorInfo(code="TOOL_ERROR", message=
                        "Write rejected: reconcile the report, cited source receipts, handoff and current audit before resubmitting."))
                with self._locked():
                    data = files.write(name, text, mode, expected)
                return result({"path": name, **data, **evidence})
            if tool == "files.delete":
                return result({"path": name, **files.delete(name, expected)})
        except PermissionError:
            return result(err=ErrorInfo(code="PERMISSION_DENIED", message="Tool or artifact permission denied."))
        except FileExistsError:
            return result(err=ErrorInfo(code="VERSION_CONFLICT", message=
                "The destination already exists. Read its workspace path, then use update with the returned sha256."))
        except (KeyError, ValueError, TypeError, OSError) as error:
            code = ("VERSION_CONFLICT" if str(error) == "VERSION_CONFLICT" else
                    "NOT_FOUND" if isinstance(error, FileNotFoundError) else "TOOL_ERROR")
            # Never reflect untrusted argument contents into a receipt.
            if tool == "files.write" and code == "VERSION_CONFLICT":
                return result(err=ErrorInfo(code=code, message=
                    "Workspace bytes changed. Read the current path before proposing a new guarded update."))
            return result(err=ErrorInfo(code=code, message=f"{tool} failed ({type(error).__name__})."))
        return result(err=ErrorInfo(code="NOT_FOUND", message="Unknown tool."))
