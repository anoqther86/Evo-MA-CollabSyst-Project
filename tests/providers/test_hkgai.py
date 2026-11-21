import json

import httpx

from evo_ma.contracts import Budget
from evo_ma.providers import HKGAIModelClient


def test_hkgai_json_and_actual_model_usage_are_recorded():
    def handler(request):
        assert request.headers["Authorization"] == "Bearer secret"
        payload = json.loads(request.content)
        assert payload["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json={"model": "actual-model", "choices": [{"finish_reason": "stop", "message": {"content": '{"kind":"ok"}'}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}})
    client = httpx.Client(transport=httpx.MockTransport(handler), headers={"Authorization": "Bearer secret"})
    model = HKGAIModelClient(base_url="https://example.test", api_key="secret", model="requested-model", client=client)
    result = model.generate_json([{"role": "user", "content": {"goal": "test"}}], {"type": "object"}, Budget())
    assert result.ok and result.content == {"kind": "ok"}
    assert result.model == "actual-model" and result.usage.total_tokens == 12
    assert model.usage.calls == 1


def test_hkgai_invalid_json_and_budget_fail_closed():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(
        200, json={"model": "m", "choices": [{"finish_reason": "stop", "message": {"content": "not-json"}}]}
    )))
    model = HKGAIModelClient(base_url="https://example.test", api_key="secret", model="m", client=client)
    result = model.generate_json([{"role": "user", "content": "json"}], {}, Budget())
    assert not result.ok and result.error.code == "MODEL_ERROR"
    exhausted = model.generate_json([{"role": "user", "content": "json"}], {}, Budget(steps_remaining=0))
    assert not exhausted.ok and exhausted.error.code == "BUDGET_EXCEEDED"


def test_hkgai_retains_reported_tokens_when_completion_is_unusable():
    private_content = "raw-response-must-not-appear"
    cases = [
        ([{"finish_reason": "stop", "message": {"content": private_content}}], "invalid_json"),
        ([{"finish_reason": "length", "message": {"content": private_content}}], "output_truncated"),
        ([{"finish_reason": "length", "message": {"content": "{}"}}], "output_truncated"),
        ([{"finish_reason": "content_filter", "message": {"content": "{}"}}], "unfinished"),
        ([{"message": {"content": "{}"}}], "unfinished"),
        ([], "protocol_error"),
    ]
    envelopes = iter(choices for choices, _ in cases)

    def reply(request):
        return httpx.Response(200, json={"model": "reported-model", "choices": next(envelopes),
                              "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}})

    with httpx.Client(transport=httpx.MockTransport(reply)) as http:
        model = HKGAIModelClient(base_url="https://example.test", api_key="fixture", model="selected", client=http)
        for number, (_, expected) in enumerate(cases, 1):
            result = model.generate_json([], {}, Budget())
            assert not result.ok and result.content is None and model.last_content is None
            assert model.last_error == expected
            if expected == "output_truncated":
                assert result.output_truncated
            else:
                assert result.error.code == "MODEL_ERROR" and not result.output_truncated
            assert result.model == "reported-model" and private_content not in result.error.message
            assert result.usage.model_dump() == {"calls": 1, "prompt_tokens": 10,
                                                 "completion_tokens": 2, "total_tokens": 12}
            assert model.usage.calls == number and model.usage.total_tokens == 12 * number
