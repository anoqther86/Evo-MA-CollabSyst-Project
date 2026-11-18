from pathlib import Path

from evo_ma.contracts import BoundToolRequest
from evo_ma.tools import CoderToolGateway, WorkspaceFiles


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
