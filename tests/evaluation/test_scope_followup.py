from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import researcher_scope_followup as followup


def test_resubmission_carries_only_original_public_sources_and_unexpired_budget():
    old = followup.old.public_packet(2)
    packet = followup.resubmission_packet(old, 1000, 1123.2)
    assert not packet["context"]["resume_state"]
    assert packet["context"]["observations"] == old["context"]["observations"]
    assert packet["context"]["remaining_budget"] == {"steps_remaining":19,"remaining_seconds":1576}
    assert packet["task"] == old["task"]
    assert not old["context"]["resume_state"]
    with pytest.raises(ValueError, match="elapsed"):
        followup.resubmission_packet(old, 1000, 3000)


def test_resubmitted_author_is_exact_and_repair_cannot_change_before_spending(tmp_path):
    from evo_ma.contracts import Budget
    ledger, _, _ = followup.original_history()
    action, ident = followup.authenticated_proposal(followup.study.ROOT / "fresh", ledger)
    local = followup.old.Ledger(tmp_path / "ledger.json", {"offline":True}, "test")
    client = followup.ResubmitClient("local-fake-key", local, action, expected_feedback="actual repair", offline=True)
    auth = {"title":"AgentReply"}
    budget = Budget(remaining_seconds=200)
    emitted = client.generate_json([], auth, budget)
    assert emitted.content == action and followup.study.digest(emitted.content) == ident["archived_proposal_sha256"]
    with pytest.raises(ValueError, match="Frozen production repair request"):
        client.generate_json([{"role":"user","content":"other"}], auth, budget)
    assert not client.generate_json([{"role":"user","content":"actual repair"}], auth, budget).ok
    assert client.author_feedback == ["actual repair"] and not local._read()["calls"]
