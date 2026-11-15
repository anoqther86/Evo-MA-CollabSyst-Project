"""An additional Reviewer-only allowance cannot refill the original campaign."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os
from pathlib import Path
import sys

import httpx
import pytest

from evo_ma import role_b
from evo_ma.contracts import RoleExecutionResult
from evo_ma.providers.budgeted import BudgetLedger
from evo_ma.providers.profiles import build_client, select_profile
from test_v4_launcher import case_file, launcher
from test_v4_provider import invoke, response


PROFILE = "reviewer-repair-v4"
ENV = {"EVO_LLM_API_KEY": "synthetic-secret", "EVO_LLM_CREDENTIAL_PROVIDER": "deepseek"}


def client(tmp_path, handler):
    return build_client(select_profile("deepseek", "v4", PROFILE), ENV, tmp_path,
                        transport=httpx.MockTransport(handler))


def metadata(profile):
    return {"agent_version": "v4", "provider_route": "deepseek",
            "generation_parameters": profile.binding()["routes"]["deepseek"]["generation_parameters"]}


def test_100_total_attempts_include_success_failure_and_reconstructed_clients(tmp_path):
    seen = []
    usage = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110,
             "prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 20}
    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=response(usage)) if len(seen) % 2 else httpx.Response(500)
    for index in range(100):
        current = client(tmp_path, handler)
        result = invoke(current)
        assert result.ok is (index % 2 == 0)
    assert invoke(client(tmp_path, handler)).error.code == "BUDGET_EXCEEDED"
    data = json.loads(current.ledger.path.read_text())
    assert len(data["calls"]) == len(seen) == data["max_calls"] == 100
    assert data["binding"]["allowed_roles"] == ["reviewer"]
    assert data["calls"][0]["cache_usage"]["hit_tokens"] == 80
    assert data["calls"][1]["cache_usage"]["status"] == "unknown"
    assert BudgetLedger._charged_tokens(data["calls"][1]) == data["calls"][1]["reserved_tokens"]


def test_concurrent_final_slot_is_reserved_at_most_once(tmp_path):
    profile = select_profile("deepseek", "v4", PROFILE)
    ledger = BudgetLedger(tmp_path / profile.ledger_filename, profile.limits, profile.binding())
    def reserve(_):
        try:
            return ledger.reserve(100, "deepseek", profile.model, metadata(profile))
        except (OSError, ValueError):
            return None
    for index in range(99):
        assert reserve(index)
    with ThreadPoolExecutor(max_workers=8) as executor:
        slots = list(executor.map(reserve, range(16)))
    assert sum(item is not None for item in slots) == 1
    assert len(json.loads(ledger.path.read_text())["calls"]) == 100


def test_old_150_ledger_and_binding_are_unchanged_and_cannot_be_reused(tmp_path):
    old = select_profile("deepseek", "v4", "experiment-v4")
    ledger = BudgetLedger(tmp_path / old.ledger_filename, old.limits, old.binding())
    ledger.reserve(100, "deepseek", old.model, metadata(old))
    before = ledger.path.read_bytes()
    current = client(tmp_path, lambda _: httpx.Response(200, json=response()))
    assert invoke(current).ok
    assert ledger.path.read_bytes() == before
    assert old.limits.max_calls == old.binding()["max_calls"] == 150
    assert old.binding()["max_calls_by_agent"] == {"v3": 150, "v4": 150}
    assert current.ledger.path.name == "reviewer-repair-v4-pro-0813.json"
    current.ledger.path.write_bytes(before)
    rejected = client(tmp_path, lambda _: pytest.fail("wrong campaign binding must stop before HTTP"))
    assert invoke(rejected).error.code == "BUDGET_EXCEEDED"


def test_new_allowance_cannot_override_ledger_or_increase_limits(tmp_path):
    profile = select_profile("deepseek", "v4", PROFILE)
    with pytest.raises(ValueError, match="override"):
        build_client(profile, ENV, tmp_path, legacy_ledger_path=tmp_path / "new-budget.json")
    with pytest.raises(ValueError, match="limits"):
        build_client(replace(profile, limits=replace(profile.limits, max_calls=101)), ENV, tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("provider,version", [("hkust-deepseek", "v4"), ("deepseek", "v3"),
                                             ("deepseek", "v2"), ("deepseek", "v1")])
def test_repair_profile_rejects_other_providers_and_versions(launcher, provider, version):
    with pytest.raises(ValueError):
        select_profile(provider, version, PROFILE)
    with pytest.raises(ValueError):
        launcher.validate_startup(provider, version, PROFILE)


def test_launcher_rejects_researcher_before_credentials_or_files(launcher, case_file, monkeypatch):
    data = json.loads(case_file.read_text())
    data.update(assigned_agent="reviewer", role="reviewer", budget_profile=PROFILE)
    case_file.write_text(json.dumps(data))
    monkeypatch.setattr(launcher, "launcher_environment", lambda *args: pytest.fail("role rejected before credentials"))
    with pytest.raises(ValueError, match="reviewer tasks"):
        launcher.execute(case_file, real=True, agent_version="v4", budget_profile=PROFILE)
    assert list(case_file.parent.iterdir()) == [case_file]


@pytest.mark.parametrize("mode", ["--mock", "--real"])
def test_worker_rejects_researcher_before_model_construction(case_file, monkeypatch, capsys, mode):
    monkeypatch.setattr(role_b, "MockModelClient", lambda *a, **kw: pytest.fail("no model construction"))
    monkeypatch.setattr(role_b, "build_client", lambda *a, **kw: pytest.fail("no model construction"))
    monkeypatch.setattr(sys, "argv", ["role_b", "--case", str(case_file), mode, "--agent-version", "v4",
                                     "--budget-profile", PROFILE])
    assert role_b.main() == 1
    result = RoleExecutionResult.model_validate_json(capsys.readouterr().out)
    assert not result.ok and result.usage.calls == 0


@pytest.mark.parametrize("enabled", [True, False])
def test_worker_reviewer_dispatch_and_cache_layout_remain_trusted(case_file, monkeypatch, capsys, enabled):
    from evo_ma.agents import reviewer
    data = json.loads(case_file.read_text())
    data["task"]["assigned_agent"] = "reviewer"
    data["cache_layout"] = not enabled
    case_file.write_text(json.dumps(data))
    selected = []
    class Agent:
        def __init__(self, *, cache_layout):
            selected.append(cache_layout)
        def step(self, task, context, services):
            return {"task_id": task.task_id, "kind": "ask_human", "payload": {
                "question_type": "clarification", "question": "reviewer selected", "options": []}}
    monkeypatch.setattr(reviewer, "ReviewerAgentV4", Agent)
    monkeypatch.setattr(sys, "argv", ["role_b", "--case", str(case_file), "--mock", "--agent-version", "v4",
        "--budget-profile", PROFILE, "--cache-layout", "on" if enabled else "off"])
    assert role_b.main() == 0
    captured = capsys.readouterr()
    assert RoleExecutionResult.model_validate_json(captured.out).ok and selected == [enabled]
    assert json.loads(captured.err) == {"event": "provider_cache_usage", "cache_usage": []}


@pytest.mark.skipif(os.name == "nt", reason="Apptainer uses Linux paths")
def test_new_launcher_paths_are_separate_and_original_r6_still_selected(launcher, case_file, tmp_path, monkeypatch):
    root = tmp_path / "sandbox"
    root.mkdir()
    old_image = root / "images/role-b-v4-r6-python311.sif"
    new_image = root / "images/role-b-v4-reviewer-r12-python311.sif"
    old_image.parent.mkdir()
    for image in (old_image, new_image):
        image.write_bytes(b"synthetic image")
    monkeypatch.setattr(launcher, "SANDBOX_ROOT", root)
    monkeypatch.setattr(launcher, "V4_IMAGE", old_image)
    monkeypatch.setattr(launcher, "V4_REVIEWER_REPAIR_IMAGE", new_image)
    monkeypatch.setattr(launcher, "launcher_environment", lambda *a: {})
    seen = []
    monkeypatch.setattr(launcher, "capture_bounded", lambda command, environment, **kwargs:
                        seen.append(command) or {"ok": True, "stdout": "{}", "stderr": ""})
    data = json.loads(case_file.read_text())
    data["task"]["assigned_agent"] = "reviewer"
    case_file.write_text(json.dumps(data))
    current = launcher.execute(case_file, real=True, agent_version="v4", budget_profile=PROFILE)
    original = launcher.execute(case_file, real=True, agent_version="v4", budget_profile="experiment-v4")
    assert str(new_image) in seen[0] and str(old_image) in seen[1]
    assert f"{root / 'role-b-v4-reviewer-repair-control'}:/control:rw" in seen[0]
    assert f"{root / 'role-b-v4-control'}:/control:rw" in seen[1]
    assert "/role-b-reviewer-repair-v4/" in current["work_directory"]
    assert "/role-b-experiment-v4/" in original["work_directory"]
    assert current["cache_usage"] == [] and current["cache_layout"] is True


def test_reflection_cannot_spend_reviewer_repair_allowance(launcher):
    with pytest.raises(ValueError, match="Reflection"):
        launcher.validate_startup("deepseek", "v4", PROFILE, reflection=True)
