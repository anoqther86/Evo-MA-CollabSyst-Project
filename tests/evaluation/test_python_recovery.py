"""Exact second-trial author replay must never spend a new author credit."""
import json
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import researcher_python_recovery as recovery


def client_for(tmp_path, *, preflight):
    path = tmp_path / "ledger.json"
    # The archived prefix is immutable; later live continuation calls, if present,
    # belong to their own run and must not be re-used in this offline mock.
    data = recovery.base.load_object(recovery.LEDGER)
    data["calls"] = data["calls"][:recovery.ORIGINAL_COUNT]
    recovery.base.save(path, data)
    ledger, records, _ = recovery.history(path)
    seen = []
    def respond(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices":[{"message":{"content":"{}"},"finish_reason":"stop"}],
                                         "usage":{"prompt_tokens":4,"completion_tokens":2,"total_tokens":6}})
    return recovery.ReplayClient("offline-test-key", ledger, records, preflight=preflight,
                                 mock_transport=httpx.MockTransport(respond)), records, seen


@pytest.mark.parametrize("changed_index", [0, 1])
def test_changed_archived_author_input_blocks_before_any_http(tmp_path, changed_index):
    client, records, seen = client_for(tmp_path, preflight=False)
    for index, (request, saved) in enumerate(records):
        messages, schema, budget = recovery.transport.validate_request(request)
        if index == changed_index:
            with pytest.raises(ValueError, match="author messages"):
                client.generate_json([*messages, {"role":"user","content":"changed"}], schema, budget)
            break
        assert client.generate_json(messages, schema, budget).model_dump(mode="json") == saved["result"]
    assert not seen and len(client.ledger._read()["calls"]) == 7


def test_two_exact_replays_then_at_most_two_new_critic_calls(tmp_path):
    client, records, seen = client_for(tmp_path, preflight=False)
    for request, saved in records:
        messages, schema, budget = recovery.transport.validate_request(request)
        assert client.generate_json(messages, schema, budget).model_dump(mode="json") == saved["result"]
    assert not seen and client.ledger.last_request_id is None
    assert not client.generate_json(messages, schema, budget).ok
    for _ in range(2):
        assert client.generate_json([], {"title":recovery.CRITIC}, budget).ok
    assert not client.generate_json([], {"title":recovery.CRITIC}, budget).ok
    assert len(seen) == 2 and len(client.ledger._read()["calls"]) == 9
    assert all(row["metadata"]["continuation"] == recovery.TAG for row in client.ledger._read()["calls"][-2:])


def test_preflight_exits_before_sending_first_critic(tmp_path):
    client, records, seen = client_for(tmp_path, preflight=True)
    for request, _ in records:
        messages, schema, budget = recovery.transport.validate_request(request)
        client.generate_json(messages, schema, budget)
    with pytest.raises(recovery.ReadyForCritic):
        client.generate_json([], {"title":recovery.CRITIC}, budget)
    assert not seen and len(client.ledger._read()["calls"]) == 7
