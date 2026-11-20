import json

import httpx

from evo_ma.contracts import Budget
from evo_ma.providers import HKGAIModelClient


def test_hkgai_json_and_actual_model_usage_are_recorded():
    def handler(request):
        assert request.headers["Authorization"] == "Bearer secret"
        payload = json.loads(request.content)
        assert payload["response_format"] == {"type": "json_object"}
        return httpx.Response(200, json={"model": "actual-model", "choices": [{"message": {"content": '{"kind":"ok"}'}}],
                                         "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}})
    client = httpx.Client(transport=httpx.MockTransport(handler), headers={"Authorization": "Bearer secret"})
    model = HKGAIModelClient(base_url="https://example.test", api_key="secret", model="requested-model", client=client)
    result = model.generate_json([{"role": "user", "content": {"goal": "test"}}], {"type": "object"}, Budget())
    assert result.ok and result.content == {"kind": "ok"}
    assert result.model == "actual-model" and result.usage.total_tokens == 12
    assert model.usage.calls == 1


def test_hkgai_invalid_json_and_budget_fail_closed():
    client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(
        200, json={"model": "m", "choices": [{"message": {"content": "not-json"}}]}
    )))
    model = HKGAIModelClient(base_url="https://example.test", api_key="secret", model="m", client=client)
    result = model.generate_json([{"role": "user", "content": "json"}], {}, Budget())
    assert not result.ok and result.error.code == "MODEL_ERROR"
    exhausted = model.generate_json([{"role": "user", "content": "json"}], {}, Budget(steps_remaining=0))
    assert not exhausted.ok and exhausted.error.code == "BUDGET_EXCEEDED"
