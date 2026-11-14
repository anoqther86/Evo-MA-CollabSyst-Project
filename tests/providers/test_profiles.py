"""Trusted provider/version/profile routing and immutable batch budgets."""

from dataclasses import replace
import json

import httpx
import pytest

from evo_ma.contracts import Budget
from evo_ma.providers.budgeted import BudgetLedger, BudgetedModelClient, CallLimits
from evo_ma.providers.profiles import CredentialBindingError, bound_key, build_client, select_profile


def request(client):
    return client.generate_json([{"role": "user", "content": "Small public task."}], {"type": "object"}, Budget())


def response():
    return {"model": "deepseek/deepseek-v4-pro-0813", "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18,
                      "completion_tokens_details": {"reasoning_tokens": 0}}}


def environment(provider):
    return {"EVO_LLM_CREDENTIAL_PROVIDER": provider, "EVO_LLM_API_KEY": "synthetic-test-secret"}


def test_legacy_defaults_and_ledger_remain_usable(tmp_path):
    profile = select_profile()
    assert profile.limits == CallLimits() and profile.max_output_tokens == 1024
    assert profile.ledger_filename == "deepseek-budget.json" and profile.binding() is None
    ledger = BudgetLedger(tmp_path / profile.ledger_filename, CallLimits())
    ledger.reserve(100, "deepseek", "deepseek-v4-pro")
    client = build_client(profile, environment("deepseek"), tmp_path,
                          transport=httpx.MockTransport(lambda req: httpx.Response(200, json=response())))
    assert request(client).ok
    assert len(json.loads(ledger.path.read_text())["calls"]) == 2


@pytest.mark.parametrize("provider,model,base,calls,tokens", [
    ("deepseek", "deepseek-v4-pro", "https://api.deepseek.com", 2, 40000),
    ("hkust-deepseek", "deepseek/deepseek-v4-pro-0813", "https://hkust.azure-api.net/hkust-genai/v1", 24, 160000),
])
def test_profiles_pin_route_caps_and_shared_version_budget(provider, model, base, calls, tokens):
    first = select_profile(provider, "v1", "paired-v2")
    second = select_profile(provider, "v2", "paired-v2")
    assert first.base_url == base and first.model == model
    assert first.limits.max_calls == calls and first.limits.max_reserved_tokens == tokens
    assert first.max_output_tokens == second.max_output_tokens == 2048
    assert first.ledger_filename == second.ledger_filename and first.binding() == second.binding()
    assert first.ledger_filename != select_profile().ledger_filename


