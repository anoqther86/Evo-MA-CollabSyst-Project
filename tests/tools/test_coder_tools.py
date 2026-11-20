from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

import pytest

from evo_ma.agents.coder import CoderAgent
from evo_ma.contracts import AgentContext, AgentServices, BoundToolRequest, Observation, TaskInput
from evo_ma.providers import MockModelClient
from evo_ma.tools import CoderToolGateway, GitPublisher, WorkspaceFiles


def req(name, args, request_id="req-1"):
    return BoundToolRequest(request_id=request_id, run_id="run-1", task_id="task-1", caller="coder", scope_id="scope-1", tool_name=name, arguments=args)


def test_files_use_hashes_and_reject_escape(tmp_path: Path):
    files = WorkspaceFiles(tmp_path)
    written = files.write("main.py", "print('ok')\n", "create")
    assert files.read("main.py")["sha256"] == written["sha256"]
    assert files.write("main.py", "print('new')\n", "update", written["sha256"])["size"] > 0
    try:
        files.read("../secret")
    except ValueError:
        pass
    else:
        raise AssertionError("workspace escape accepted")
    try:
        files.read("..\\secret")
    except ValueError:
        pass
    else:
        raise AssertionError("Windows workspace escape accepted")


def test_gateway_exports_only_bound_workspace(tmp_path: Path):
    workspace, data = tmp_path / "workspace", tmp_path / "data"
    workspace.mkdir(); (workspace / "answer.txt").write_text("answer", encoding="utf-8")
    gateway = CoderToolGateway(workspace, data, "coder", "scope-1")
    result = gateway.execute(req("artifacts.export", {"paths": ["answer.txt"]}))
    assert result.ok and result.artifact_refs
    denied = gateway.execute(BoundToolRequest(request_id="req-2", run_id="run-1", task_id="task-1", caller="researcher", scope_id="scope-1", tool_name="files.read", arguments={"path": "answer.txt"}))
    assert not denied.ok and denied.error.code == "PERMISSION_DENIED"


def test_file_delete_requires_current_hash(tmp_path: Path):
    files = WorkspaceFiles(tmp_path)
    current = files.write("result.txt", "v1", "create")
    with pytest.raises(ValueError, match="VERSION_CONFLICT"):
        files.delete("result.txt", "0" * 64)
    assert files.delete("result.txt", current["sha256"]) == {"deleted": True}
    assert not (tmp_path / "result.txt").exists()


def test_code_run_success_failure_timeout_and_bounded_output(tmp_path: Path):
    (tmp_path / "ok.py").write_text("print('ok')", encoding="utf-8")
    (tmp_path / "fail.py").write_text("raise SystemExit(3)", encoding="utf-8")
    (tmp_path / "slow.py").write_text("import time; time.sleep(2)", encoding="utf-8")
    (tmp_path / "loud.py").write_text("print('x' * 1000)", encoding="utf-8")
    gateway = CoderToolGateway(tmp_path, tmp_path / "data", "coder", "scope-1")
    assert gateway.execute(req("code.run", {"entry": "ok.py"}, "run-ok")).ok
    failed = gateway.execute(req("code.run", {"entry": "fail.py"}, "run-fail"))
    assert not failed.ok and failed.error.code == "TOOL_ERROR" and failed.data["exit_code"] == 3
    timed = gateway.execute(req("code.run", {"entry": "slow.py", "timeout_s": 0.05}, "run-timeout"))
    assert not timed.ok and timed.error.code == "TIMEOUT"
    gateway.sandbox.output_limit = 32
    loud = gateway.execute(req("code.run", {"entry": "loud.py"}, "run-loud"))
    assert loud.ok and loud.truncated and len(loud.data["output"].encode()) <= 32


def test_artifact_requires_grant_before_recipient_import(tmp_path: Path):
    owner_workspace, recipient_workspace, data = tmp_path / "owner", tmp_path / "recipient", tmp_path / "data"
    owner_workspace.mkdir(); recipient_workspace.mkdir()
    (owner_workspace / "answer.md").write_text("fixed", encoding="utf-8")
    owner = CoderToolGateway(owner_workspace, data, "coder", "scope-1")
    ref = owner.artifacts.export(["answer.md"])
    from evo_ma.artifacts import FileArtifactStore
    recipient = FileArtifactStore(data, recipient_workspace, "reviewer", "scope-1")
    with pytest.raises(PermissionError):
        recipient.materialize(ref)
    owner.artifacts.grant(ref, "reviewer")
    assert recipient.import_to_workspace(ref) == ["inputs/answer.md"]


def test_coder_uses_observation_and_can_delegate():
    response = {"kind": "delegate", "payload": {"target_agent": "researcher", "goal": "Check API", "reason": "Missing official evidence"}, "resume_state": {"stage": "waiting"}}
    model = MockModelClient([response])
    context = AgentContext(observations=[Observation(request_id="req-0", type="tool", status="error", payload={"reason": "missing docs"})])
    reply = CoderAgent().step(TaskInput(run_id="run-1", task_id="task-1", assigned_agent="coder", scope_id="scope-1", goal="Implement API"), context,
                              AgentServices(model=model, tool_catalog=["files.read", "code.test"]))
    assert reply.kind == "delegate" and reply.resume_state == {"stage": "waiting"}


def _git(args, cwd):
    completed = subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True)
    if completed.returncode:
        raise AssertionError(completed.stderr)
    return completed.stdout.strip()


def test_git_publish_requires_exact_approval_and_verifies_remote(tmp_path: Path, request):
    del tmp_path
    tmp_path = Path.cwd() / ".pytest-git" / uuid4().hex
    tmp_path.mkdir(parents=True)
    request.addfinalizer(lambda: shutil.rmtree(tmp_path, ignore_errors=True))
    remote, seed, source = tmp_path / "remote.git", tmp_path / "seed", tmp_path / "source"
    _git(["init", "--bare", str(remote)], tmp_path)
    repository = str(remote)
    _git(["-c", "protocol.file.allow=always", "clone", repository, str(seed)], tmp_path)
    _git(["config", "user.name", "Test User"], seed); _git(["config", "user.email", "test@example.com"], seed)
    (seed / "answer.txt").write_text("old", encoding="utf-8")
    _git(["add", "answer.txt"], seed); _git(["commit", "-m", "base"], seed)
    _git(["branch", "-M", "main"], seed); _git(["push", "-u", "origin", "main"], seed)
    base = _git(["rev-parse", "HEAD"], seed)
    source.mkdir(); (source / "answer.txt").write_text("new", encoding="utf-8")
    publisher = GitPublisher(tmp_path / "publish", author_name="Test User", author_email="test@example.com")
    prepared = publisher.prepare(source, ["answer.txt"], repository, "main", base, "Update answer")
    with pytest.raises(PermissionError):
        publisher.approve(prepared["publication_id"], "0" * 64)
    with pytest.raises(PermissionError):
        publisher.publish(prepared["publication_id"])
    publisher.approve(prepared["publication_id"], prepared["action_hash"])
    result = publisher.publish(prepared["publication_id"])
    assert result["status"] == "VERIFIED"
    assert _git(["--git-dir", str(remote), "rev-parse", "refs/heads/main"], tmp_path) == result["commit_sha"]
