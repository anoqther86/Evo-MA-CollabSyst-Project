"""Trusted V4 runtime controls are never selected by task or model text."""

import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys

import pytest

from evo_ma import role_b
from evo_ma.contracts import RoleExecutionResult


@pytest.fixture
def launcher():
    path = Path(__file__).resolve().parents[2] / "scripts/local/run_role_b.py"
    spec = importlib.util.spec_from_file_location("v4_test_launcher", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def case_file(tmp_path):
    path = tmp_path / "case.json"
    path.write_text(json.dumps({"task": {"assigned_agent": "researcher", "scope_id": "scope-v4",
        "task_id": "task-1", "run_id": "run-1", "goal": "Explain a concept."},
        "context": {"resume_state": {"cache_layout": False, "provider": "hkust-deepseek"}},
        "cache_layout": False, "agent_version": "v1", "budget_profile": "legacy"}))
    return path


@pytest.mark.parametrize("role", ["researcher", "reviewer"])
@pytest.mark.parametrize("enabled", [True, False])
def test_worker_layout_bound_to_trusted_argument(case_file, monkeypatch, capsys, role, enabled):
    module = importlib.import_module(f"evo_ma.agents.{role}")
    data = json.loads(case_file.read_text())
    data["task"]["assigned_agent"] = role
    data["cache_layout"] = not enabled
    data["context"]["resume_state"]["cache_layout"] = not enabled
    case_file.write_text(json.dumps(data))
    selected = []
    class Agent:
        def __init__(self, *, cache_layout):
            selected.append(cache_layout)
        def step(self, task, context, services):
            return {"task_id": task.task_id, "kind": "ask_human", "payload": {
                "question_type": "clarification", "question": "v4 selected", "options": []}}
    monkeypatch.setattr(module, "ResearcherAgentV4" if role == "researcher" else "ReviewerAgentV4", Agent, raising=False)
    monkeypatch.setattr(sys, "argv", ["role_b", "--case", str(case_file), "--mock", "--agent-version", "v4",
                                     "--budget-profile", "experiment-v4", "--cache-layout", "on" if enabled else "off"])
    assert role_b.main() == 0
    captured = capsys.readouterr()
    result = RoleExecutionResult.model_validate_json(captured.out)
    assert selected == [enabled] and result.reply.payload.question == "v4 selected"
    event = json.loads(captured.err)
    assert event == {"event": "provider_cache_usage", "cache_usage": []}


@pytest.mark.parametrize("version,profile", [("v1", "legacy"), ("v2", "repair-v2"),
                                             ("v3", "experiment-v3"), ("v3", "experiment-v4")])
def test_worker_rejects_layout_off_for_non_v4(case_file, monkeypatch, capsys, version, profile):
    monkeypatch.setattr(role_b, "MockModelClient", lambda _: pytest.fail("must reject before constructing model"))
    monkeypatch.setattr(sys, "argv", ["role_b", "--case", str(case_file), "--mock", "--agent-version", version,
                                     "--budget-profile", profile, "--cache-layout", "off"])
    assert role_b.main() == 1
    assert not json.loads(capsys.readouterr().out)["ok"]


@pytest.mark.parametrize("provider,version,profile,cache_layout", [
    ("hkust-deepseek", "v4", "experiment-v4", True),
    ("deepseek", "v4", "experiment-v3", True),
    ("deepseek", "v2", "experiment-v4", True),
    ("deepseek", "v3", "experiment-v4", False),
    ("deepseek", "v4", "experiment-v4", "on")])
def test_launcher_rejects_untrusted_layout_or_unsupported_route(launcher, provider, version, profile, cache_layout):
    with pytest.raises(ValueError):
        launcher.validate_startup(provider, version, profile, cache_layout=cache_layout)


@pytest.mark.skipif(os.name == "nt", reason="Fixed Apptainer mount paths are Linux paths")
@pytest.mark.parametrize("version,enabled", [("v4", True), ("v4", False), ("v3", True)])
def test_launcher_uses_one_v4_control_mount_and_extracts_cache_metadata(launcher, case_file, tmp_path, monkeypatch, version, enabled):
    root = tmp_path / "sandbox"
    image = root / "images/role-b-v4-python311.sif"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"synthetic image")
    monkeypatch.setattr(launcher, "SANDBOX_ROOT", root)
    monkeypatch.setattr(launcher, "V4_IMAGE", image)
    monkeypatch.setattr(launcher, "launcher_environment", lambda real, provider: {})
    diagnostic = [{"request_id": "request-1", "status": "ok", "provider_usage": {"prompt_tokens": 100},
                   "cache_usage": {"status": "unknown", "hit_tokens": None, "miss_tokens": None,
                                   "cached_tokens": None, "prompt_tokens": 100}}]
    captured = []
    def capture(command, environment, *, timeout):
        captured.append(command)
        return {"ok": True, "stdout": "{}", "stderr": "unrelated log\n" + json.dumps({
            "event": "provider_cache_usage", "cache_usage": diagnostic})}
    monkeypatch.setattr(launcher, "capture_bounded", capture)
    result = launcher.execute(case_file, real=True, agent_version=version,
                              budget_profile="experiment-v4", cache_layout=enabled)
    command = captured[0]
    assert str(image) in command
    assert f"{root / 'role-b-v4-control'}:/control:rw" in command
    assert not any("v3-control" in item for item in command)
    if version == "v4":
        assert command[command.index("--cache-layout") + 1] == ("on" if enabled else "off")
    else:
        assert "--cache-layout" not in command
    assert result["cache_usage"] == diagnostic and result["cache_layout"] == (enabled if version == "v4" else None)
    snapshot = json.loads((Path(result["input_directory"]) / "case.json").read_text())
    assert "cache_layout" not in snapshot and "budget_profile" not in snapshot
    assert "model_responses" not in snapshot
