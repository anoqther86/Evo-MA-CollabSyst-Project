import json
from pathlib import Path
import sys

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import researcher_scope_addendum as ext
from evo_ma.contracts import Budget


def test_addendum_spends_only_one_author_and_one_critic_plus_its_formatting_repair(tmp_path):
    action, packet, proof = ext.authenticate()
    historical = ext.study.ROOT / "topic-ledger.json"
    assert ext.base.sha_file(historical) == proof["ten_call_ledger_sha256"] and len(proof["ten_original_ids"]) == 10
    assert packet["task"]["run_id"] != ext.old.public_packet(2)["task"]["run_id"]
    assert not packet["context"]["messages"] and not packet["context"]["resume_state"]
    path = tmp_path / "separate.json"
    ledger = ext.AddendumLedger(path, {"original_sha256":proof["ten_call_ledger_sha256"]})
    posts = []
    def respond(request):
        posts.append(json.loads(request.content))
        return httpx.Response(200, json={"choices":[{"message":{"content":"{}"},"finish_reason":"stop"}],
                                         "usage":{"prompt_tokens":3,"completion_tokens":2,"total_tokens":5}})
    client = ext.AddendumClient("offline-key-placeholder", ledger, action, mock_transport=httpx.MockTransport(respond))
    author, critic = {"title":"AgentReply"}, {"title":"ResearchProposalAuditFactPacketV1"}
    budget = Budget(remaining_seconds=240)
    messages = [{"role":"user","content":"Actual test report"}]
    assert client.generate_json(messages, author, budget).content == action
    assert not posts
    assert client.generate_json(messages, author, budget).ok
    assert not client.generate_json(messages, author, budget).ok
    assert client.generate_json(messages, critic, budget).ok
    assert not client.generate_json(messages, critic, budget).ok
    repair = messages + [{"role":"user","content":"Return one complete corrected fact audit."}]
    assert client.generate_json(repair, critic, budget).ok
    assert not client.generate_json(repair, critic, budget).ok
    assert len(posts) == 3 and len(ledger._read()["calls"]) == 3 and ledger._read()["max_calls"] == 3
    assert ext.base.sha_file(historical) == proof["ten_call_ledger_sha256"]
