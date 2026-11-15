"""V4's independent 150-attempt campaign and optional cache diagnostics."""

from concurrent.futures import ThreadPoolExecutor
import json

import httpx
import pytest

from evo_ma.contracts import Budget
from evo_ma.providers.budgeted import BudgetLedger, validated_cache_usage
from evo_ma.providers.profiles import build_client, select_profile


def make_client(tmp_path, transport, version="v4"):
    return build_client(select_profile("deepseek", version, "experiment-v4"),
                        {"EVO_LLM_API_KEY": "synthetic-secret", "EVO_LLM_CREDENTIAL_PROVIDER": "deepseek"},
                        tmp_path, transport=httpx.MockTransport(transport))


def invoke(client):
    return client.generate_json([{"role": "system", "content": "Stable role policy."},
                                 {"role": "user", "content": "Variable task."}], {"type": "object"}, Budget())


def response(usage=None):
    return {"model": "deepseek-v4-pro", "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            "usage": usage if usage is not None else {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}}


def test_shared_150_attempts_include_v3_controls_and_http_failures(tmp_path):
    seen = []
    def transport(request):
        seen.append(request)
        return httpx.Response(500)
    for index in range(150):
        client = make_client(tmp_path, transport, "v3" if index % 2 else "v4")
        assert invoke(client).error.code == "MODEL_ERROR"
    assert invoke(make_client(tmp_path, transport)).error.code == "BUDGET_EXCEEDED"
    assert invoke(make_client(tmp_path, transport, "v3")).error.code == "BUDGET_EXCEEDED"
    data = json.loads(client.ledger.path.read_text())
    assert len(seen) == len(data["calls"]) == data["max_calls"] == 150
    assert {call["cache_usage"]["status"] for call in data["calls"]} == {"unknown"}
    assert all(BudgetLedger._charged_tokens(call) == call["reserved_tokens"] for call in data["calls"])


def test_concurrent_last_reservation_cannot_exceed_150(tmp_path):
    profile = select_profile("deepseek", "v4", "experiment-v4")
    ledger = BudgetLedger(tmp_path / profile.ledger_filename, profile.limits, profile.binding())
    def reserve(index):
        metadata = {"agent_version": "v3" if index % 2 else "v4", "provider_route": "deepseek",
                    "generation_parameters": profile.binding()["routes"]["deepseek"]["generation_parameters"]}
        try:
            return ledger.reserve(100, "deepseek", "deepseek-v4-pro", metadata)
        except (OSError, ValueError):
            return None
    for index in range(149):
        assert reserve(index)
    with ThreadPoolExecutor(max_workers=8) as executor:
        ids = list(executor.map(reserve, range(16)))
    assert len([item for item in ids if item]) == 1
    assert len(json.loads(ledger.path.read_text())["calls"]) == 150


def test_old_campaigns_and_v4_ledgers_stay_distinct(tmp_path):
    old = [select_profile(), select_profile("deepseek", "v2", "repair-v2"),
           select_profile("deepseek", "v3", "experiment-v3")]
    snapshots = {}
    for profile in old:
        path = tmp_path / profile.ledger_filename
        path.write_text("unchanged old ledger sentinel")
        snapshots[path] = path.read_bytes()
    client = make_client(tmp_path, lambda _: httpx.Response(200, json=response()))
    assert invoke(client).ok
    assert client.ledger.path.name == "experiment-v4-pro-0813.json"
    assert all(path.read_bytes() == contents for path, contents in snapshots.items())
    assert select_profile("deepseek", "v3", "experiment-v3").limits.max_calls == 124
    assert select_profile("deepseek", "v3", "experiment-v4").binding() == client.ledger.binding


@pytest.mark.parametrize("provider,version,profile", [
    ("hkust-deepseek", "v4", "experiment-v4"), ("hkust-deepseek", "v3", "experiment-v4"),
    ("deepseek", "v2", "experiment-v4"), ("deepseek", "v4", "experiment-v3"),
    ("deepseek", "v4", "repair-v2"), ("deepseek", "v4", "legacy")])
def test_unapproved_v4_routes_rejected(provider, version, profile):
    with pytest.raises(ValueError):
        select_profile(provider, version, profile)


@pytest.mark.parametrize("cache,expected", [
    ({}, "unknown"),
    ({"prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 20}, "known"),
    ({"prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 100}, "known"),
    ({"prompt_cache_hit_tokens": 80}, "partial"),
    ({"prompt_tokens_details": {"cached_tokens": 80}}, "partial"),
    ({"prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 10}, "partial"),
    ({"prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 20,
      "prompt_tokens_details": {"cached_tokens": 80}}, "known"),
    ({"prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 21}, "invalid"),
    ({"prompt_cache_hit_tokens": True}, "invalid"),
    ({"prompt_cache_miss_tokens": -1}, "invalid"),
    ({"prompt_cache_hit_tokens": "80"}, "invalid"),
    ({"prompt_cache_hit_tokens": None}, "invalid"),
    ({"prompt_tokens_details": {"cached_tokens": 101}}, "invalid"),
    ({"prompt_cache_hit_tokens": 80, "prompt_tokens_details": {"cached_tokens": 79}}, "invalid"),
    ({"prompt_cache_miss_tokens": 30, "prompt_tokens_details": {"cached_tokens": 80}}, "invalid"),
])
def test_cache_validation_never_changes_normal_usage(tmp_path, cache, expected):
    usage = {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110, **cache}
    client = make_client(tmp_path, lambda _: httpx.Response(200, json=response(usage)))
    result = invoke(client)
    assert result.ok and result.usage.total_tokens == client.usage.total_tokens == 110
    call = json.loads(client.ledger.path.read_text())["calls"][0]
    assert call["cache_usage"]["status"] == expected
    assert call["usage"] == result.usage.model_dump()
    assert BudgetLedger._charged_tokens(call) == 110
    assert client.cache_usage[0]["cache_usage"] == call["cache_usage"]
    if expected in {"unknown", "invalid"}:
        assert call["cache_usage"]["hit_tokens"] is None and call["cache_usage"]["miss_tokens"] is None
    if cache.get("prompt_cache_hit_tokens") == 80:
        assert call["provider_usage"]["prompt_cache_hit_tokens"] == 80


def test_missing_usage_does_not_turn_into_zero_cache_counts(tmp_path):
    client = make_client(tmp_path, lambda _: httpx.Response(200, json=response({})))
    assert invoke(client).ok
    call = json.loads(client.ledger.path.read_text())["calls"][0]
    assert call["usage"] is None and call["cache_usage"]["status"] == "unknown"
    assert call["cache_usage"]["hit_tokens"] is None
    assert BudgetLedger._charged_tokens(call) == call["reserved_tokens"]


def test_valid_usage_with_malformed_content_still_retains_attempt_and_cache(tmp_path):
    data = response({"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110,
                     "prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 20})
    data["choices"][0]["message"]["content"] = "not json"
    client = make_client(tmp_path, lambda _: httpx.Response(200, json=data))
    assert invoke(client).error.code == "MODEL_ERROR"
    call = json.loads(client.ledger.path.read_text())["calls"][0]
    assert call["usage"]["total_tokens"] == 110 and call["cache_usage"]["status"] == "known"
    assert BudgetLedger._charged_tokens(call) == call["reserved_tokens"]
    assert len(client.cache_usage) == 1


def test_cache_diagnostics_exclude_provider_text_and_credentials():
    provider, cache = validated_cache_usage({"prompt_tokens": 100, "prompt_cache_hit_tokens": "synthetic-secret",
                                           "prompt_tokens_details": {"secret": "synthetic-secret"},
                                           "unexpected": "synthetic-secret"})
    assert "synthetic-secret" not in json.dumps([provider, cache])
    assert cache["status"] == "invalid"


def test_schema_and_system_policy_remain_stable_prefix(tmp_path):
    seen = []
    client = make_client(tmp_path, lambda request: seen.append(json.loads(request.content)) or httpx.Response(200, json=response()))
    assert invoke(client).ok
    assert seen[0]["messages"][0]["content"].startswith("Return exactly one JSON object")
    assert seen[0]["messages"][1]["content"] == "Stable role policy."
    assert seen[0]["messages"][2]["role"] == "user"
    assert seen[0]["temperature"] == 0 and seen[0]["thinking"] == {"type": "disabled"}