@pytest.mark.parametrize("provider,source", [("deepseek", "hkust-deepseek"), ("hkust-deepseek", "deepseek"), ("deepseek", "")])
def test_misbound_credential_cannot_construct_client(tmp_path, provider, source):
    with pytest.raises(CredentialBindingError):
        build_client(select_profile(provider, "v2", "paired-v2"), environment(source), tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("provider", ["deepseek", "hkust-deepseek"])
def test_parameters_recorded_without_auth_or_prompts(tmp_path, provider):
    seen = []

    def handle(req):
        seen.append(req)
        return httpx.Response(200, json=response())

    profile = select_profile(provider, "v2", "paired-v2")
    client = build_client(profile, environment(provider), tmp_path, transport=httpx.MockTransport(handle))
    assert request(client).ok
    payload = json.loads(seen[0].content)
    assert payload["max_tokens"] == 2048 and payload["temperature"] == 0
    if provider == "hkust-deepseek":
        assert str(seen[0].url) == "https://hkust.azure-api.net/hkust-genai/v1/chat/completions"
        assert seen[0].headers["api-key"] == "synthetic-test-secret" and "Authorization" not in seen[0].headers
        assert payload["reasoning"] == {"enabled": False} and "thinking" not in payload
    else:
        assert seen[0].headers["Authorization"] == "Bearer synthetic-test-secret" and "api-key" not in seen[0].headers
        assert payload["thinking"] == {"type": "disabled"} and "reasoning" not in payload
    ledger_text = (tmp_path / profile.ledger_filename).read_text()
    call = json.loads(ledger_text)["calls"][0]
    assert call["metadata"]["agent_version"] == "v2"
    assert call["metadata"]["generation_parameters"] == {k: v for k, v in payload.items() if k != "messages"}
    assert call["reasoning_tokens"] == 0
    assert "synthetic-test-secret" not in ledger_text and "Small public task" not in ledger_text


@pytest.mark.parametrize("provider,allowed", [("deepseek", 2), ("hkust-deepseek", 24)])
def test_paired_versions_cannot_double_shared_call_cap(tmp_path, provider, allowed):
    seen = []
    transport = httpx.MockTransport(lambda req: seen.append(req) or httpx.Response(200, json=response()))
    for index in range(allowed):
        profile = select_profile(provider, "v1" if index % 2 else "v2", "paired-v2")
        assert request(build_client(profile, environment(provider), tmp_path, transport=transport)).ok
    assert request(build_client(profile, environment(provider), tmp_path, transport=transport)).error.code == "BUDGET_EXCEEDED"
    assert len(seen) == allowed


def test_new_profile_cannot_reuse_unbound_or_wrong_bound_ledger(tmp_path):
    profile = select_profile("deepseek", "v2", "paired-v2")
    path = tmp_path / profile.ledger_filename
    ledger = BudgetLedger(path, profile.limits)
    ledger.reserve(100, "deepseek", "deepseek-v4-pro")
    transport = httpx.MockTransport(lambda req: pytest.fail("must not send HTTP"))
    client = build_client(profile, environment("deepseek"), tmp_path, transport=transport)
    assert request(client).error.code == "BUDGET_EXCEEDED"
    data = json.loads(path.read_text())
    data["binding"] = {**profile.binding(), "provider": "hkust-deepseek"}
    path.write_text(json.dumps(data))
    assert request(client).error.code == "BUDGET_EXCEEDED"
    assert len(json.loads(path.read_text())["calls"]) == 1


def test_failed_paired_requests_retain_reservation_and_do_not_retry(tmp_path):
    profile = select_profile("deepseek", "v2", "paired-v2")
    seen = []
    transport = httpx.MockTransport(lambda req: seen.append(req) or httpx.Response(429, text="synthetic-test-secret"))
    for _ in range(2):
        assert not request(build_client(profile, environment("deepseek"), tmp_path, transport=transport)).ok
    result = request(build_client(profile, environment("deepseek"), tmp_path, transport=transport))
    assert result.error.code == "BUDGET_EXCEEDED" and len(seen) == 2
    for call in json.loads((tmp_path / profile.ledger_filename).read_text())["calls"]:
        assert BudgetLedger._charged_tokens(call) == call["reserved_tokens"]


def test_adapter_rejects_explicit_credential_route_mismatch(tmp_path):
    profile = select_profile("deepseek", "v2", "paired-v2")
    client = build_client(profile, environment("deepseek"), tmp_path)
    with pytest.raises(ValueError):
        BudgetedModelClient(client.settings, tmp_path / "bad", credential_provider="hkust-deepseek")


@pytest.mark.parametrize("provider,version,profile", [("hkust-deepseek", "v1", "legacy"),
    ("deepseek", "v2", "legacy"), ("untrusted", "v1", "paired-v2"), ("deepseek", "v3", "paired-v2")])
def test_unsupported_profile_combinations_fail_closed(provider, version, profile):
    with pytest.raises(ValueError):
        select_profile(provider, version, profile)


def test_paired_ledger_path_cannot_be_overridden(tmp_path):
    with pytest.raises(ValueError):
        build_client(select_profile("deepseek", "v2", "paired-v2"), environment("deepseek"), tmp_path,
                     legacy_ledger_path=tmp_path / "fresh-budget.json")
