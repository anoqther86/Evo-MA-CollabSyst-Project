"""An identical rejected candidate retains its decision across real agent steps."""
from copy import deepcopy

from evo_ma.contracts import AgentContext
from test_proposal_audit import audits, judgment, run, with_design
from test_researcher_v2 import fetched
from test_structural_recovery_v42 import exhausted_semantic_failure


def test_next_step_reuses_rejection_then_audits_the_authors_actual_edit():
    initial, critique = exhausted_semantic_failure()
    context = AgentContext(observations=[fetched()], resume_state=initial.resume_state)
    same = with_design("Application design: export 64 records for every caller mode.")
    reply, model, logs = run([same, with_design(), judgment(steps=1)], context=context)
    assert reply.kind == "tool" and model.calls == 3
    previous, fresh = audits(logs)
    assert previous["verdict"] == "cached_rejection" and not previous["model_called"]
    assert previous["judgment"]["issues"] == critique["issues"]
    assert fresh["verdict"] == "pass" and fresh["report_sha256"] != previous["report_sha256"]


def test_legacy_advice_remains_advisory_and_new_evidence_allows_a_fresh_decision():
    initial, _ = exhausted_semantic_failure()
    same = with_design("Application design: export 64 records for every caller mode.")
    legacy = deepcopy(initial.resume_state)
    del legacy["pending_research_revision"]["candidate_key"]
    contexts = [AgentContext(observations=[fetched()], resume_state=legacy),
                AgentContext(observations=[fetched(), fetched(number=2, text="New evidence.")],
                             resume_state=initial.resume_state)]
    for context in contexts:
        reply, model, logs = run([deepcopy(same), judgment(steps=1)], context=context)
        assert reply.kind == "tool" and model.calls == 2
        assert audits(logs)[0]["model_called"]
