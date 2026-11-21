"""The follow-up pays only for a fresh second reading in the original ledger."""
import json
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import v44_python_reinspection as run
from evo_ma.contracts import Budget


def test_recorded_first_reading_binds_pairs_and_leaves_only_one_new_attempt(tmp_path):
    budget = Budget(remaining_seconds=60)
    path = tmp_path / "topic.json"
    ledger = run.FollowupLedger(path, {"profile": "offline-proof"}, "sample-b", "a" * 64)
    for _ in range(9):
        run.base.BudgetLedger.reserve(ledger, 100, "deepseek", run.base.MODEL, {"phase": "earlier"})
    initial = run.base.load_object(path)
    payload = [{"role": "user", "content": json.dumps({"pairs": [{"id": "C1"}]})}]
    schema = {"type": "object"}
    old = {"ok": True, "content": {"old": True}, "usage": {"calls": 1, "total_tokens": 10}}
    client = run.ReinspectClient("offline-test-only", ledger, {"messages": payload, "schema": schema}, old)
    def respond(request):
        return httpx.Response(200, json={"model": run.base.MODEL,
            "choices": [{"message": {"content": "{\"ok\":true}"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13}})
    client._transport_factory = httpx.MockTransport(respond)
    result = client.generate_json(payload, schema, budget)
    assert result.content == {"old": True} and result.usage.calls == 0
    assert run.base.load_object(path) == initial
    assert client.generate_json([{"role": "user", "content": "Local mock"}], schema, budget).ok
    after = run.base.load_object(path)
    assert len(after["calls"]) == 10 and after["calls"][:9] == initial["calls"]
    with pytest.raises(ValueError):
        client.generate_json(payload, schema, budget)
    with pytest.raises(ValueError):
        ledger.reserve(10, "deepseek", run.base.MODEL, {})
    mismatched = run.ReinspectClient("offline-test-only", ledger, {"messages": payload, "schema": schema}, old)
    with pytest.raises(ValueError, match="exact fragment"):
        mismatched.generate_json([{"role": "user", "content": "{}"}], schema, budget)
    assert run.base.load_object(path) == after
