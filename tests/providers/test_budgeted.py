"""No network or credentials: HTTP is replaced with deterministic transport."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json

import httpx
import pytest

from evo_ma.config import Settings
from evo_ma.contracts import Budget, ModelUsage
from evo_ma.providers.budgeted import BudgetedModelClient, BudgetLedger, CallLimits


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path, mode="real", provider="deepseek",
                    model="deepseek-v4-pro", base_url="https://api.deepseek.com",
                    api_key="synthetic-test-secret", max_output_tokens=1024)


def response(**changes):
    data = {"model": "deepseek-v4-pro", "choices": [{"finish_reason": "stop",
            "message": {"content": '{"answer":"ok"}'}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18}}
    data.update(changes)
    return data


def run(client):
    return client.generate_json([{"role": "user", "content": "Answer briefly."}],
                                {"type": "object"}, Budget())


def test_success_binds_endpoint_and_persists_usage(settings, tmp_path):
    requests = []

    def handle(request):
        requests.append(request)
        assert str(request.url) == "https://api.deepseek.com/chat/completions"
        assert request.headers["Authorization"] == "Bearer synthetic-test-secret"
        body = json.loads(request.content)
        assert body["model"] == "deepseek-v4-pro"
        assert body["max_tokens"] == 1024
        assert body["thinking"] == {"type": "disabled"}
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json=response())

    path = tmp_path / "budget.json"
    client = BudgetedModelClient(settings, path, transport=httpx.MockTransport(handle))
    result = run(client)
    assert result.ok and result.content == {"answer": "ok"}
    assert result.usage.total_tokens == client.usage.total_tokens == 18
    assert len(requests) == 1
    record = json.loads(path.read_text())["calls"][0]
    assert record["status"] == "ok" and record["reported_model"] == "deepseek-v4-pro"
    assert record["usage"]["calls"] == 1
    assert settings.api_key not in path.read_text()
    assert settings.api_key not in repr(settings)


def test_hkust_requires_its_own_header_and_model(settings, tmp_path):
    configured = replace(settings, model="deepseek/deepseek-v4-pro-0813",
                         base_url="https://hkust.azure-api.net/hkust-genai/v1")

    def handle(request):
        assert request.headers["api-key"] == settings.api_key
        assert "Authorization" not in request.headers
        assert "thinking" not in json.loads(request.content)
        return httpx.Response(200, json=response())

    assert run(BudgetedModelClient(configured, tmp_path / "ledger", transport=httpx.MockTransport(handle))).ok


@pytest.mark.parametrize("change", [
    {"base_url": "https://api.deepseek.com.attacker.invalid"},
    {"base_url": "http://api.deepseek.com"},
    {"base_url": "https://api.deepseek.com@attacker.invalid"},
    {"model": "gpt-4"}, {"model": "deepseek-chat"}, {"mode": "mock"},
    {"provider": "hkgai", "base_url": "https://studio-api.hkchat.app/models/v1", "model": "HKGAI"},
    {"api_key": ""}, {"max_output_tokens": 4097},
])
def test_unapproved_startup_is_closed(settings, tmp_path, change):
    with pytest.raises(ValueError):
        BudgetedModelClient(replace(settings, **change), tmp_path / "ledger")
    assert not (tmp_path / "ledger").exists()


def test_persistent_call_cap_survives_new_client(settings, tmp_path):
    seen = []
    transport = httpx.MockTransport(lambda request: seen.append(request) or httpx.Response(200, json=response()))
    limits = CallLimits(max_calls=1)
    path = tmp_path / "ledger"
    assert run(BudgetedModelClient(settings, path, limits=limits, transport=transport)).ok
    blocked = run(BudgetedModelClient(settings, path, limits=limits, transport=transport))
    assert not blocked.ok and blocked.error.code == "BUDGET_EXCEEDED"
    assert len(seen) == 1


@pytest.mark.parametrize("kind", ["timeout", "redirect", "status", "malformed", "oversize", "array", "truncated"])
def test_failed_attempt_retains_reservation_without_retry_or_secret(settings, tmp_path, kind):
    seen = []

    def handle(request):
        seen.append(request)
        if kind == "timeout":
            raise httpx.ReadTimeout(settings.api_key, request=request)
        if kind == "redirect":
            return httpx.Response(302, headers={"Location": "https://attacker.invalid"})
        if kind == "status":
            return httpx.Response(401, text=settings.api_key)
        if kind == "malformed":
            return httpx.Response(200, text=settings.api_key)
        if kind == "oversize":
            return httpx.Response(200, content=b"x" * (256 * 1024 + 1))
        if kind == "array":
            return httpx.Response(200, json=[])
        return httpx.Response(200, json=response(choices=[{"finish_reason": "length", "message": {"content": "{}"}}]))

    path = tmp_path / "ledger"
    client = BudgetedModelClient(settings, path, limits=CallLimits(max_calls=1), transport=httpx.MockTransport(handle))
    result = run(client)
    assert not result.ok and result.usage.calls == 1
    assert settings.api_key not in result.model_dump_json()
    assert run(client).error.code == "BUDGET_EXCEEDED"
    assert len(seen) == 1 and len(json.loads(path.read_text())["calls"]) == 1


@pytest.mark.parametrize("changes", [
    {"choices": []}, {"choices": ["not an object"]}, {"choices": None},
    {"choices": [{"finish_reason": "stop", "message": {"content": "[]"}}]},
    {"choices": [{"finish_reason": "stop", "message": {"content": '{"bad":NaN}'}}]},
])
def test_unusable_response_is_error(settings, tmp_path, changes):
    client = BudgetedModelClient(settings, tmp_path / "ledger", transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=response(**changes))))
    assert run(client).error.code == "MODEL_ERROR"


@pytest.mark.parametrize("usage", [[], None,
    {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 5},
    {"prompt_tokens": True, "completion_tokens": 6, "total_tokens": 7},
])
def test_bad_usage_metadata_does_not_crash_or_invent_tokens(settings, tmp_path, usage):
    client = BudgetedModelClient(settings, tmp_path / "ledger", transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=response(usage=usage))))
    result = run(client)
    assert result.ok and result.usage.calls == 1 and result.usage.total_tokens == 0


@pytest.mark.parametrize("ledger", ["[]", "garbage", '{"version":1,"calls":[{}]}'])
def test_corrupt_ledger_never_sends(settings, tmp_path, ledger):
    path = tmp_path / "ledger"
    path.write_text(ledger)
    transport = httpx.MockTransport(lambda request: pytest.fail("must not make HTTP request"))
    assert run(BudgetedModelClient(settings, path, transport=transport)).error.code == "BUDGET_EXCEEDED"


def test_input_and_token_caps_stop_before_http(settings, tmp_path):
    transport = httpx.MockTransport(lambda request: pytest.fail("must not make HTTP request"))
    for limits in (CallLimits(max_input_bytes=1), CallLimits(max_reserved_tokens=1)):
        result = run(BudgetedModelClient(settings, tmp_path / "ledger", limits=limits, transport=transport))
        assert result.error.code == "BUDGET_EXCEEDED"


def test_concurrent_reservation_cannot_overspend(tmp_path):
    ledger = BudgetLedger(tmp_path / "ledger", CallLimits(max_calls=1))

    def reserve(_):
        try:
            return ledger.reserve(100, "deepseek", "deepseek-v4-pro")
        except (OSError, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(reserve, range(4)))
    assert sum(result is not None for result in results) == 1
    assert len(json.loads(ledger.path.read_text())["calls"]) == 1


def test_success_reconciles_to_reported_actual_with_original_reservation_retained(settings, tmp_path):
    path = tmp_path / "ledger"
    limits = CallLimits(max_reserved_tokens=2000)
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=response()))
    for _ in range(3):
        assert run(BudgetedModelClient(settings, path, limits=limits, transport=transport)).ok
    calls = json.loads(path.read_text())["calls"]
    assert len(calls) == 3
    assert sum(call["reserved_tokens"] for call in calls) > limits.max_reserved_tokens
    assert sum(BudgetLedger._charged_tokens(call) for call in calls) == 54


@pytest.mark.parametrize("status,usage", [
    ("timeout_unknown_charge", None), ("invalid_or_failed_response", ModelUsage(calls=1, total_tokens=18)),
    ("ok", ModelUsage(calls=1, total_tokens=0)),
    ("ok", ModelUsage(calls=1, prompt_tokens=12, completion_tokens=6, total_tokens=5)),
])
def test_uncertain_or_failed_usage_never_refunds_reservation(tmp_path, status, usage):
    ledger = BudgetLedger(tmp_path / "ledger", CallLimits(max_reserved_tokens=1000))
    reservation = ledger.reserve(950, "deepseek", "deepseek-v4-pro")
    ledger.finish(reservation, status, usage)
    with pytest.raises(ValueError):
        ledger.reserve(100, "deepseek", "deepseek-v4-pro")


def test_reconciled_usage_and_concurrent_reservations_share_cap(tmp_path):
    ledger = BudgetLedger(tmp_path / "ledger", CallLimits(max_reserved_tokens=1000))
    reservation = ledger.reserve(900, "deepseek", "deepseek-v4-pro")
    ledger.finish(reservation, "ok", ModelUsage(calls=1, prompt_tokens=60, completion_tokens=40, total_tokens=100))

    def reserve(_):
        try:
            return ledger.reserve(800, "deepseek", "deepseek-v4-pro")
        except (OSError, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(reserve, range(4)))
    assert sum(result is not None for result in results) == 1
    assert sum(ledger._charged_tokens(call) for call in json.loads(ledger.path.read_text())["calls"]) == 900


def test_unknown_lock_and_changed_limits_fail_closed(settings, tmp_path):
    path = tmp_path / "ledger"
    path.with_suffix(".lock").write_text("unknown writer")
    assert run(BudgetedModelClient(settings, path)).error.code == "BUDGET_EXCEEDED"
    path.with_suffix(".lock").unlink()
    BudgetLedger(path, CallLimits(max_calls=1)).reserve(100, "deepseek", "deepseek-v4-pro")
    assert run(BudgetedModelClient(settings, path)).error.code == "BUDGET_EXCEEDED"
