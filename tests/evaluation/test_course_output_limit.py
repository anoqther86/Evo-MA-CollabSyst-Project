import json

import httpx
import pytest

from evo_ma.contracts import Budget, ModelResult
from evo_ma.providers.course import Client, MAX_OUTPUT_TOKENS


@pytest.mark.parametrize("text", ['{"verdict":"pass"}', '{"verdict":', None])
def test_length_is_charged_and_never_returns_a_partial_or_parseable_judgment(tmp_path, text):
    def truncated(request):
        assert json.loads(request.content)["max_tokens"] == MAX_OUTPUT_TOKENS
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "length", "message": {"content": text}}],
            "usage": {"prompt_tokens": 24, "completion_tokens": MAX_OUTPUT_TOKENS,
                      "total_tokens": MAX_OUTPUT_TOKENS + 24, "prompt_tokens_details": {"cached_tokens": 12}},
        })

    model = Client(tmp_path, 1, "mock-credential", httpx.MockTransport(truncated))
    result = model.generate_json([], {"title": "Audit"}, Budget())
    assert not result.ok and result.content is None
    assert ModelResult.model_validate_json(result.model_dump_json()).output_truncated
    assert model.calls == result.usage.calls == 1 and not model.fatal
    receipt = json.loads(next(model.receipts.glob("*.json")).read_bytes())
    assert receipt["status"] == "output_limit" and receipt["finish_reason"] == "length"
    assert receipt["max_output_tokens"] == receipt["usage"]["completion_tokens"] == MAX_OUTPUT_TOKENS
    assert receipt["cache"]["cached_tokens"] == 12
    denied = model.generate_json([], {}, Budget())
    assert not denied.ok and not denied.output_truncated and model.calls == 1


@pytest.mark.parametrize("reason", ["content_filter", "tool_calls", None])
def test_other_finish_reasons_do_not_trigger_an_output_limit_retry(tmp_path, reason):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={
        "choices": [{"finish_reason":reason, "message":{"content":"{}"}}]}))
    result = Client(tmp_path, 1, "mock-credential", transport).generate_json([], {}, Budget())
    assert not result.ok and not result.output_truncated and not result.error.recoverable


def test_timeout_counts_as_one_attempt_and_can_be_distinguished_from_truncation(tmp_path):
    def timeout(request):
        raise httpx.ReadTimeout("read timed out", request=request)

    model = Client(tmp_path, 2, "mock-credential", httpx.MockTransport(timeout))
    result = model.generate_json([], {}, Budget())
    assert not result.ok and result.error.code == "TIMEOUT" and result.error.recoverable
    assert not result.output_truncated and model.calls == result.usage.calls == 1
    receipt = json.loads(next(model.receipts.glob("*.json")).read_bytes())
    assert receipt["status"] == "timeout_unknown_charge"


@pytest.mark.parametrize("value", [True, False, 0, -1, 8193, 96.5, "96", None])
def test_invalid_trusted_output_override_never_reserves_an_attempt(tmp_path, value):
    model = Client(tmp_path, 1, "mock-credential")
    with pytest.raises(ValueError, match="integer output cap"):
        model.generate_json([], {}, Budget(), max_output_tokens=value)
    assert model.calls == 0 and list(model.receipts.iterdir()) == []


def test_probe_caps_one_call_and_only_accepts_the_complete_followup(tmp_path):
    caps = []
    def respond(request):
        cap = json.loads(request.content)["max_tokens"]
        caps.append(cap)
        choice = {"message":{"content":'{"verdict":"pass"}'}, "finish_reason":"length"}
        if len(caps) == 2:
            choice = {"message":{"content":'{"verdict":"revise"}'}, "finish_reason":"stop"}
        return httpx.Response(200, json={"choices":[choice]})

    model = Client(tmp_path, 2, "mock-credential", httpx.MockTransport(respond))
    first = model.generate_json([], {}, Budget(), max_output_tokens=96)
    assert first.output_truncated and first.content is None and caps == [96]
    second = model.generate_json([], {}, Budget())
    assert second.ok and second.content == {"verdict":"revise"} and caps == [96, MAX_OUTPUT_TOKENS]
    assert not model.generate_json([], {}, Budget()).ok and model.calls == 2
    receipts = [json.loads(p.read_bytes()) for p in sorted(model.receipts.glob("attempt-*.json"))]
    assert [row["max_output_tokens"] for row in receipts] == caps
    assert [row["finish_reason"] for row in receipts] == ["length","stop"]
