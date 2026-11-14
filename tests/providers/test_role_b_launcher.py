"""Exercise the fixed host launch boundary without Apptainer or real API calls."""

import importlib.util
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    source = Path(__file__).resolve().parents[2] / "scripts/local/run_role_b.py"
    spec = importlib.util.spec_from_file_location("tested_role_b_launcher", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tmp_path / "sandbox"
    image = root / "images/role-b-python311.sif"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"synthetic image")
    monkeypatch.setattr(module, "SANDBOX_ROOT", root)
    monkeypatch.setattr(module, "IMAGE", image)
    monkeypatch.setitem(sys.modules, "pwd", SimpleNamespace(
        getpwuid=lambda uid: SimpleNamespace(pw_dir="/home/test", pw_name="test")))
    monkeypatch.setattr(module.os, "getuid", lambda: 1000, raising=False)
    return module


@pytest.fixture
def case_file(tmp_path):
    path = tmp_path / "case.json"
    path.write_text(json.dumps({"task": {"assigned_agent": "researcher", "scope_id": "private-A",
                    "task_id": "research-1", "run_id": "run-1", "goal": "Read supplied evidence."},
                    "context": {"messages": [], "memories": []},
                    "model_responses": [{"kind": "tool"}], "metadata": {"note": "omit from snapshot"}}))
    return path


@pytest.mark.skipif(os.name == "nt", reason="Linux mount paths intentionally reject Windows drive colons")
def test_mock_is_offline_clean_and_fixed(launcher, case_file, monkeypatch):
    monkeypatch.setenv("EVO_LLM_API_KEY", "synthetic-test-secret")
    monkeypatch.setenv("APPTAINER_BIND", "/:/host")
    monkeypatch.setenv("HTTP_PROXY", "https://credential.invalid")
    captured = []
    monkeypatch.setattr(launcher, "capture_bounded", lambda command, environment:
                        captured.append((command, environment)) or {"ok": True, "stdout": "{}"})
    result = launcher.execute(case_file, real=False)
    command, environment = captured[0]
    assert "--net" in command and command[command.index("--network") + 1] == "none"
    assert command[-8:] == [str(launcher.IMAGE), "python", "-I", "-m", "evo_ma.role_b", "--case", "/input/case.json", "--mock"]
    assert not any("EVO_LLM_API_KEY" in name or name == "APPTAINER_BIND" or "PROXY" in name for name in environment)
    assert "/sys/fs/cgroup:/sys/fs/cgroup:ro" in command
    assert "512M" in command and command[command.index("--pids-limit") + 1] == "64"
    assert not any(":/control:" in arg for arg in command)
    assert not any("resolv.conf" in arg for arg in command)
    snapshot = json.loads((Path(result["input_directory"]) / "case.json").read_text())
    assert set(snapshot) == {"task", "context", "model_responses"}
    assert result["network"] == "none"


@pytest.mark.skipif(os.name == "nt", reason="Linux mount paths intentionally reject Windows drive colons")
def test_real_key_only_in_environment_and_control_shared(launcher, case_file, monkeypatch):
    secret = "synthetic-test-secret"
    monkeypatch.setenv("EVO_LLM_API_KEY", secret)
    captured = []
    monkeypatch.setattr(launcher, "capture_bounded", lambda command, environment:
                        captured.append((command, environment)) or {"ok": True, "stdout": "{}"})
    first = launcher.execute(case_file, real=True)
    case = json.loads(case_file.read_text())
    case["task"]["assigned_agent"] = "reviewer"
    case_file.write_text(json.dumps(case))
    second = launcher.execute(case_file, real=True)
    assert first["work_directory"] != second["work_directory"]
    for command, environment in captured:
        assert "--net" not in command
        assert environment["APPTAINERENV_EVO_LLM_API_KEY"] == secret
        assert "EVO_LLM_API_KEY" not in environment
        assert secret not in json.dumps(command)
        assert f"{launcher.SANDBOX_ROOT / 'role-b-control'}:/control:rw" in command
        assert "/etc/resolv.conf:/etc/resolv.conf:ro" in command
    for result in (first, second):
        snapshot = (Path(result["input_directory"]) / "case.json").read_text()
        assert "model_responses" not in snapshot and secret not in snapshot


@pytest.mark.parametrize("field", ["api_key", "credentials", "Authorization", "EVO_LLM_API_KEY", "access_token"])
def test_nested_credentials_rejected_before_snapshot(launcher, case_file, field):
    case = json.loads(case_file.read_text())
    case["context"]["resume_state"] = {"nested": [{field: "synthetic-test-secret"}]}
    case_file.write_text(json.dumps(case))
    with pytest.raises(ValueError):
        launcher.execute(case_file, real=False)
    assert not (launcher.SANDBOX_ROOT / "role-b").exists()


