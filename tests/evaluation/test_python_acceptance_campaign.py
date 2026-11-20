"""Same-question replication and authenticated delivery, with zero network calls."""
import json
from pathlib import Path
import sys

import httpx
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/local"))
import researcher_python_acceptance as run
from evo_ma.contracts import Budget
from test_v44_js_loop import accepted


def test_fresh_trials_share_the_question_source_and_preference_criterion():
    one, two = run.public_packet(1), run.public_packet(2)
    original = run.base.load_object(run.ORIGINAL)
    assert one["context"] == two["context"]
    assert one["task"]["run_id"] != two["task"]["run_id"]
    two["task"]["run_id"] = one["task"]["run_id"]
    assert two == one
    assert one["task"]["goal"] == original["task"]["goal"]
    assert one["task"]["acceptance"] == original["task"]["acceptance"] + [run.ADDENDUM]
    assert one["context"]["observations"] == original["context"]["observations"]
    assert not one["task"]["inputs"] and not one["context"]["resume_state"]


def test_provider_reservations_and_output_ceiling_include_failed_attempts(tmp_path):
    path = tmp_path / "ledger.json"
    requests = []
    def answer(request):
        body = json.loads(request.content)
        requests.append(body["max_tokens"])
        assert request.extensions["timeout"]["read"] == 300
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 6, "total_tokens": 17}})
    limits = [16384, 32768] * 2 + [16384]
    for trial in (1, 2):
        ledger = run.Ledger(path, {"profile": "offline-local"}, trial)
        client = run.Client("offline-local-only", ledger, transport=httpx.MockTransport(answer))
        for cap in limits:
            schema = {"type": "object", "title": "ResearchProposalAuditFactPacketV1" if cap == 32768 else "AgentReply"}
            assert not client.generate_json([], schema, Budget(remaining_seconds=400)).ok
        assert not client.generate_json([], schema, Budget(remaining_seconds=400)).ok
        assert len(requests) == 5 * trial
    assert requests == limits * 2
    calls = run.base.load_object(path)["calls"]
    assert len(calls) == 10 and all(row["status"] != "ok" for row in calls)
    assert [row["metadata"]["trial"] for row in calls] == [1] * 5 + [2] * 5


def test_actual_written_report_is_read_again_before_grading(tmp_path):
    packet = run.public_packet(1)
    text = (run.previous.INPUTS / "sample-b.md").read_text(encoding="utf-8")
    fake = accepted(packet, text)
    artifact = run.delivery.deliver(tmp_path, fake, packet)
    result = run.read_delivery(tmp_path, artifact, packet)
    assert result["registry_status"] == "ready" and len(result["pairs"]) == 4
    assert result["artifact_ref"] == artifact["artifact_ref"]
    (tmp_path / "workspace/research.md").write_bytes(b"different")
    with pytest.raises(ValueError, match="must match"):
        run.read_delivery(tmp_path, artifact, packet)
