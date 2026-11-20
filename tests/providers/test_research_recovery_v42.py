"""Coding application calls share a new bounded allowance without refilling old ones."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import importlib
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


PROFILE = "research-recovery-v42"
ENV = {"EVO_LLM_API_KEY": "synthetic-secret", "EVO_LLM_CREDENTIAL_PROVIDER": "deepseek"}


def client(tmp_path, handler):
    return build_client(select_profile("deepseek", "v4", PROFILE), ENV, tmp_path,
                        transport=httpx.MockTransport(handler))


def metadata(profile):
    return {"agent_version": "v4", "provider_route": "deepseek",
            "generation_parameters": profile.binding()["routes"]["deepseek"]["generation_parameters"]}


def test_50_total_attempts_include_success_failure_and_fresh_clients(tmp_path):
    seen = []
    usage = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110,
             "prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 20}
    def handler(request):
        seen.append(request)
        body = json.loads(request.content)
        assert body["model"] == "deepseek-v4-pro" and body["thinking"] == {"type": "disabled"}
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        return httpx.Response(200, json=response(usage)) if len(seen) % 2 else httpx.Response(500)
    for index in range(50):
        current = client(tmp_path, handler)
        assert invoke(current).ok is (index % 2 == 0)
    assert invoke(client(tmp_path, handler)).error.code == "BUDGET_EXCEEDED"
    data = json.loads(current.ledger.path.read_text())
    assert len(data["calls"]) == len(seen) == data["max_calls"] == 50
    assert data["binding"]["allowed_roles"] == ["researcher", "reviewer"]
    assert data["calls"][0]["cache_usage"]["hit_tokens"] == 80
    assert data["calls"][1]["cache_usage"]["status"] == "unknown"
    assert BudgetLedger._charged_tokens(data["calls"][1]) == data["calls"][1]["reserved_tokens"]


def test_concurrent_final_slot_cannot_overspend(tmp_path):
    profile = select_profile("deepseek", "v4", PROFILE)
    ledger = BudgetLedger(tmp_path / profile.ledger_filename, profile.limits, profile.binding())
    def reserve(_):
        try:
            return ledger.reserve(100, "deepseek", profile.model, metadata(profile))
        except (OSError, ValueError):
            return None
    for index in range(49):
        assert reserve(index)
    with ThreadPoolExecutor(max_workers=8) as executor:
        slots = list(executor.map(reserve, range(16)))
    assert sum(item is not None for item in slots) == 1
    assert len(json.loads(ledger.path.read_text())["calls"]) == 50


@pytest.mark.parametrize("prior_name,limit", [("experiment-v4", 150), ("application-repair-v4", 150), ("reviewer-repair-v4", 100), ("application-v4", 48)])
def test_prior_ledgers_unchanged_and_cross_campaign_rejected(tmp_path, prior_name, limit):
    prior = select_profile("deepseek", "v4", prior_name)
    ledger = BudgetLedger(tmp_path / prior.ledger_filename, prior.limits, prior.binding())
    ledger.reserve(100, "deepseek", prior.model, metadata(prior))
    before = ledger.path.read_bytes()
    current = client(tmp_path, lambda _: httpx.Response(200, json=response()))
    assert invoke(current).ok
    assert ledger.path.read_bytes() == before
    assert prior.limits.max_calls == prior.binding()["max_calls"] == limit
    assert current.ledger.path.name == "research-recovery-v42-pro.json"
    current.ledger.path.write_bytes(before)
    rejected = client(tmp_path, lambda _: pytest.fail("prior ledger must stop before HTTP"))
    assert invoke(rejected).error.code == "BUDGET_EXCEEDED"


def test_cannot_override_ledger_or_inflate_limits(tmp_path):
    profile = select_profile("deepseek", "v4", PROFILE)
    with pytest.raises(ValueError, match="override"):
        build_client(profile, ENV, tmp_path, legacy_ledger_path=tmp_path / "other.json")
    with pytest.raises(ValueError, match="limits"):
        build_client(replace(profile, limits=replace(profile.limits, max_calls=51)), ENV, tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("provider,version", [("hkust-deepseek", "v4"), ("deepseek", "v3"),
                                             ("deepseek", "v2"), ("deepseek", "v1")])
def test_unsupported_routes_versions_rejected(launcher, provider, version):
    with pytest.raises(ValueError):
        select_profile(provider, version, PROFILE)
    with pytest.raises(ValueError):
        launcher.validate_startup(provider, version, PROFILE)


@pytest.mark.parametrize("role", ["researcher", "reviewer"])
@pytest.mark.parametrize("enabled", [True, False])
def test_both_workers_use_trusted_layout(case_file, monkeypatch, capsys, role, enabled):
    module = importlib.import_module(f"evo_ma.agents.{role}")
    data = json.loads(case_file.read_text())
    data["task"]["assigned_agent"] = role
    data["cache_layout"] = not enabled
    case_file.write_text(json.dumps(data))
    selected = []
    class Agent:
        def __init__(self, *, cache_layout, proposal_audit=False):
            selected.append((cache_layout, proposal_audit))
        def step(self, task, context, services):
            return {"task_id": task.task_id, "kind": "ask_human", "payload": {
                "question_type": "clarification", "question": "application role selected", "options": []}}
    monkeypatch.setattr(module, "ResearcherAgentV4" if role == "researcher" else "ReviewerAgentV4", Agent)
    monkeypatch.setattr(sys, "argv", ["role_b", "--case", str(case_file), "--mock", "--agent-version", "v4",
        "--budget-profile", PROFILE, "--cache-layout", "on" if enabled else "off"])
    assert role_b.main() == 0
    captured = capsys.readouterr()
    assert RoleExecutionResult.model_validate_json(captured.out).ok and selected == [(enabled, role == "researcher")]
    assert json.loads(captured.err) == {"event": "provider_cache_usage", "cache_usage": []}


@pytest.mark.skipif(os.name == "nt", reason="Apptainer uses Linux paths")
@pytest.mark.parametrize("role", ["researcher", "reviewer"])
def test_launcher_isolates_new_image_control_and_work(launcher, case_file, tmp_path, monkeypatch, role):
    root = tmp_path / "sandbox"
    images = {"experiment-v4": root / "images/role-b-v4-r6-python311.sif",
              "reviewer-repair-v4": root / "images/role-b-v4-reviewer-r12-python311.sif",
              PROFILE: root / "images/role-b-research-recovery-v42-r1-python311.sif"}
    images[PROFILE].parent.mkdir(parents=True)
    for image in images.values():
        image.write_bytes(b"synthetic image")
    monkeypatch.setattr(launcher, "SANDBOX_ROOT", root)
    monkeypatch.setattr(launcher, "V4_IMAGE", images["experiment-v4"])
    monkeypatch.setattr(launcher, "V4_REVIEWER_REPAIR_IMAGE", images["reviewer-repair-v4"])
    monkeypatch.setattr(launcher, "RESEARCH_RECOVERY_V42_IMAGE", images[PROFILE])
    monkeypatch.setattr(launcher, "launcher_environment", lambda *a: {})
    seen = []
    monkeypatch.setattr(launcher, "capture_bounded", lambda command, environment, **kwargs:
                        seen.append(command) or {"ok": True, "stdout": "{}", "stderr": ""})
    data = json.loads(case_file.read_text())
    data["task"]["assigned_agent"] = role
    case_file.write_text(json.dumps(data))
    current = launcher.execute(case_file, real=True, agent_version="v4", budget_profile=PROFILE)
    assert str(images[PROFILE]) in seen[0]
    assert f"{root / 'role-b-research-recovery-v42-control'}:/control:rw" in seen[0]
    assert "/role-b-research-recovery-v42/" in current["work_directory"]
    assert current["cache_usage"] == [] and current["cache_layout"] is True
    snapshot = json.loads((Path(current["input_directory"]) / "case.json").read_text())
    assert "budget_profile" not in snapshot and "cache_layout" not in snapshot
    for previous in ("experiment-v4", "reviewer-repair-v4"):
        data["task"]["assigned_agent"] = "reviewer"
        case_file.write_text(json.dumps(data))
        launcher.execute(case_file, real=True, agent_version="v4", budget_profile=previous)
        assert str(images[previous]) in seen[-1]


def test_reflection_does_not_spend_application_allowance(launcher):
    with pytest.raises(ValueError, match="Reflection"):
        launcher.validate_startup("deepseek", "v4", PROFILE, reflection=True)
