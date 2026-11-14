"""V3 learning, repairs and evaluation share one bounded campaign allocation."""

from concurrent.futures import ThreadPoolExecutor
import json

import httpx
import pytest

from evo_ma.contracts import Budget
from evo_ma.providers.budgeted import BudgetLedger
from evo_ma.providers.profiles import CredentialBindingError, build_client, select_profile


def client(path, version="v3", route="deepseek", transport=None):
    return build_client(select_profile(route, version, "experiment-v3"),
                        {"EVO_LLM_API_KEY": "synthetic-test-secret", "EVO_LLM_CREDENTIAL_PROVIDER": route},
                        path, transport=transport)


def reserve(model, tokens=135680):
    return model.ledger.reserve(tokens, model.settings.provider, model.settings.model,
        {"agent_version": model.agent_version, "provider_route": model.provider_route,
         "generation_parameters": model.generation_parameters()})


def test_versions_and_routes_share_new_binding_without_changing_old_profiles(tmp_path):
    models = [client(tmp_path, version, route) for version in ("v2", "v3")
              for route in ("deepseek", "hkust-deepseek")]
    assert len({model.ledger.path for model in models}) == 1
    assert models[0].ledger.path.name == "experiment-v3-pro-0813.json"
    assert all(model.ledger.binding == models[0].ledger.binding for model in models)
    binding = models[0].ledger.binding
    assert binding["max_calls_by_agent"] == {"v2": 24, "v3": 100}
    assert binding["max_calls_by_route"] == {"deepseek": 124, "hkust-deepseek": 10}
    assert binding["v2_budget_origin"]["prior_http_calls"] + binding["max_calls_by_agent"]["v2"] == 100
    assert len(binding["v2_budget_origin"]["prior_ledger_sha256"]) == 64
    assert all(model.settings.max_output_tokens == 4096 and model.settings.timeout_s == 60 for model in models)
    assert models[0].limits.max_reserved_tokens == 16824320
    assert select_profile().limits.max_calls == 6
    assert select_profile("deepseek", "v2", "paired-v2").limits.max_calls == 2
    assert select_profile("deepseek", "v2", "repair-v2").binding()["max_calls_by_agent"] == {"v1": 100, "v2": 100}


def test_124_maximum_unknown_reservations_fit_but_versions_cannot_borrow(tmp_path):
    models = {version: client(tmp_path, version) for version in ("v2", "v3")}
    for _ in range(24):
        reserve(models["v2"])
    with pytest.raises(ValueError):
        reserve(models["v2"])
    for _ in range(100):
        reserve(models["v3"])
    with pytest.raises(ValueError):
        reserve(models["v3"])
    calls = json.loads(models["v3"].ledger.path.read_text())["calls"]
    assert len(calls) == 124
    assert sum(BudgetLedger._charged_tokens(call) for call in calls) == 16824320
    assert all(call["status"] == "reserved" for call in calls)


def test_optional_hkust_requests_count_against_same_versions_and_platform_cap(tmp_path):
    for index in range(10):
        reserve(client(tmp_path, "v2" if index % 2 else "v3", "hkust-deepseek"))
    for version in ("v2", "v3"):
        with pytest.raises(ValueError):
            reserve(client(tmp_path, version, "hkust-deepseek"))
    reserve(client(tmp_path, "v2", "deepseek"))
    assert len(json.loads(client(tmp_path).ledger.path.read_text())["calls"]) == 11


def test_last_v2_slot_is_atomic_across_routes(tmp_path):
    direct, school = client(tmp_path, "v2"), client(tmp_path, "v2", "hkust-deepseek")
    for _ in range(23):
        reserve(direct)

    def attempt(index):
        try:
            return reserve(direct if index % 2 else school)
        except (OSError, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(attempt, range(4)))
    assert sum(item is not None for item in outcomes) == 1
    assert len(json.loads(direct.ledger.path.read_text())["calls"]) == 24


def test_failed_http_does_not_retry_or_refund_and_payload_is_bound(tmp_path):
    seen = []
    transport = httpx.MockTransport(lambda request: seen.append(request) or httpx.Response(500, text="synthetic-test-secret"))
    model = client(tmp_path, transport=transport)
    result = model.generate_json([{"role": "user", "content": "Public task."}], {"type": "object"}, Budget())
    assert not result.ok and len(seen) == 1 and result.usage.calls == 1
    payload = json.loads(seen[0].content)
    assert payload["thinking"] == {"type": "disabled"}
    assert payload["max_tokens"] == 4096 and payload["temperature"] == 0
    call = json.loads(model.ledger.path.read_text())["calls"][0]
    assert call["metadata"]["agent_version"] == "v3" and call["status"] == "http_error"
    assert BudgetLedger._charged_tokens(call) == call["reserved_tokens"]
    assert "synthetic-test-secret" not in model.ledger.path.read_text()


@pytest.mark.parametrize("version,profile", [("v1", "experiment-v3"), ("v3", "legacy"),
    ("v3", "paired-v2"), ("v3", "repair-v2")])
def test_version_cannot_select_another_campaign(version, profile):
    with pytest.raises(ValueError):
        select_profile("deepseek", version, profile)


def test_new_campaign_rejects_ledger_override_and_credential_mismatch(tmp_path):
    profile = select_profile("deepseek", "v3", "experiment-v3")
    environment = {"EVO_LLM_API_KEY": "synthetic-test-secret", "EVO_LLM_CREDENTIAL_PROVIDER": "hkust-deepseek"}
    with pytest.raises(CredentialBindingError):
        build_client(profile, environment, tmp_path)
    environment["EVO_LLM_CREDENTIAL_PROVIDER"] = "deepseek"
    with pytest.raises(ValueError):
        build_client(profile, environment, tmp_path, legacy_ledger_path=tmp_path / "reset.json")
    assert not list(tmp_path.iterdir())
