"""CLI boundaries and process-style workflows, with no real providers/tools."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from evo_ma.cli import main
from evo_ma.config import SETTING_NAMES, load_settings, read_env_file

REPOSITORY = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def clean_settings(monkeypatch):
    for name in SETTING_NAMES:
        monkeypatch.delenv(name, raising=False)
    # Tests do not inherit the checkout owner's untracked .env.
    monkeypatch.setattr("evo_ma.config.source_repository", lambda: None)


def invoke(capsys, *arguments):
    code = main(list(arguments))
    output = json.loads(capsys.readouterr().out)
    return code, output


def case_file(tmp_path, case, name="case.json"):
    path = tmp_path / name
    path.write_text(json.dumps(case), encoding="utf-8")
    return str(path)


def test_help_describes_mode_and_exit_codes(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    output = capsys.readouterr().out
    assert "mock" in output and "Exit codes" in output
    assert "agent-test" in output and "approve" in output


def test_doctor_is_offline_and_does_not_print_secret(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("EVO_LLM_API_KEY", "secret-not-for-output")
    code, result = invoke(capsys, "doctor", "--offline", "--data-dir", str(tmp_path / "data"))
    assert code == 0 and result["offline"] is True
    assert result["mode"] == "mock"
    assert result["api_key_configured"] is True
    assert "secret-not-for-output" not in json.dumps(result)
    assert not (tmp_path / "data").exists()


def test_real_mode_never_silently_uses_mock(tmp_path, capsys):
    task = case_file(tmp_path, {"goal": "do work", "mode": "mock"})
    code, result = invoke(capsys, "run", "--task", task, "--run-id", "real-denied",
                          "--data-dir", str(tmp_path / "data"))
    assert code == 2 and "Real execution is unavailable" in result["error"]["message"]
    assert not (tmp_path / "data" / "runs" / "real-denied" / "state.json").exists()


def test_team_post_can_disable_search_and_freeze_learning_for_one_run(tmp_path, capsys):
    data = tmp_path / "workspace"
    path = case_file(tmp_path, {"scripts": {"coordinator": [
        {"kind": "submit", "payload": {"result_type": "answer", "summary": "Received.",
                                      "artifact_refs": [], "evidence_event_ids": []}}]}})
    code, _ = invoke(capsys, "team", "create", "--session", "demo", "--data-dir", str(data))
    assert code == 0
    code, result = invoke(capsys, "team", "post", "--session", "demo", "--run-id", "one",
                          "--goal", "Read the supplied worksheet.", "--case", path, "--data-dir", str(data),
                          "--no-web-search", "--frozen-memory")
    assert code == 0 and result["status"] == "DONE"
    options = json.loads((data / "runs" / "one" / "state.json").read_bytes())["team_options"]
    assert options["learn_memory"] is False and options["web_search"] is False


def test_configuration_uses_literal_values_and_environment_precedence(tmp_path, monkeypatch):
    env = tmp_path / "settings.env"
    env.write_text("EVO_MODE=mock\nEVO_LLM_PROVIDER=deepseek\nEVO_LLM_API_KEY='$(never-execute)'\n", encoding="utf-8")
    monkeypatch.setenv("EVO_LLM_PROVIDER", "hkgai")
    settings = load_settings(data_dir=tmp_path / "data", env_file=env)
    assert settings.provider == "hkgai" and settings.mode == "mock"
    assert settings.api_key == "$(never-execute)"
    assert "never-execute" not in repr(settings)


def test_config_errors_do_not_echo_sensitive_values(tmp_path, capsys):
    env = tmp_path / "bad.env"
    env.write_text("EVO_LLM_API_KEY='sensitive-value\n", encoding="utf-8")
    code, output = invoke(capsys, "doctor", "--offline", "--env-file", str(env))
    assert code == 2
    assert "sensitive-value" not in json.dumps(output)


def test_unapproved_provider_and_repository_data_are_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("EVO_LLM_PROVIDER", "openai")
    with pytest.raises(ValueError, match="Only deepseek and hkgai"):
        load_settings(data_dir=tmp_path / "data")
    monkeypatch.delenv("EVO_LLM_PROVIDER")
    monkeypatch.setattr("evo_ma.config.source_repository", lambda: tmp_path)
    with pytest.raises(ValueError, match="outside"):
        load_settings(data_dir=tmp_path / "runtime_data")


def test_unknown_env_fields_rejected_without_shell_evaluation(tmp_path):
    env = tmp_path / "bad.env"
    env.write_text("UNRELATED_KEY=private\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported configuration name"):
        read_env_file(env)


@pytest.mark.parametrize("role", ["coordinator", "researcher", "coder", "reviewer"])
def test_agent_test_offer_is_bounded_and_mock(role, tmp_path, capsys):
    case = {
        "mode": "mock",
        "task": {"run_id": "single", "task_id": "single-task", "assigned_agent": role,
                 "scope_id": "single-scope", "goal": "Accept this development task"},
        "context": {"phase": "offer"},
        "replies": [],
    }
    path = case_file(tmp_path, case)
    code, output = invoke(capsys, "agent-test", "--agent", role, "--case", path, "--mock",
                          "--data-dir", str(tmp_path / "data"))
    assert code == 0 and output["ok"] is True
    assert output["reply"]["kind"] == "accept"
    assert output["mode"] == "mock" and output["isolation_verified"] is False


def test_agent_test_rejects_role_impersonation(tmp_path, capsys):
    path = case_file(tmp_path, {
        "task": {"run_id": "single", "task_id": "task", "assigned_agent": "coder",
                 "scope_id": "scope", "goal": "Read"}, "context": {}, "replies": [],
    })
    code, output = invoke(capsys, "agent-test", "--agent", "researcher", "--case", path, "--mock")
    assert code == 2 and "match task.assigned_agent" in output["error"]["message"]


def test_custom_role_receives_fixed_model_responses_via_cli(tmp_path):
    fixture = REPOSITORY / "fixtures/dev/end_to_end/model_backed_agent.json"
    process_env = {key: value for key, value in os.environ.items() if key not in SETTING_NAMES}
    result = subprocess.run([
        sys.executable, "-m", "evo_ma", "agent-test", "--agent", "researcher",
        "--case", str(fixture), "--mock", "--implementation", "evo_ma.examples:ModelReplyExample",
        "--data-dir", str(tmp_path / "data"),
    ], cwd=tmp_path, env=process_env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["ok"] is True and output["mode"] == "mock"
    assert output["reply"]["kind"] == "submit"
    assert output["reply"]["task_id"] == "example-research-task"
    assert "reached the custom role" in output["reply"]["payload"]["summary"]
    assert output["usage"]["calls"] == 1
    assert output["isolation_verified"] is False


def test_model_response_fixture_cannot_override_bound_task(tmp_path, capsys):
    case = json.loads((REPOSITORY / "fixtures/dev/end_to_end/model_backed_agent.json").read_text())
    case["model_responses"][0]["task_id"] = "another-task"
    fixture = case_file(tmp_path, case)
    code, output = invoke(capsys, "agent-test", "--agent", "researcher", "--case", fixture,
                          "--mock", "--implementation", "evo_ma.examples:ModelReplyExample")
    assert code == 1 and output["ok"] is False
    assert output["error"]["code"] == "INVALID_REPLY"


def test_agent_test_cannot_select_implementation_from_task_json(tmp_path, capsys):
    path = case_file(tmp_path, {"implementation": "os:system", "task": {}, "context": {}})
    code, _ = invoke(capsys, "agent-test", "--agent", "coder", "--case", path, "--mock")
    assert code == 2


def test_approve_requires_content_hash_before_queueing(tmp_path, capsys):
    code, output = invoke(capsys, "approve", "--run-id", "absent", "--request-id", "request-1",
                          "--decision", "approve", "--data-dir", str(tmp_path / "data"))
    assert code == 2 and "--action-hash" in output["error"]["message"]
    assert not (tmp_path / "data" / "inbox").exists()


def test_private_chat_requires_target_and_rejects_bad_session(tmp_path, capsys):
    code, _ = invoke(capsys, "chat", "--mode", "private", "--session", "test", "--message", "hello",
                     "--mock", "--data-dir", str(tmp_path / "data"))
    assert code == 2
    code, _ = invoke(capsys, "chat", "--mode", "group", "--session", "../bad", "--message", "hello",
                     "--mock", "--data-dir", str(tmp_path / "data"))
    assert code == 2


def test_four_role_fixture_keeps_mock_evidence_and_artifact_refs(tmp_path, capsys):
    data = tmp_path / "data"
    fixture = REPOSITORY / "fixtures/dev/end_to_end/task.json"
    code, output = invoke(capsys, "run", "--task", str(fixture), "--run-id", "four-roles",
                          "--mock", "--data-dir", str(data))
    assert code == 0 and output["status"] == "DONE"
    assert output["mode"] == "mock" and output["grading"] == "ungraded"
    assert {item["agent"] for item in output["tasks"]} == {"coordinator", "researcher", "coder", "reviewer"}
    state = json.loads((data / "runs/four-roles/state.json").read_text())
    assert len(state["artifacts"]) == 2
    assert state["real_isolation_verified"] is False
    original_start = state["started_at"]
    code, _ = invoke(capsys, "run", "--task", str(fixture), "--run-id", "four-roles",
                     "--mock", "--data-dir", str(data))
    assert code == 2
    assert json.loads((data / "runs/four-roles/state.json").read_text())["started_at"] == original_start


def test_reoffer_fixture_reuses_child_id_and_keeps_decline_event(tmp_path, capsys):
    data = tmp_path / "data"
    fixture = REPOSITORY / "fixtures/dev/end_to_end/reoffer.json"
    code, output = invoke(capsys, "run", "--task", str(fixture), "--run-id", "reoffer",
                          "--mock", "--data-dir", str(data))
    assert code == 0 and output["status"] == "DONE"
    assert len(output["tasks"]) == 2
    child = next(task for task in output["tasks"] if task["agent"] == "researcher")
    assert child["invitation_round"] == 2 and child["status"] == "DONE"
    state = json.loads((data / "runs/reoffer/state.json").read_text())
    assert any(event["type"] == "action" and event["data"].get("kind") == "decline"
               for event in state["events"])


def test_human_reply_across_cli_processes_does_not_directly_write_state(tmp_path):
    data = tmp_path / "data"
    fixture = REPOSITORY / "fixtures/dev/end_to_end/clarification.json"
    process_env = {key: value for key, value in os.environ.items() if key not in SETTING_NAMES}
    process_env["EVO_MODE"] = "mock"

    def command(*arguments):
        result = subprocess.run([sys.executable, "-m", "evo_ma", *arguments,
                                 "--data-dir", str(data)], cwd=tmp_path, env=process_env,
                                capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)

    waiting = command("run", "--task", str(fixture), "--run-id", "human-wait", "--mock")
    assert waiting["status"] == "WAITING_HUMAN"
    pending = waiting["pending_requests"][0]
    request_id = pending["request_id"]
    state_path = data / "runs/human-wait/state.json"
    before_bytes = state_path.read_bytes()
    before = json.loads(before_bytes)
    answer_file = tmp_path / "answer.txt"
    answer_file.write_text("中文", encoding="utf-8")
    command("status", "--run-id", "human-wait")
    command("reply", "--run-id", "human-wait", "--request-id", request_id,
            "--answer-file", str(answer_file))
    assert state_path.read_bytes() == before_bytes
    finished = command("resume", "--run-id", "human-wait")
    assert finished["status"] == "DONE"
    after = json.loads(state_path.read_text())
    assert after["root_task_id"] == before["root_task_id"]
    assert after["started_at"] == before["started_at"]
    assert after["deadline_epoch"] == before["deadline_epoch"]
    assert after["requests"][request_id]["status"] != "PENDING"
    assert finished["execution_time_s"] >= 0


@pytest.mark.parametrize("decision", ["approve", "deny"])
def test_private_share_cli_binds_approval_before_creating_child(decision, tmp_path, capsys):
    data = tmp_path / "data"
    case = json.loads((REPOSITORY / "fixtures/dev/end_to_end/private_share.json").read_text())
    case["goal"] = "PRIVATE_SENTINEL should stay in the original conversation"
    fixture = case_file(tmp_path, case)
    code, output = invoke(capsys, "run", "--task", fixture, "--run-id", "share",
                          "--mock", "--data-dir", str(data))
    assert code == 0 and output["status"] == "WAITING_HUMAN"
    state_path = data / "runs/share/state.json"
    before_bytes = state_path.read_bytes()
    assert len(json.loads(before_bytes)["tasks"]) == 1
    pending = output["pending_requests"][0]
    request_id = pending["request_id"]
    action_hash = pending["prepared_action"]["action_hash"]
    code, _ = invoke(capsys, "approve", "--run-id", "share", "--request-id", request_id,
                     "--decision", "approve", "--action-hash", "0" * 64, "--data-dir", str(data))
    assert code == 2 and state_path.read_bytes() == before_bytes
    arguments = ["approve", "--run-id", "share", "--request-id", request_id, "--decision", decision,
                 "--data-dir", str(data)]
    if decision == "approve":
        arguments += ["--action-hash", action_hash]
    code, _ = invoke(capsys, *arguments)
    assert code == 0 and state_path.read_bytes() == before_bytes
    code, finished = invoke(capsys, "resume", "--run-id", "share", "--data-dir", str(data))
    assert code == 0 and finished["status"] == "DONE"
    state = json.loads(state_path.read_text())
    assert len(state["tasks"]) == (2 if decision == "approve" else 1)
    if decision == "approve":
        child = next(task for task in state["tasks"].values() if task["input"]["assigned_agent"] == "researcher")
        assert "PRIVATE_SENTINEL" not in child["input"]["goal"]
        assert all("PRIVATE_SENTINEL" not in message["content"] for message in state["messages"]
                   if message["scope_id"] == child["input"]["scope_id"])


@pytest.mark.parametrize("role", ["coordinator", "researcher", "coder", "reviewer"])
def test_private_chat_keeps_only_its_human_and_role_in_scope(role, tmp_path, capsys):
    data = tmp_path / "data"
    code, output = invoke(capsys, "chat", "--mode", "private", "--agent", role,
                          "--session", "private-demo", "--run-id", "private-message",
                          "--message", "PRIVATE_SENTINEL", "--mock", "--data-dir", str(data))
    assert code == 0 and output["status"] == "DONE"
    state = json.loads((data / "runs/private-message/state.json").read_text())
    assert state["scopes"] == {f"private:{role}:private-demo": ["human", role]}
    assert {task["input"]["assigned_agent"] for task in state["tasks"].values()} == {role}


def test_installed_isolated_worker_exchanges_json_without_loading_cwd(tmp_path):
    # The real security sandbox is not claimed here: this verifies only the
    # installed Python -I worker protocol and exclusion of the working directory.
    (tmp_path / "sitecustomize.py").write_text("raise RuntimeError('CWD_IMPORTED')\n", encoding="utf-8")
    request = {
        "execution_id": "worker-smoke", "mode": "mock",
        "task": {"run_id": "worker-run", "task_id": "worker-task", "assigned_agent": "coder",
                 "scope_id": "worker-scope", "goal": "Accept a mock task"},
        "context": {"phase": "offer"},
    }
    result = subprocess.run([sys.executable, "-I", "-m", "evo_ma.role_worker"],
                            input=json.dumps(request), cwd=tmp_path, capture_output=True,
                            text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    output = json.loads(result.stdout)
    assert output["execution_id"] == "worker-smoke"
    assert output["ok"] is True and output["reply"]["kind"] == "accept"
