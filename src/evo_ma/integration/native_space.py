"""Host-brokered work-order tools and immutable handoffs for teacher-named actors."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import uuid

from pydantic import BaseModel
from evo_ma.runtime.store import safe_id
from .native_io import WorkspaceFileMissing, filename, operate, usable_text


class _Invocation(BaseModel):
    request_id: str
    caller: str
    scope_id: str
    run_id: str
    tool_name: str
    arguments: dict


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _identity(*parts):
    return _sha(json.dumps(parts, ensure_ascii=False).encode())


def _read_handoff(path, ref):
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("SELECT owner,name,sha256,body FROM artifact WHERE id=? AND version=?",
                             (ref["artifact_id"], ref["version"])).fetchone()
    except sqlite3.Error as exc:
        raise ValueError("The submitted-file archive could not be read.") from exc
    if (not row or row[:3] != (ref["owner"],ref["name"],ref["sha256"])
            or _sha(row[3]) != row[2] or len(row[3]) != ref["size"]):
        raise ValueError("Handoff does not match an exact version available in this group.")
    return {"artifact_id":ref["artifact_id"], "version":ref["version"], "owner":row[0],
            "name":row[1], "sha256":row[2], "size":len(row[3]), "text":row[3].decode()}


def archived_handoff(data_dir, session_id, ref):
    path = Path(data_dir).resolve() / "native-files" / safe_id(session_id) / "handoffs.sqlite"
    return _read_handoff(path, ref)


def verified_native_launcher(launcher):
    if launcher is None:
        raise ValueError("Set EVO_TEAM_ROLE_LAUNCHER using the prompt-native branch's prepare_team_roles.py.")
    from .role_process import verified_role_launcher
    launcher = Path(launcher)
    if launcher.name != "native-tools":
        verified_role_launcher(launcher)
    worker = launcher.parent / "native-tools"
    report_file = launcher.parent / "verification.json"
    if not worker.is_absolute() or not report_file.is_file():
        raise ValueError("Prepare and verify the instructor team's generic actor launcher first.")
    report = json.loads(report_file.read_bytes())
    proof = report.get("native_tools", {})
    probes = proof.get("spaces")
    if (report.get("passed") is not True or report.get("host") != os.uname().nodename
            or proof.get("passed") is not True or not isinstance(probes, list)
            or len(probes) < 2 or not all(ok is True for ok in probes)
            or not worker.is_file() or not os.access(worker, os.X_OK)
            or _sha(worker.read_bytes()) != proof.get("sha256")):
        raise ValueError("Prepare a verified generic actor launcher using this checkout's prepare_team_roles.py.")
    return worker


class NativeSpace:
    """Caller binds the authenticated actor, exact allowed refs and grants from its order."""

    def __init__(self, data_dir, session_id, actor_ids, *, launcher=None, offline=False,
                 source_mode="local_only", code_runner=None):
        self.session_id = safe_id(session_id)
        ids = [safe_id(a) for a in actor_ids]
        self.actors = set(ids)
        if (len(self.actors) < 2 or len(self.actors) != len(ids)
                or any(a.casefold() in {"requester","human","system"} for a in ids)):
            raise ValueError("Independent review requires distinct member identities for the author and reviewer.")
        self.worker = None if offline else verified_native_launcher(launcher)
        self.root = Path(data_dir).resolve() / "native-files" / self.session_id
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if source_mode not in ("local_only","web"):
            raise ValueError("Unknown source mode.")
        self.search = None
        if source_mode == "web":
            from evo_ma.tools.research_search import ResearchSearchTools
            self.search = ResearchSearchTools()
        self.runner = code_runner
        if self.runner and (not getattr(self.runner, "isolation_verified", False)
                            or not getattr(self.runner, "verification_id", None)
                            or not getattr(self.runner, "work_order_execution", False)):
            raise ValueError("Install a verified execution service before granting code tools.")
        self.db = self.root / "handoffs.sqlite"
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS artifact (id TEXT, version INTEGER, owner TEXT, "
                       "name TEXT, sha256 TEXT, body BLOB, PRIMARY KEY (id, version))")
            if self.search:
                db.execute("CREATE TABLE IF NOT EXISTS source (actor TEXT, id TEXT, receipt TEXT,"
                           " PRIMARY KEY (actor, id))")
        self.db.chmod(0o600)

    def catalog(self):
        tools = ["files.read", "files.write", "artifacts.export", "files.delete"]
        if self.runner:
            tools.extend(("code.run", "code.test"))
        if self.search:
            tools.extend(("search.query", "search.fetch"))
        return tools

    def _allowed(self, actor, tool, grants):
        if actor not in self.actors or tool not in grants or tool not in self.catalog():
            raise PermissionError(f"Tool {tool} unavailable on this actor's current work order.")

    def check_workflow(self,actor,grants,earlier,current,trial,timeout):
        from .native_workflow import execute
        return execute(self,_Invocation,actor,grants,earlier,current,trial,timeout)

    def _io(self, actor, packet, timeout=30):
        if actor not in self.actors:
            raise PermissionError("Unknown group member.")
        workspace_key = _identity(str(self.root), self.session_id, actor)
        if self.worker is None:
            root = self.root / "offline" / workspace_key
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            return operate(root, packet)
        p = subprocess.run([str(self.worker)], cwd=self.worker.parent, timeout=timeout,
                           input=json.dumps(packet, ensure_ascii=False).encode(),
                           env={"EVO_TEAM_WORKSPACE_ID":workspace_key, "LANG":"C","PATH":"/usr/bin:/bin"},
                           capture_output=True)
        if not p.stdout:
            raise ValueError("Private actor workspace did not return a file receipt.")
        result = json.loads(p.stdout)
        if p.returncode or "error" in result:
            if packet["op"] == "read" and result.get("code") == "workspace_file_missing":
                raise WorkspaceFileMissing(result["error"])
            raise ValueError(result.get("error","Private actor workspace operation failed."))
        return result

    def _record(self, owner, name, text):
        body = usable_text(text).encode()
        key = "native-" + _identity(self.session_id, owner, filename(name))[:48]
        digest = _sha(body)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            last = db.execute("SELECT version,sha256 FROM artifact WHERE id=? ORDER BY version DESC LIMIT 1",
                              (key,)).fetchone()
            version = last[0] if last else 0
            if not last or digest != last[1]:
                version += 1
                db.execute("INSERT INTO artifact VALUES (?,?,?,?,?,?)", (key, version, owner, name, digest, body))
        return {"artifact_id":key, "version":version, "sha256":digest, "owner":owner, "name":name, "size":len(body)}

    def supply(self, name, text):
        return self._record("requester", name, text)

    def source_receipt(self, digest, text):
        return self._record("system", f"source-receipt-{digest[:24]}.md", text)

    def inspect(self, ref):
        return _read_handoff(self.db, ref)

    def has_earlier_identical_version(self, ref):
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT 1 FROM artifact WHERE id=? AND version<? AND sha256=? LIMIT 1",
                              (ref["artifact_id"],ref["version"],ref["sha256"])).fetchone() is not None

    def publish(self, actor, name, text, *, grants):
        self._allowed(actor,"files.write",grants)
        self._allowed(actor,"artifacts.export",grants)
        written = self._io(actor, {"op":"write","name":filename(name),"text":usable_text(text)})
        if written["sha256"] != _sha(text.encode()) or written["text"] != text:
            raise ValueError("The private workspace did not verify the published bytes.")
        return self._record(actor, name, written["text"])

    def open_files(self, actor, refs, *, grants):
        self._allowed(actor,"files.read",grants)
        files = []
        for ref in refs:
            record = self.inspect(ref)
            result = self._io(actor, {"op":"open_input","name":record["name"],"text":record["text"],"sha256":ref["sha256"]})
            if result["sha256"] != ref["sha256"] or result["text"] != record["text"]:
                raise ValueError("Recipient failed to open the exact handoff bytes.")
            files.append({**record, "opened_by":actor})
        return files

    def execute(self, actor, tool, arguments, *, grants, inputs=(), timeout=30, shared_check=None):
        """Execute a scoped action. Only the host supplies actor, grants and handoff references."""
        self._allowed(actor,tool,grants)
        if not isinstance(arguments, dict) or not 0 < timeout <= 120:
            raise ValueError("Expected tool arguments and a bounded time limit.")
        args = arguments.copy()
        evidence = {"actor_id":actor, "tool_name":tool}
        if tool == "files.delete":
            name = filename(args.pop("path", None))
            digest = args.pop("sha256", None)
            if args or not isinstance(digest, str) or len(digest) != 64:
                raise ValueError("Use path and sha256 for files.delete.")
            result = self._io(actor, {"op":"delete","name":name,"sha256":digest}, timeout)
            return {**result, **evidence, "ok":True}
        if tool in ("files.write", "files.read", "artifacts.export"):
            name = filename(args.pop("path", None))
            if tool == "files.write":
                text = usable_text(args.pop("text", None))
                if args:
                    raise ValueError("Use path and text for files.write.")
                result = self._io(actor, {"op":"write","name":name,"text":text}, timeout)
            else:
                if args:
                    raise ValueError("Use path as the only file selection argument.")
                found = [r for r in inputs if r["name"] == name]
                if tool == "files.read" and found:
                    if len(found) != 1:
                        raise ValueError("Select a unique version for this input filename.")
                    result, = self.open_files(actor,found,grants=grants)
                else:
                    try:
                        result = self._io(actor, {"op":"read","name":name}, timeout)
                    except WorkspaceFileMissing as error:
                        raise WorkspaceFileMissing(
                            f"{actor} used {tool} on {name!r}, but this member has no local file with that name."
                        ) from error
                if tool == "artifacts.export":
                    result = self._record(actor,name,result["text"])
            return {**result, **evidence, "ok":True}

        request = _Invocation(request_id="native-"+uuid.uuid4().hex, caller="member:"+actor,
                              scope_id="group:"+self.session_id, run_id=self.session_id,
                              tool_name=tool, arguments=args)
        if tool.startswith("search."):
            key = (request.run_id, request.caller, request.scope_id)
            with closing(sqlite3.connect(self.db)) as db, db:
                for ident, receipt in db.execute("SELECT id,receipt FROM source WHERE actor=?", (actor,)):
                    self.search.sources[key,ident] = json.loads(receipt)
                result = self.search.execute_scoped(request)
                for item in (result.data or {}).get("sources",[]):
                    ident = item.get("source_id")
                    if (key,ident) in self.search.sources:
                        db.execute("INSERT OR REPLACE INTO source VALUES (?,?,?)",
                                   (actor, ident, json.dumps(self.search.sources[key,ident])))
        else:
            args["timeout_s"] = max(1,min(int(timeout),int(args.get("timeout_s",timeout))))
            if tool == "code.test" and (set(args) - {"suite","timeout_s"} or args.get("suite","public") != "public"):
                raise ValueError("A native work order can invoke the installed public test suite.")
            if tool == "code.run" and set(args) - {"entry","args","timeout_s"}:
                raise ValueError("Use a pinned Python entry with an optional list of arguments.")
            if not inputs:
                raise ValueError("Code execution needs an exact input snapshot.")
            # Executing a granted input is sufficient authority for the sandbox to stage
            # its bytes. It does not give the actor access to private files of another actor.
            rows = [self.inspect(r) for r in inputs]
            if len({r["name"] for r in rows}) != len(rows):
                raise ValueError("The execution snapshot has duplicate file paths.")
            files = {r["name"]:r["text"].encode() for r in rows}
            request = request.model_copy(update={"arguments":args})
            options = {"check_shared": shared_check} if shared_check and tool == "code.test" else {}
            result = self.runner.run_snapshot(request, files, **options)
            evidence.update(verification_id=self.runner.verification_id,
                            snapshot_hashes={r["name"]:r["sha256"] for r in rows})
        return {**(result.data or {}), **evidence, "ok":result.ok, "request_id":request.request_id,
                "truncated":result.truncated, "error":result.error.message if result.error else None}
