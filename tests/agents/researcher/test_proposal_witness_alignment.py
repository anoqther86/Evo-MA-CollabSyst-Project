"""Reject observed selection hazards without pretending to prove entailment."""
from copy import deepcopy
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.proposal_audit import (
    ProposalAuditRejected, ProposalAuditUnavailable, _judgment_diagnostic,
    audit_proposal, validate_judgment,
)
from evo_ma.contracts import AgentContext, TaskInput
from test_proposal_audit import audits, judgment, run
from test_researcher_v2 import URL, fetched, task, write
from test_researcher_v4 import CapturingModel


def proposed(statement, quote):
    return SimpleNamespace(payload=SimpleNamespace(arguments={
        'content': statement, 'path': 'research.md', 'mode': 'create'}), resume_state={'claims': [{
            'claim_id': 'C1', 'statement': statement, 'quote': quote, 'source_url': URL,
            'evidence_event_id': 'event-1', 'limitations': 'Only this attached source passage was checked.'}]})


@pytest.mark.parametrize('phase', ['generate', 'revise'])
def test_exact_archived_python_critic_cannot_approve_ignored_option_as_lifecycle_guarantee(phase):
    root = Path(__file__).resolve().parents[3] / 'docs/reports/role_b_closed_loop_20261119c/results/python_named_temporary_file' / phase
    final = json.loads((root / 'final.json').read_text(encoding='utf-8'))
    audit = next(row['data'] for row in final['events'] if row['event'] == 'researcher_proposal_audit')
    proposal = audit['audit_input']['proposed_report']
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={'content': proposal['content']}),
                            resume_state={'claims': proposal['claims'], 'handoff': proposal['handoff']})
    raw = json.loads((root / 'call-02-result.json').read_text(encoding='utf-8'))['result']['content']
    with pytest.raises(ValueError) as caught:
        validate_judgment(raw, reply, TaskInput.model_validate(audit['audit_input']['task']))
    diagnostic = _judgment_diagnostic(caught.value)
    assert diagnostic['reason'] == 'ASSERTION_WITNESS_ALIGNMENT'
    assert diagnostic['errors'][0]['path'] == ['claim_checks', 2, 'assertion_checks', 2, 'quote_excerpt']
    assert diagnostic['errors'][0]['risk_codes'] == ['IGNORED_OPTION_TO_OUTCOME']


def test_adequate_narrow_ignored_option_claim_with_same_archived_quote_remains_accepted():
    quote = 'If delete is false, the value of delete_on_close is ignored.'
    statement = '当 delete=False 时，delete_on_close 的值被忽略。'
    assert validate_judgment(judgment(quote=quote, statement=statement), proposed(statement, quote), task())['verdict'] == 'pass'


@pytest.mark.parametrize('quote,statement', [
    ('If refresh is disabled, the delay option is unused.',
     'If refresh is disabled, the delay option is unused and receipts are never regenerated.'),
    ('When manual mode is selected, the boost parameter is disregarded.',
     '当选择手动模式时，boost 参数被忽略，设备始终停止运行。'),
    ('Unless delivery is requested, the priority field is ignored.',
     'The priority field is ignored and no observer can receive an event.'),
])
def test_configuration_metadata_cannot_supply_an_additional_runtime_outcome(quote, statement):
    with pytest.raises(ValueError) as caught:
        validate_judgment(judgment(quote=quote, statement=statement), proposed(statement, quote), task())
    diagnostic = _judgment_diagnostic(caught.value)
    assert diagnostic['reason'] == 'ASSERTION_WITNESS_ALIGNMENT'
    assert 'IGNORED_OPTION_TO_OUTCOME' in diagnostic['errors'][0]['risk_codes']


def test_complete_runtime_passage_can_support_effect_without_inferring_from_ignored_option():
    statement = 'In manual mode, the boost parameter is ignored and the device remains stopped until reset.'
    quote = 'In manual mode, the boost parameter is ignored. The device remains stopped until reset.'
    assert validate_judgment(judgment(quote=quote, statement=statement), proposed(statement, quote), task())['verdict'] == 'pass'


def test_close_only_retention_statement_is_not_rejected_as_a_broader_lifecycle_claim():
    quote = 'With explicit ownership, closing the view leaves the resource available. Shutdown removes it.'
    statement = 'With explicit ownership, closing the view retains access to the resource.'
    assert validate_judgment(judgment(quote=quote, statement=statement), proposed(statement, quote), task())['verdict'] == 'pass'


def test_misaligned_witness_can_be_repaired_from_same_complete_quote_without_extra_evidence():
    statement = 'If the channel is ready, records are flushed.'
    quote = 'If the channel is ready, records are flushed.'
    reply = proposed(statement, quote)
    good = judgment(quote=quote, statement=statement)
    wrong = deepcopy(good)
    wrong['claim_checks'][0]['assertion_checks'][1]['quote_excerpt'] = 'If the channel is ready'
    model = CapturingModel([wrong, good])
    logs = []
    stamp = audit_proposal(reply, task(), AgentContext(observations=[fetched(text=quote)]),
        model=model, log=lambda event, data: logs.append(data), started=time.monotonic(), rejected_cache={})
    assert stamp['verdict'] == 'pass' and model.calls == 2
    assert logs[0]['validation_diagnostic']['reason'] == 'ASSERTION_WITNESS_ALIGNMENT'
    assert logs[0]['validation_diagnostic']['errors'][0]['risk_codes'] == ['CONDITION_WITHOUT_CONSEQUENT']
    assert logs[-1]['audit_input']['citation_pairs'][0]['attached_quote'] == quote


