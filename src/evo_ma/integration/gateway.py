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
from urllib.parse import urlsplit

from pydantic import ValidationError

from evo_ma.agents.local_materials import local_material_context
from evo_ma.agents.requirements import completion_receipt, requirement_fingerprint
from evo_ma.agents.researcher.handoff import LOCAL_GAP_CHAR_LIMIT, DEFAULT_GAP_CHAR_LIMIT, validate_handoff
from evo_ma.agents.researcher.proposal_audit import AUDIT_VERSION, audit_source_fingerprint
from evo_ma.agents.researcher.v3 import _latest_mutable_hash
from evo_ma.agents.researcher.v2 import validate_claims
from evo_ma.artifacts.store import FileArtifactStore
from evo_ma.contracts import ArtifactRef, BoundToolRequest, ErrorInfo, TaskInput, ToolResult, canonical_json
from evo_ma.memory.store import JsonlBoundMemoryStore
from evo_ma.runtime.store import atomic_json
from evo_ma.tools.files import WorkspaceFiles
from evo_ma.tools.research_search import ResearchSearchTools
from .code_runner import entry_arguments, verified_assertion_failures
from .personal_files import use_notebook
from .shared_acceptance import DECLARATION_ERROR, MANIFEST, declaration_repair
from .work_orders import assigned_catalog, is_author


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
        tools = ["files.read", "artifacts.import", "notes.private"]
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

    def unbind_task(self, task):
        key = task.run_id, task.task_id, task.scope_id, task.assigned_agent
        self.contexts.pop(key, None)
        self.bound.pop(key, None)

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
    def _locked(self, *, nonblocking=False):
        with (self.root / "artifacts.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | (fcntl.LOCK_NB if nonblocking else 0))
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

    def supplied_file(self, run_id, scope, name, text, kind, *, owner="human"):
        """Publish immutable controller-supplied bytes under their authenticated origin."""
        rel = _safe_relative(name)
        raw = text.encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        ref = ArtifactRef(artifact_id="input-" + _id(run_id, scope, kind, name, digest)[:32],
                          version=1, sha256=digest, media_type=_media(name))
        with self._locked(), TemporaryDirectory(dir=self.root) as temp:
            path = Path(temp) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            bundle = FileArtifactStore(self.root, Path(temp), owner, scope).export([name])
            row = {"ref": ref.model_dump(), "bundle": bundle.model_dump(), "scopes": [scope]}
            atomic_json(self._index(ref.artifact_id), {"owner": owner, "origin_scope": scope,
                        "path": name, "versions": [row]})
        return ref.model_dump()

    def present_authored_file(self, task, ref, name):
        """Re-export a current, same-work-order document with its commissioned filename."""
        task = TaskInput.model_validate(task)
        source, body = next(iter(self.inspect(ref, task.scope_id).items()))
        request = BoundToolRequest(request_id="present-authored-file", run_id=task.run_id,
            task_id=task.task_id, caller=task.assigned_agent, scope_id=task.scope_id,
            tool_name="artifacts.export", arguments={"paths":[name]})
        expected_id = "file-" + _id(task.scope_id, task.assigned_agent, task.run_id, task.task_id, source)[:32]
        if (ref["artifact_id"] != expected_id or Path(name).suffix.lower() != Path(source).suffix.lower()
                or not body.strip()):
            return None
        raw = body.encode("utf-8")
        workspace = self._workspace(request)
        with self._locked():
            if self._file(workspace, source, require=True).read_bytes() != raw:
                return None
            destination = self._file(workspace, name)
            if destination.exists():
                if destination.read_bytes() != raw:
                    return None
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                with destination.open("xb") as output:
                    output.write(raw)
        presented, = self._export(request, workspace, [name])
        return presented.model_dump(mode="json") if presented.sha256 == ref["sha256"] else None

    def _export(self, request, workspace, names):
        refs = []
        expected = request.arguments.get("expected_write_sha256")
        deadline = request.arguments.get("checkpoint_deadline", 0)
        if expected is not None:
            key = request.run_id, request.task_id, request.scope_id, request.caller
            binding = self.contexts.get(key)
            if (len(names) != 1 or not binding or binding[1] is None
                    or type(deadline) not in (int,float) or not time.time() < deadline
                    or request.arguments.get("expected_requirements") != requirement_fingerprint(*binding)):
                raise ValueError("The checkpoint export no longer matches its work order or deadline.")
        with self._locked(nonblocking=True) if expected is not None else self._locked():
            store = FileArtifactStore(self.root, workspace, request.caller, request.scope_id)
            for name in names:
                raw = (workspace / name).read_bytes()
                raw.decode("utf-8")
                digest = hashlib.sha256(raw).hexdigest()
                if expected is not None and (digest != expected or time.time() >= deadline):
                    raise ValueError("The commissioned write changed or the checkpoint export expired.")
                artifact_id = "file-" + _id(request.scope_id, request.caller, request.run_id, request.task_id, name)[:32]
                idx = self._index(artifact_id)
                manifest = (json.loads(idx.read_text()) if idx.exists() else
                            {"owner": request.caller, "origin_scope": request.scope_id, "path": name, "versions": []})
                versions = manifest["versions"]
                if versions and versions[-1]["ref"]["sha256"] == digest:
                    refs.append(ArtifactRef.model_validate(versions[-1]["ref"]))
                    continue
                bundle = store.export([name])
                if expected is not None:
                    materialized = store.materialize(bundle)[name].encode("utf-8")
                    if hashlib.sha256(materialized).hexdigest() != expected or time.time() >= deadline:
                        raise ValueError("The stored checkpoint bytes or deadline no longer match.")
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
        try:
            receipt = self.search.execute(request)
        except Exception as exc:
            # A provider or parser can fail before returning a ToolResult. Retain
            # the scoped failed attempt so the worker can change sources.
            receipt = ToolResult(request_id=request.request_id, ok=False,
                data={"tool_name": request.tool_name}, error=ErrorInfo(code="TOOL_ERROR",
                    message=f"The search provider could not process this request ({type(exc).__name__})."))
        if receipt.ok:
            rows = {sid: row for (binding, sid), row in self.search.sources.items() if binding == token}
            atomic_json(index, rows)
        elif request.tool_name == "search.fetch":
            args = request.arguments
            source = rows.get(args["source_id"]) if isinstance(args.get("source_id"), str) else None
            url = source["url"] if source else args.get("url")
            offset = args.get("offset", 0)
            if ((not args.get("source_id") or source and args.get("url", url) == url)
                    and isinstance(url, str) and len(url) <= 4096 and type(offset) is int and 0 <= offset <= 1000000):
                try:
                    parsed = urlsplit(url)
                    public = parsed.scheme in {"https", "http"} and parsed.hostname and parsed.username is None
                except ValueError:
                    public = False
                if public:
                    # Identify the failed attempt. It has no source body and cannot support a claim.
                    receipt.data.update(requested_url=url, offset=offset)
                    if source:
                        receipt.data["source_id"] = args["source_id"]
        return receipt

    def _research_write_evidence(self, key, text):
        task, context = self.contexts[key]
        if context is None or task.assigned_agent != "researcher" or is_author(context.scenario.get("work_order")):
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

    def _staging_inventory(self, task, workspace, base, ref, working=None, references=()):
        refs = [ref, *(r for r in task.inputs if r != ref)]
        rows = []
        for item in refs[:32]:
            try:
                manifest, _ = self._version(item, task.scope_id)
            except (ValueError, FileNotFoundError, PermissionError):
                continue
            exact = item.model_dump(mode="json")
            name = (base / (working or {}).get(canonical_json(exact),manifest["path"])).as_posix()
            row = {"artifact_ref": exact, "path": name}
            if exact in references:
                row["use"] = "historical_reference"
            try:
                path = self._file(workspace, name)
                current = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
            except (OSError, ValueError):
                row["state"] = "unavailable"
            else:
                row.update(state="ready" if current == item.sha256 else "modified" if current else "missing",
                           workspace_sha256=current)
            rows.append(row)
        return {"destination": base.as_posix(), "assigned_files": rows, "remaining_uninspected": max(0, len(refs)-32)}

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

    def _assigned_path(self, key, path):
        """Resolve a missing workspace path only among this task's explicit immutable inputs."""
        task, _ = self.contexts[key]
        matches = []
        for ref in task.inputs:
            try:
                manifest, _ = self._version(ref, task.scope_id)
            except (FileNotFoundError, PermissionError, ValueError):
                continue
            if manifest["path"] == path and ref not in matches:
                matches.append(ref)
        if len(matches) > 1:
            raise ValueError("VERSION_CONFLICT")
        if not matches:
            raise FileNotFoundError("No workspace file or assigned input at this path.")
        return matches[0].model_dump(mode="json")

    def _edit_content(self, args, key, files):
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
        if "edits" in args:
            from .literal_edits import apply_edits
            return apply_edits(original, args["edits"])
        edit = args["edit"]
        location = original.find(edit["old"])
        if location < 0 or original.rfind(edit["old"]) != location:
            raise ValueError("Edit must match one literal location")
        return original.replace(edit["old"], edit["new"], 1)

    def _edit_replay(self, context, path, fingerprint, current):
        if context is None or current is None:
            return False
        for obs in reversed(context.observations):
            data = obs.payload.get("data") or {}
            if (obs.type == "tool" and obs.status == "success" and obs.evidence_event_ids
                    and obs.payload.get("ok") and obs.payload.get("request_id") == obs.request_id
                    and data.get("path") == path and data.get("tool_name") in {"files.write", "files.delete"}):
                return data.get("edit_fingerprint") == fingerprint and data.get("sha256") == current["sha256"]
        return False

    def _code(self, request, key):
        args = request.arguments
        proposed = args.get("artifact_refs", [])
        if request.tool_name == "code.test":
            has_ref = "artifact_ref" in args
            valid = (not (set(args) - {"artifact_ref", "artifact_refs", "suite", "timeout_s"})
                     and args.get("suite", "public") == "public" and isinstance(proposed, list)
                     and 1 <= len(proposed) + int(has_ref) <= 16
                     and type(args.get("timeout_s", 60)) is int and 1 <= args.get("timeout_s", 60) <= 120)
            if valid:
                try:
                    for ref in ([args["artifact_ref"]] if has_ref else []) + proposed:
                        ArtifactRef.model_validate(ref)
                except ValidationError:
                    valid = False
            if not valid:
                return ToolResult(request_id=request.request_id, ok=False, data={"tool_name": "code.test"},
                    error=ErrorInfo(code="TOOL_ERROR", recoverable=True, message=
                        'Retry code.test with {"artifact_refs":[<exact assigned file refs>],"suite":"public"}. '
                        'The runner executes the configured test suite. Shell commands and custom test text are unsupported.'))
        if not isinstance(proposed, list):
            raise ValueError("artifact_refs must be a list.")
        if "artifact_ref" in args:
            proposed = [args["artifact_ref"], *proposed]
        if not 1 <= len(proposed) <= 16:
            raise ValueError("Execution requires explicit pinned artifact versions.")
        allowed = {"artifact_ref", "artifact_refs", "suite", "entry", "timeout_s"}
        if request.tool_name == "code.run":
            allowed.add("args")
            if entry_arguments(args.get("args", [])) and not getattr(self.code_runner, "supports_entry_arguments", False):
                raise ValueError("This execution service does not support command-line arguments.")
        if set(args) - allowed:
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
        bound_context = self.contexts.get(key, (None, None))[1]
        mode = bound_context.scenario.get('requires_shared_contention') if bound_context is not None else None
        shared = request.tool_name == 'code.test' and (bool(mode) or MANIFEST in files)
        options = {'check_shared':mode or 'declared'} if shared and getattr(self.code_runner,'supports_shared_probe',False) is True else {}
        result = ToolResult.model_validate(self.code_runner.run_snapshot(request, MappingProxyType(files), **options))
        if result.request_id != request.request_id or result.artifact_refs:
            raise ValueError("Mismatched execution receipt.")
        # The fixed runner attests to executing these bytes; independent tests
        # still need a positive test count, exit code and public suite result.
        data = {k: result.data[k] for k in ("exit_code", "passed", "tests_run", "output", "suite_hashes") if k in result.data}
        if shared:
            proof = result.data.get('shared_contention') or {}
            hashes = {name:hashlib.sha256(content).hexdigest() for name,content in files.items()}
            if (not options or proof.get('file_hashes') != hashes or
                    proof.get('status') not in ('passed','failed','inconclusive')):
                proof = {'status':'inconclusive','reason':'No verified two-client result for this snapshot.'}
            data['shared_contention'] = proof
            if proof.get('error_code') == DECLARATION_ERROR and proof.get('status') == 'inconclusive':
                data['declaration_repair'] = declaration_repair(files, proof.get('mode', mode or 'declared'))
            if (proof.get('status') != 'passed' or proof.get('rounds') != 3 or proof.get('clients') != 2
                    or mode and mode is not True and proof.get('mode') != mode):
                data.update(passed=False,exit_code=1)
        if result.ok and not result.truncated and request.tool_name == "code.test":
            failures = verified_assertion_failures(result.data)
            if failures:
                data["assertion_failures"] = failures
        if result.ok and type(data.get("exit_code")) is not int:
            raise ValueError("Execution receipt is missing an exit status.")
        if request.tool_name == "code.run" and data.get("exit_code") == 2 and "usage:" in str(data.get("output", "")).lower():
            data["argument_guidance"] = ("The program printed command usage. Read it and the declared interface, "
                "then choose a supported operation and pass its individual arguments in args. "
                "For a shared application also export and test its interface declaration with the program.")
        data.update(tool_name=request.tool_name, artifact_refs=[r.model_dump(mode="json") for r in refs],
                    sandbox_verification_id=self.code_runner.verification_id)
        if request.tool_name == "code.test":
            data["coverage_note"] = ("This receipt covers only assertions exercised by the configured suite. "
                "A package-presence test establishes that a file exists. Report untested behavior separately.")
        if len(refs) == 1:
            data["source_sha256"] = refs[0].sha256
        return result.model_copy(update={"data": data})

    def execute(self, request):
        request = BoundToolRequest.model_validate(request)
        key = request.run_id, request.task_id, request.scope_id, request.caller
        bound = self.contexts.get(key)
        result = self._execute(request)
        if (bound is not None and bound[1] is not None and result.ok
                and request.tool_name in {"files.write", "artifacts.export", "code.test"}):
            return completion_receipt(result, *bound)
        return result

    def _execute(self, request):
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
            if tool not in assigned_catalog(self, *self.contexts[key]):
                raise PermissionError("Tool is not enabled for this role.")
            if tool == "notes.private":
                notebook = self.root / "notebooks" / (_id(request.scope_id, request.caller) + ".json")
                with self._locked():
                    return result(use_notebook(notebook, args))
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
                    repair = ({"export_recovery": {"problem": "empty", "missing_paths": [], "staged_paths": [],
                              "assigned_candidates": {}}} if names == [] or names == [None] else {})
                    return result(repair, err=ErrorInfo(code="TOOL_ERROR", recoverable=True,
                        message='Use artifacts.export with {"paths":["relative/name.md"]}; '
                                'provide 1 to 16 distinct workspace file names.'))
                staged = [name for name in names if self._file(workspace, name).is_file()]
                missing = [name for name in names if name not in staged]
                if missing:
                    matches = {}
                    for encoded in sorted(self.bound[key]):
                        ref = ArtifactRef.model_validate_json(encoded)
                        manifest, _ = self._version(ref, request.scope_id)
                        if manifest["path"] in missing:
                            matches.setdefault(manifest["path"], []).append(ref.model_dump(mode="json"))
                    from .export_recovery import GUIDANCE
                    return result({"export_recovery": {"problem": "missing_paths", "missing_paths": missing,
                        "staged_paths": staged, "assigned_candidates": matches}},
                        err=ErrorInfo(code="NOT_FOUND", message=GUIDANCE, recoverable=True))
                refs = self._export(request, workspace, names)
                rows = [r.model_dump(mode="json") for r in refs]
                return result({"paths": names, "file_sha256": dict(zip(names, [r.sha256 for r in refs])),
                               "artifact_refs": rows,
                               **({"artifact_ref": rows[0]} if len(rows)==1 else {})}, refs=refs)
            if tool == "artifacts.import":
                ref, content = self._input(args, key)
                destination = args.get("destination", "inputs/" + ref.artifact_id + "/v" + str(ref.version))
                task, ctx = self.contexts[key]
                author = request.caller == "coder" or (ctx and is_author(ctx.scenario.get("work_order"))
                    and task.parent_task_id and task.task_kind == "work" and task.scope_id.startswith("group:")
                    and ctx.scenario.get("slot") == request.caller and ctx.scenario.get("scope_id") == task.scope_id)
                base = Path(".") if author and destination == "." else _safe_relative(destination)
                working = {canonical_json(row["ref"]):row["path"] for row in ctx.scenario.get("revision_working_files",[])} if (
                    author and base==Path(".") and ctx and ctx.scenario.get("scope_id")==task.scope_id
                    and ctx.scenario.get("slot")==request.caller) else {}
                references = ctx.scenario.get("revision_reference_only",[]) if working else []
                paths, created = [], []
                with self._locked():
                    for name, text in content.items():
                        dest = (base / working.get(canonical_json(ref.model_dump()),name)).as_posix()
                        target = self._file(workspace, dest)
                        raw = text.encode("utf-8")
                        if target.exists():
                            if target.read_bytes() != raw:
                                return result({"artifact_ref": ref.model_dump(mode="json"), "paths": [dest],
                                    "created_paths": [], "staging_progress": self._staging_inventory(task, workspace, base, ref, working, references)},
                                    err=ErrorInfo(code="VERSION_CONFLICT", recoverable=True, message=
                                    "The workspace file differs from this version. Preserve and inspect the current "
                                    "file before a guarded edit or import the baseline to another destination."))
                        else:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with NamedTemporaryFile(dir=target.parent, prefix=".import-") as staged:
                                staged.write(raw)
                                staged.flush()
                                os.link(staged.name, target)
                            created.append(dest)
                        paths.append(dest)
                    progress = self._staging_inventory(task, workspace, base, ref, working, references)
                return result({"paths": paths, "artifact_ref": ref.model_dump(mode="json"), "created_paths": created,
                               "staging_progress": progress})
            if tool == "files.read":
                limit = args.get("limit", args.get("max_bytes", 65536))
                if type(limit) is not int or not 1 <= limit <= 262144:
                    raise ValueError("Read limit must be between 1 and 262144 bytes.")
                try:
                    if args.get("artifact_ref") is None and args.get("ref") is None:
                        path = args["path"]
                        if self._file(workspace, path).is_file():
                            data = files.read(path, limit=limit)
                            return result({"path": path, "storage": "workspace", **data}, truncated=data["truncated"])
                        args = {**args, "artifact_ref": self._assigned_path(key, path)}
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
                return result({"path": name, "storage": "assigned_input", "text": raw[:limit].decode("utf-8", errors="replace"),
                    "sha256": ref.sha256, "size": len(raw), "artifact_ref":ref.model_dump(mode="json"),
                    "truncated": truncated}, truncated=truncated)
            name = args["path"]
            self._file(workspace, name)
            expected = args.get("expected_hash", args.get("expected_sha256"))
            if tool == "files.write":
                edit_receipt = {}
                if "edit" in args or "edits" in args:
                    edit = args.get("edit")
                    if ("content" in args or ("edits" in args and "edit" in args) or
                            ("edit" in args and (not isinstance(edit, dict) or set(edit) != {"old", "new"}
                            or not isinstance(edit["old"], str) or not edit["old"] or not isinstance(edit["new"], str)))):
                        return result(err=ErrorInfo(code="TOOL_ERROR", recoverable=True,
                            message="Supply a single literal edit with a nonempty old string and a new string."))
                    # A successful literal edit may be retried after the reply was lost.
                    # A changed target, a lost receipt or different intent still requires CAS.
                    fingerprint = hashlib.sha256(json.dumps([name, args.get("mode", "create"), args.get("base_ref"),
                        expected, args.get("edits", edit)], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                    edit_receipt = {"edit_fingerprint": fingerprint}
                    if args.get("base_ref") is not None:
                        self._input({"artifact_ref": args["base_ref"]}, key)
                    workspace_path = self._file(workspace, name)
                    with self._locked():
                        current = files.read(name, limit=0) if workspace_path.is_file() else None
                        if self._edit_replay(self.contexts[key][1], name, fingerprint, current):
                            # Reapply any active research-evidence gates to the actual current bytes.
                            evidence = self._research_write_evidence(key, files.read(name)["text"])
                            return result({"path": name, "sha256": current["sha256"], "size": current["size"],
                                "already_applied": True, **edit_receipt, **evidence,
                                "next_action": "This exact edit is complete. Apply remaining edits to this workspace "
                                               "path using update and its current hash, or continue with the next file/export."})
                    recovery = {"path": name, "workspace_exists": current is not None,
                        "current_sha256": current["sha256"] if current else None,
                        "next_action": ("Read files.read by path (omit artifact_ref). Use mode=update and that "
                            "workspace sha256 for subsequent changes, then export the staged path." if current else
                            "Create this output using its assigned base_ref and a unique literal edit.")}
                    if (current and args.get("mode", "create") == "create") or (not current and args.get("mode") == "update"):
                        return result({"edit_recovery": recovery}, err=ErrorInfo(
                            code="VERSION_CONFLICT" if current else "NOT_FOUND", recoverable=True, message=recovery["next_action"]))
                    try:
                        text = self._edit_content(args, key, files)
                    except ValueError as error:
                        code = "VERSION_CONFLICT" if str(error) == "VERSION_CONFLICT" else "TOOL_ERROR"
                        return result({"edit_recovery": recovery}, err=ErrorInfo(code=code, recoverable=True,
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
                return result({"path": name, **data, **edit_receipt, **evidence})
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
