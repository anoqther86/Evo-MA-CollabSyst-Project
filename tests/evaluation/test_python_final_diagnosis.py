"""The final diagnostic may consume at most the tenth credit and cannot release a draft."""
import json
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import researcher_python_final_diagnosis as diagnosis


@pytest.mark.parametrize("proposed", ["pass", "supported", "revise"])
def test_final_credit_strips_pass_and_preserves_raw_result(tmp_path, proposed):
    original, authors, evidence = diagnosis.bind_history()
    data = original._read()
    data["calls"] = data["calls"][:9]
    path = tmp_path / "mock-ledger.json"
    diagnosis.base.save(path, data)
    local = diagnosis.DiagnosticLedger(path, original.binding, 2)
    posts = []
    def respond(request):
        posts.append(request)
        return httpx.Response(200, json={"choices":[{"message":{"content":json.dumps({"verdict":proposed})},
                                          "finish_reason":"stop"}],"usage":{"prompt_tokens":3,"completion_tokens":2,"total_tokens":5}})
    client = diagnosis.DiagnosticClient("offline-final-key", local, authors, preflight=False,
                output=tmp_path, expected_draft=evidence["unchanged_report_and_evidence_sha256"],
                mock_transport=httpx.MockTransport(respond))
    for request, _ in authors:
        messages, schema, budget = diagnosis.replay.transport.validate_request(request)
        assert client.generate_json(messages, schema, budget).ok
    assert not client.generate_json(messages, schema, budget).ok
    prior = diagnosis.base.load_object(diagnosis.PRIOR / "call-03-request.json")
    args = diagnosis.replay.transport.validate_request(prior)
    result = client.generate_json(*args)
    assert result.ok == (proposed == "revise")
    assert client.denied_pass == (proposed != "revise")
    assert not client.generate_json(*args).ok
    assert len(posts) == 1 and len(local._read()["calls"]) == 10
    assert local._read()["calls"][-1]["metadata"]["diagnosis"] == diagnosis.TAG
    assert diagnosis.base.load_object(tmp_path / "one-provider-result.json")["result"]["content"]["verdict"] == proposed
    assert not (tmp_path / "workspace").exists()


def test_changed_draft_and_ungrounded_prior_finding_cannot_match():
    _, _, evidence = diagnosis.bind_history()
    prior = diagnosis.base.load_object(diagnosis.PRIOR / "call-03-request.json")
    view = json.loads(prior["messages"][1]["content"])
    view["proposed_report"]["claims"][0]["statement"] = "different"
    assert diagnosis.replay.digest(diagnosis.stable_view(view)) != evidence["unchanged_report_and_evidence_sha256"]
    with pytest.raises(ValueError, match="adverse claim excerpt"):
        diagnosis.adverse_excerpts({"claim_checks":[{"claim_id":"outside","assessment":"revise","uncovered_excerpt":"missing"}]}, {})