def test_unsupported_effect_becomes_anchored_rework_after_existing_judgment_repair():
    quote = 'If refresh is disabled, the delay option is unused.'
    statement = 'If refresh is disabled, the delay option is unused and receipts are never regenerated.'
    reply = proposed(statement, quote)
    wrong = judgment(quote=quote, statement=statement)
    adverse = judgment(verdict='revise', quote=quote, statement=statement, excerpt=statement)
    last = adverse['claim_checks'][0]['assertion_checks'][-1]
    last.update(assessment='insufficient', quote_excerpt=None,
                rationale='An ignored option does not establish whether regeneration occurs.')
    adverse['claim_checks'][0].update(assessment='insufficient', quote_coverage='partial',
        uncovered_excerpt=last['statement_part'],
        quote_compatible_counterexample='Another trigger may regenerate a receipt while the delay option remains unused.')
    adverse['issues'][0].update(problem='The selected quote does not establish the regeneration outcome.',
        correction='Retrieve a contiguous passage that establishes this outcome or remove that unsupported clause.',
        counterexample_or_check='Check other regeneration triggers before asserting a universal absence.')
    model = CapturingModel([wrong, adverse])
    logs = []
    with pytest.raises(ProposalAuditRejected) as caught:
        audit_proposal(reply, task(), AgentContext(observations=[fetched(text=quote)]), model=model,
            log=lambda event, data: logs.append(data), started=time.monotonic(), rejected_cache={})
    assert model.calls == 2
    assert caught.value.judgment['issues'][0]['correction'] == adverse['issues'][0]['correction']
    assert logs[0]['validation_diagnostic']['reason'] == 'ASSERTION_WITNESS_ALIGNMENT'
    assert logs[-1]['verdict'] == 'revise'


def test_repeating_the_same_bad_positive_witness_does_not_approve_or_retry_forever():
    quote = 'If refresh is disabled, the delay option is unused.'
    statement = 'Receipts are never regenerated.'
    wrong = judgment(quote=quote, statement=statement)
    model = CapturingModel([wrong, deepcopy(wrong), wrong])
    with pytest.raises(ProposalAuditUnavailable):
        audit_proposal(proposed(statement, quote), task(), AgentContext(observations=[fetched(text=quote)]),
            model=model, log=lambda *_: None, started=time.monotonic(), rejected_cache={})
    assert model.calls == 2


def test_actual_researcher_guard_requires_author_revision_after_corrected_negative_audit():
    quote = 'If refresh is disabled, the delay option is unused.'
    bad_statement = 'If refresh is disabled, the delay option is unused and receipts are never regenerated.'
    good_statement = 'If refresh is disabled, the delay option is unused.'
    bad_claim = proposed(bad_statement, quote).resume_state['claims'][0]
    good_claim = proposed(good_statement, quote).resume_state['claims'][0]
    bad_write = write(content=bad_statement + '\nSource: ' + URL, claims=[bad_claim])
    good_write = write(content=good_statement + '\nSource: ' + URL, claims=[good_claim])
    wrong = judgment(quote=quote, statement=bad_statement)
    adverse = judgment(verdict='revise', quote=quote, statement=bad_statement, excerpt=bad_statement)
    last = adverse['claim_checks'][0]['assertion_checks'][-1]
    last.update(assessment='insufficient', quote_excerpt=None, rationale='No evidence establishes regeneration behavior.')
    adverse['claim_checks'][0].update(assessment='insufficient', quote_coverage='partial',
        uncovered_excerpt=last['statement_part'],
        quote_compatible_counterexample='An independent trigger can regenerate receipts while the delay remains unused.')
    adverse['issues'][0].update(problem='Unused configuration does not establish the added runtime outcome.',
        correction='Remove the unsupported regeneration guarantee or retrieve explicit supporting evidence.',
        counterexample_or_check='Check for independent regeneration triggers.')
    result, model, logs = run([bad_write, wrong, adverse, good_write,
        judgment(quote=quote, statement=good_statement)], context=AgentContext(observations=[fetched(text=quote)]))
    assert result.kind == 'tool' and model.calls == 5
    assert good_statement in result.payload.arguments['content']
    assert 'never regenerated' not in result.payload.arguments['content']
    rows = audits(logs)
    assert rows[0]['validation_diagnostic']['reason'] == 'ASSERTION_WITNESS_ALIGNMENT'
    assert [row['verdict'] for row in rows[1:]] == ['revise', 'pass']
    assert result.resume_state['proposal_audit']['verdict'] == 'pass'
    # Scripted labels verify guard/repair flow, not independent model accuracy.


def test_witness_repair_diagnostic_exposes_indices_and_fixed_risks_not_report_text():
    quote = 'When SOURCE_SECRET is enabled, the token field is ignored.'
    statement = 'The REPORT_SECRET record is never emitted.'
    with pytest.raises(ValueError) as caught:
        validate_judgment(judgment(quote=quote, statement=statement), proposed(statement, quote), task())
    diagnostic = json.dumps(_judgment_diagnostic(caught.value))
    assert 'SOURCE_SECRET' not in diagnostic and 'REPORT_SECRET' not in diagnostic
    assert 'IGNORED_OPTION_TO_OUTCOME' in diagnostic
