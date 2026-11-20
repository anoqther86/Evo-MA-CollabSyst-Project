"""Trusted dispatch and explicit reflection do not alter the public step result."""

import json
import os
import sys

import httpx
import pytest

from evo_ma import role_b

requires_linux_memory = pytest.mark.skipif(os.name == "nt", reason="The existing memory package uses Linux fcntl")


@pytest.fixture
def case_file(tmp_path):
    path = tmp_path / "case.json"
    path.write_text(json.dumps({"task": {"assigned_agent": "researcher", "scope_id": "training",
        "task_id": "train-1", "run_id": "run-1", "goal": "Learn a source-reading procedure."},
        "context": {"observations": [{"request_id": "source", "type": "tool", "status": "error",
            "payload": {"error": "body unavailable"}, "evidence_event_ids": ["event-source"]}]},
        "model_responses": [{"trigger": "Incomplete source", "lesson": "Fetch complete text before asserting facts.",
            "avoid": "Do not treat a snippet as source evidence.", "evidence_event_ids": ["event-source"]}]}))
    return path


def invoke(path, monkeypatch, *extra):
    monkeypatch.setattr(sys, "argv", ["role_b", "--case", str(path), "--mock", *extra])
    return role_b.main()


@requires_linux_memory
def test_reflection_is_one_budgeted_proposal_and_does_not_persist(case_file, monkeypatch, capsys):
    assert invoke(case_file, monkeypatch, "--agent-version", "v3", "--budget-profile", "experiment-v3", "--reflect") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] and result["usage"]["calls"] == 1
    assert result["reflection"]["evidence_event_ids"] == ["event-source"]
    assert "reply" not in result and result["mode"] == "mock"
    assert list(case_file.parent.iterdir()) == [case_file]


@pytest.mark.parametrize("version,profile", [("v1", "legacy"), ("v2", "experiment-v3"), ("v3", "repair-v2")])
def test_reflection_cannot_be_enabled_for_other_startups(case_file, monkeypatch, capsys, version, profile):
    monkeypatch.setattr(role_b, "MockModelClient", lambda _: pytest.fail("invalid reflection must not construct a model"))
    assert invoke(case_file, monkeypatch, "--agent-version", version, "--budget-profile", profile, "--reflect") == 1
    result = json.loads(capsys.readouterr().out)
    assert not result["ok"] and result["reflection"] is None and result["usage"]["calls"] == 0


@requires_linux_memory
def test_reflection_failure_retains_call_count_without_echoing_response(case_file, monkeypatch, capsys):
    data = json.loads(case_file.read_text())
    data["model_responses"][0]["evidence_event_ids"] = ["invisible-synthetic-test-secret"]
    case_file.write_text(json.dumps(data))
    assert invoke(case_file, monkeypatch, "--agent-version", "v3", "--budget-profile", "experiment-v3", "--reflect") == 1
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result["reflection"] is None and result["usage"]["calls"] == 1
    assert "synthetic-test-secret" not in output


@requires_linux_memory
def test_reflection_skips_without_evidence_or_model_call(case_file, monkeypatch, capsys):
    data = json.loads(case_file.read_text())
    data["context"]["observations"] = []
    case_file.write_text(json.dumps(data))
    assert invoke(case_file, monkeypatch, "--agent-version", "v3", "--budget-profile", "experiment-v3", "--reflect") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] and result["reflection"] is None and result["usage"]["calls"] == 0


@requires_linux_memory
def test_reflection_redacts_exact_environment_key(case_file, monkeypatch, capsys):
    monkeypatch.setenv("EVO_LLM_API_KEY", "synthetic-test-secret")
    data = json.loads(case_file.read_text())
    data["model_responses"][0]["lesson"] = "Do not print synthetic-test-secret."
    case_file.write_text(json.dumps(data))
    assert invoke(case_file, monkeypatch, "--agent-version", "v3", "--budget-profile", "experiment-v3", "--reflect") == 0
    output = capsys.readouterr().out
    assert "synthetic-test-secret" not in output and "[redacted]" in output


@requires_linux_memory
def test_reflection_real_path_uses_same_campaign_ledger_with_mocked_http(case_file, monkeypatch, capsys, tmp_path):
    from evo_ma.providers.profiles import build_client

    proposal = json.loads(case_file.read_text())["model_responses"][0]
    seen = []
    transport = httpx.MockTransport(lambda request: seen.append(request) or httpx.Response(200, json={
        "model": "deepseek-v4-pro", "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(proposal)}}],
        "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}}))
    control = tmp_path / "control"

    def bound_client(profile, environment, directory, **kwargs):
        assert str(directory) == "/control" and profile.agent_version == "v3"
        assert profile.budget_profile == "experiment-v3"
        return build_client(profile, {"EVO_LLM_API_KEY": "synthetic-test-secret",
            "EVO_LLM_CREDENTIAL_PROVIDER": "deepseek"}, control, transport=transport)

    monkeypatch.setattr(role_b, "build_client", bound_client)
    monkeypatch.setattr(sys, "argv", ["role_b", "--case", str(case_file), "--real", "--agent-version", "v3",
                                     "--budget-profile", "experiment-v3", "--reflect"])
    assert role_b.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert result["usage"]["calls"] == 1 and result["usage"]["total_tokens"] == 30 and len(seen) == 1
    call = json.loads((control / "experiment-v3-pro-0813.json").read_text())["calls"][0]
    assert call["metadata"]["agent_version"] == "v3" and call["metadata"]["provider_route"] == "deepseek"
    assert call["usage"]["total_tokens"] == 30


@pytest.mark.parametrize("role", ["researcher", "reviewer"])
def test_v3_role_selected_only_by_startup_not_case_flags(case_file, monkeypatch, capsys, role):
    import importlib
    module = importlib.import_module(f"evo_ma.agents.{role}")
    data = json.loads(case_file.read_text())
    data["task"]["assigned_agent"] = role
    data.update({"reflect": True, "reflection": True, "agent_version": "v1"})
    case_file.write_text(json.dumps(data))

    class SelectedV3:
        def step(self, task, context, services):
            return {"task_id": task.task_id, "kind": "ask_human", "payload": {
                "question_type": "clarification", "question": "v3 selected", "options": []}}

    monkeypatch.setattr(module, "ResearcherAgentV3" if role == "researcher" else "ReviewerAgentV3", SelectedV3)
    assert invoke(case_file, monkeypatch, "--agent-version", "v3", "--budget-profile", "experiment-v3") == 0
    result = json.loads(capsys.readouterr().out)
    assert result["reply"]["payload"]["question"] == "v3 selected"
    assert "reflection" not in result and result["usage"]["calls"] == 0