@pytest.mark.parametrize("changes", [
    {"task": {"assigned_agent": "coder"}}, {"task": {"scope_id": "../../other"}},
    {"context": {"messages": [{"scope_id": "private-B"}]}},
    {"context": {"memories": [{"scope_id": "private-A", "owner_agent": "reviewer"}]}},
])
def test_role_and_scope_mismatch_rejected(launcher, case_file, changes):
    case = json.loads(case_file.read_text())
    for key, value in changes.items():
        case[key].update(value)
    case_file.write_text(json.dumps(case))
    with pytest.raises(ValueError):
        launcher.read_case(case_file, False)


def test_real_startup_without_key_is_closed(launcher, case_file, monkeypatch):
    monkeypatch.delenv("EVO_LLM_API_KEY", raising=False)
    with pytest.raises(ValueError):
        launcher.execute(case_file, real=True)
    assert not (launcher.SANDBOX_ROOT / "role-b").exists()


@pytest.mark.skipif(os.name == "nt", reason="Linux symlink and mount boundary")
def test_case_or_mount_symlink_is_rejected(launcher, case_file, tmp_path):
    linked_case = tmp_path / "linked.json"
    linked_case.symlink_to(case_file)
    with pytest.raises(ValueError):
        launcher.read_case(linked_case, False)
    redirected = launcher.SANDBOX_ROOT / "role-b"
    redirected.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        launcher.execute(case_file, real=False)
    with pytest.raises(ValueError):
        launcher._inside_root(tmp_path / "outside")


def test_cli_rejects_arbitrary_image_and_requires_explicit_mode(launcher, case_file):
    for arguments in (["--case", str(case_file)],
                      ["--case", str(case_file), "--mock", "--image", "unsafe.sif"]):
        with pytest.raises(SystemExit) as error:
            launcher.main(arguments)
        assert error.value.code == 2


def test_invalid_case_error_does_not_echo_input(launcher, case_file, capsys):
    case_file.write_text("synthetic-test-secret")
    assert launcher.main(["--case", str(case_file), "--mock"]) == 1
    output = capsys.readouterr().out
    assert "synthetic-test-secret" not in output
    assert json.loads(output)["status"] == "LAUNCH_ERROR"


@pytest.mark.skipif(os.name == "nt", reason="Linux subprocess group and selectors boundary")
def test_capture_enforces_output_deadline_and_redacts(launcher, monkeypatch):
    monkeypatch.setattr(launcher, "OUTPUT_LIMIT", 1024)
    environment = launcher.launcher_environment(False)
    environment["APPTAINERENV_EVO_LLM_API_KEY"] = "synthetic-test-secret"
    result = launcher.capture_bounded([sys.executable, "-c", "print('synthetic-test-secret')"], environment)
    assert result["ok"] and result["stdout"].strip() == "[redacted]"
    result = launcher.capture_bounded([sys.executable, "-c", "print('x'*100000)"], environment)
    assert not result["ok"] and result["status"] == "OUTPUT_LIMIT" and result["truncated"]
    assert len(result["stdout"]) + len(result["stderr"]) <= 1024
    monkeypatch.setattr(launcher, "TIMEOUT", 0.2)
    result = launcher.capture_bounded([sys.executable, "-c", "import time; time.sleep(5)"], environment)
    assert not result["ok"] and result["status"] == "TIMEOUT"


def test_worker_failure_preserves_consumed_usage(tmp_path, monkeypatch, capsys):
    from evo_ma import role_b
    from evo_ma.contracts import ModelUsage

    case = tmp_path / "case.json"
    case.write_text(json.dumps({"task": {"assigned_agent": "researcher", "scope_id": "private-A",
                    "task_id": "research-1", "run_id": "run-1", "goal": "Read evidence."}, "context": {}}))
    fake_model = SimpleNamespace(usage=ModelUsage(calls=1, prompt_tokens=10, completion_tokens=2, total_tokens=12))
    monkeypatch.setattr(role_b, "MockModelClient", lambda responses: fake_model)

    class FailingAgent:
        def step(self, *args):
            raise ValueError("synthetic-test-secret")

    monkeypatch.setattr(role_b, "ResearcherAgent", FailingAgent)
    monkeypatch.setattr(sys, "argv", ["role_b", "--case", str(case), "--mock"])
    assert role_b.main() == 1
    output = capsys.readouterr().out
    result = json.loads(output)
    assert not result["ok"] and result["usage"]["calls"] == 1 and result["usage"]["total_tokens"] == 12
    assert "synthetic-test-secret" not in output
