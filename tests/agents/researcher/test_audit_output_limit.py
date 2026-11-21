"""A clipped judgment cannot authorize a write, even when its text parses."""
import time

import pytest

from evo_ma.agents.researcher.proposal_audit import ProposalAuditUnavailable, audit_proposal
from evo_ma.contracts import AgentContext, ErrorInfo, ModelResult
from test_proposal_audit import audits, judgment, run
from test_researcher_v2 import fetched, task, write
from test_researcher_v4 import CapturingModel


def clipped():
    return ModelResult(ok=False, error=ErrorInfo(code="BUDGET_EXCEEDED", recoverable=True,
                                                message=ModelResult.OUTPUT_LIMIT_MESSAGE))


def test_clipped_audit_retries_once_on_same_report_and_requires_complete_judgment():
    result, model, logs = run([write(), clipped(), judgment()])
    assert result.kind == "tool"
    assert result.resume_state["proposal_audit"]["verdict"] == "pass"
    assert model.prompts[2][:-1] == model.prompts[1]
    assert "fresh complete JSON judgment" in model.prompts[2][-1]["content"]
    first, second = audits(logs)
    assert first["error"] == "OUTPUT_LIMIT" and "judgment" not in first
    assert second["critic_attempt"] == 2 and second["report_sha256"] == first["report_sha256"]


@pytest.mark.parametrize("mode,attempts,reason,can_resume", [
    ("clipped", 1, "OUTPUT_LIMIT", True),
    ("clipped", 2, "OUTPUT_LIMIT", True),
    ("prior_judgment", 2, "OUTPUT_LIMIT", False),
    ("timeout", 1, "TIMEOUT", True),
    ("prior_timeout", 2, "TIMEOUT", False),
    ("spent", 2, "BUDGET_EXCEEDED", False),
])
def test_fresh_step_only_for_interruption_before_any_completed_judgment(mode, attempts, reason, can_resume):
    reply, _, _ = run([write()], enabled=False)
    interrupted = clipped()
    if mode.endswith("timeout"):
        interrupted = ModelResult(ok=False, error=ErrorInfo(code="TIMEOUT", message="Read timeout.", recoverable=True))
    if mode == "spent":
        interrupted = ModelResult(ok=False, error=ErrorInfo(code="BUDGET_EXCEEDED", message="Ledger exhausted."))
    responses = [interrupted] * attempts
    if mode.startswith("prior"):
        invalid = judgment(verdict="revise")
        invalid["criterion_checks"] = []
        responses[0] = invalid
    model = CapturingModel(responses)
    with pytest.raises(ProposalAuditUnavailable) as caught:
        audit_proposal(reply, task(), AgentContext(observations=[fetched()]), model=model, log=lambda *_: None,
                       started=time.monotonic(), rejected_cache={}, max_attempts=attempts)
    assert caught.value.reason == reason
    assert caught.value.can_retry_draft == can_resume
    assert model.calls == (1 if mode == "spent" else attempts)
