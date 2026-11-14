"""Repair campaign quotas are shared atomically across both routes and versions."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json

import httpx
import pytest

from evo_ma.contracts import Budget
from evo_ma.providers.budgeted import BudgetedModelClient, BudgetLedger
from evo_ma.providers.profiles import (CredentialBindingError, REPAIR_MAX_RESERVED_TOKENS,
                                       build_client, select_profile)


def environment(provider):
    return {"EVO_LLM_CREDENTIAL_PROVIDER": provider, "EVO_LLM_API_KEY": "synthetic-test-secret"}


def client(tmp_path, provider="hkust-deepseek", version="v1", transport=None):
    return build_client(select_profile(provider, version, "repair-v2"), environment(provider), tmp_path,
                        transport=transport)


def reserve(model, tokens=100):
    return model.ledger.reserve(tokens, model.settings.provider, model.settings.model,
        {"agent_version": model.agent_version, "provider_route": model.provider_route,
         "generation_parameters": model.generation_parameters()})


def request(model):
    return model.generate_json([{"role": "user", "content": "Public diagnostic task."}], {"type": "object"}, Budget())


def test_four_conditions_share_one_fixed_campaign(tmp_path):
    models = [client(tmp_path, route, version) for route in ("deepseek", "hkust-deepseek") for version in ("v1", "v2")]
    assert len({model.ledger.path for model in models}) == 1
    assert all(model.ledger.binding == models[0].ledger.binding for model in models)
    for model in models:
        assert model.settings.max_output_tokens == 4096 and model.settings.timeout_s == 60
        assert model.limits.max_calls == 200 and model.limits.max_input_bytes == 128 * 1024
        assert model.limits.max_reserved_tokens == 27136000
    assert select_profile().max_output_tokens == 1024 and select_profile().timeout_s == 30
    paired = select_profile("hkust-deepseek", "v2", "paired-v2")
    assert paired.max_output_tokens == 2048 and paired.limits.max_calls == 24 and paired.timeout_s == 30


def test_each_version_gets_100_shared_across_routes_even_with_unknown_charges(tmp_path):
    models = {(route, version): client(tmp_path, route, version)
              for route in ("deepseek", "hkust-deepseek") for version in ("v1", "v2")}
    maximum_reservation = 128 * 1024 + 4096 + 512
    for index in range(100):
        reserve(models["deepseek" if index < 20 else "hkust-deepseek", "v1"], maximum_reservation)
    with pytest.raises(ValueError):
        reserve(models["hkust-deepseek", "v1"], maximum_reservation)
    for _ in range(100):
        reserve(models["hkust-deepseek", "v2"], maximum_reservation)
    with pytest.raises(ValueError):
        reserve(models["hkust-deepseek", "v2"], maximum_reservation)
    calls = json.loads(models["deepseek", "v1"].ledger.path.read_text())["calls"]
    assert len(calls) == 200
    assert sum(call["reserved_tokens"] for call in calls) == REPAIR_MAX_RESERVED_TOKENS
    assert all(call["status"] == "reserved" for call in calls)


def test_official_quota_is_global_across_versions_and_failed_requests(tmp_path):
    seen = []
    transport = httpx.MockTransport(lambda req: seen.append(req) or httpx.Response(500, text="synthetic-test-secret"))
    for index in range(20):
        result = request(client(tmp_path, "deepseek", "v1" if index % 2 else "v2", transport))
        assert result.error.code == "MODEL_ERROR" and result.usage.calls == 1
        assert "synthetic-test-secret" not in result.model_dump_json()
    for version in ("v1", "v2"):
        assert request(client(tmp_path, "deepseek", version, transport)).error.code == "BUDGET_EXCEEDED"
    assert len(seen) == 20
    school = client(tmp_path, "hkust-deepseek", "v1")
    reserve(school)
    calls = json.loads(school.ledger.path.read_text())["calls"]
    assert len(calls) == 21
    assert all(BudgetLedger._charged_tokens(call) == call["reserved_tokens"] for call in calls)


def test_concurrent_routes_cannot_cross_version_quota(tmp_path):
    school = client(tmp_path)
    official = client(tmp_path, "deepseek")
    for _ in range(99):
        reserve(school)

    def attempt(index):
        try:
            return reserve(school if index % 2 else official)
        except (OSError, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))
    assert sum(result is not None for result in results) == 1
    assert len(json.loads(school.ledger.path.read_text())["calls"]) == 100


def test_concurrent_versions_cannot_cross_official_quota(tmp_path):
    first, second = client(tmp_path, "deepseek", "v1"), client(tmp_path, "deepseek", "v2")
    for _ in range(19):
        reserve(first)

    def attempt(index):
        try:
            return reserve(first if index % 2 else second)
        except (OSError, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))
    assert sum(result is not None for result in results) == 1
    assert len(json.loads(first.ledger.path.read_text())["calls"]) == 20


@pytest.mark.parametrize("mutation", ["version", "route", "model", "parameters", "missing"])
def test_unbound_counter_identity_is_rejected_without_reserving(tmp_path, mutation):
    model = client(tmp_path)
    metadata = {"agent_version": "v1", "provider_route": "hkust-deepseek",
                "generation_parameters": model.generation_parameters()}
    requested_model = model.settings.model
    if mutation == "version":
        metadata["agent_version"] = "v3"
    elif mutation == "route":
        metadata["provider_route"] = "untrusted"
    elif mutation == "model":
        requested_model = "deepseek-flash"
    elif mutation == "parameters":
        metadata["generation_parameters"]["max_tokens"] = 1
    else:
        metadata = None
    with pytest.raises(ValueError):
        model.ledger.reserve(100, "deepseek", requested_model, metadata)
    assert not model.ledger.path.exists()


def test_malformed_historical_identity_blocks_further_requests(tmp_path):
    model = client(tmp_path)
    reserve(model)
    data = json.loads(model.ledger.path.read_text())
    del data["calls"][0]["metadata"]["agent_version"]
    model.ledger.path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        reserve(model)
    assert len(json.loads(model.ledger.path.read_text())["calls"]) == 1


def test_binding_or_configuration_changes_cannot_reopen_campaign(tmp_path):
    model = client(tmp_path)
    reserve(model)
    changed_binding = {**model.ledger.binding, "profile_revision": 2}
    changed = BudgetLedger(model.ledger.path, model.limits, changed_binding)
    with pytest.raises(ValueError):
        changed.reserve(100, "deepseek", model.settings.model)
    with pytest.raises(ValueError):
        build_client(select_profile("deepseek", "v1", "repair-v2"), environment("deepseek"), tmp_path,
                     legacy_ledger_path=tmp_path / "new-budget.json")
    with pytest.raises(ValueError):
        BudgetedModelClient(replace(model.settings, timeout_s=30), model.ledger.path,
                            limits=model.limits, credential_provider="hkust-deepseek", generation_profile="repair-v2",
                            agent_version="v1", ledger_binding=model.ledger.binding)


def test_source_binding_still_prevents_wrong_provider_key(tmp_path):
    with pytest.raises(CredentialBindingError):
        build_client(select_profile("hkust-deepseek", "v2", "repair-v2"), environment("deepseek"), tmp_path)
    assert not any(tmp_path.iterdir())


def test_repair_accepts_larger_valid_input_without_relaxing_older_profiles(tmp_path):
    seen = []
    transport = httpx.MockTransport(lambda req: seen.append(req) or httpx.Response(200, json={
        "model": "deepseek/deepseek-v4-pro-0813", "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
        "usage": {"prompt_tokens": 8000, "completion_tokens": 1, "total_tokens": 8001}}))
    messages = [{"role": "user", "content": "x" * 30000}]
    repaired = client(tmp_path, transport=transport)
    assert repaired.generate_json(messages, {"type": "object"}, Budget()).ok
    old = build_client(select_profile("hkust-deepseek", "v1", "paired-v2"), environment("hkust-deepseek"),
                       tmp_path, transport=transport)
    assert old.generate_json(messages, {"type": "object"}, Budget()).error.code == "BUDGET_EXCEEDED"
    assert len(seen) == 1
