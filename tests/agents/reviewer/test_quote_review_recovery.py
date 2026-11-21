"""Post-hoc recorded-response regressions plus unrelated offline control cases.

These tests validate recovery mechanics, not fresh model accuracy or successful
paid correction loops. Original campaign artifacts remain immutable.
"""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.agents.reviewer.quote_review import UNSUPPLIED_COUNTEREVIDENCE
from evo_ma.contracts import AgentContext, TaskInput, Message, canonical_json
from test_quote_review import audit, main, invoke, fixture, issue, update_report


ROOT = Path(__file__).resolve().parents[3] / 'docs/reports/role_b_closed_loop_20261119c/results'


def recorded(case, phase):
    path = ROOT / case / phase
    packet = json.loads((path / 'public/input.json').read_text(encoding='utf-8'))
    actions = [json.loads(file.read_text(encoding='utf-8'))['result']['content']
               for file in sorted(path.glob('call-*-result.json'))]
    return TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context']), actions


def test_posthoc_python_actual_negative_and_empty_positive_explanation_retain_actionable_review():
    bound, ctx, responses = recorded('python_named_temporary_file', 'review-initial')
    result, model, _ = invoke(bound, ctx, responses)
    assert model.calls == 2 and result.payload.verdict == 'changes_requested'
    assert any('C4' in row.location for row in result.payload.issues)
    assert any(row['counterevidence'] == UNSUPPLIED_COUNTEREVIDENCE for row in result.resume_state['review_checks'])
    # v4.4 also preserves uncertainty about the archived ignored-option ->
    # broad-runtime inference; replaying an old main judgment cannot resolve it.
    assert result.resume_state['quote_audit']['status'] == 'alignment_pending'
    assert 'C3' in result.resume_state['quote_audit']['unverified_claim_ids']


def test_posthoc_js_actual_feedback_preserves_quote_gaps_and_safe_applied_amendment():
    bound, ctx, responses = recorded('javascript_allsettled', 'review-initial')
    result, model, _ = invoke(bound, ctx, responses)
    assert model.calls == 2 and result.payload.verdict == 'changes_requested'
    assert len(result.payload.issues) == 2
    assert all(any(claim in row.location for claim in ('C1', 'C5')) for row in result.payload.issues)
    decision = result.resume_state['human_decisions'][0]
    assert decision['message_id'] == 'simulated-change-settlement-timing' and decision['disposition'] == 'applied'
    assert 'remains unverified' in decision['effect']
    timing = result.resume_state['review_checks'][-1]
    assert timing['assessment'] == 'insufficient'
    assert '非空' in timing['counterevidence'] and 'already fulfilled' in timing['counterevidence']
    evidence = result.resume_state['review_checks'][3]
    assert evidence['assessment'] == 'contradicted' and 'C1 和 C5' in evidence['counterevidence']


def test_posthoc_js_final_borrowed_witnesses_remain_unknown_while_valid_negative_survives():
    bound, ctx, responses = recorded('javascript_allsettled', 'review-final')
    assert len(responses) == 1  # No second real call existed in r1.
    # Synthetic failing main response exercises fallback only; no fresh semantic
    # accuracy/performance claim is made from this post-hoc transport replay.
    result, model, _ = invoke(bound, ctx, [responses[0], {'synthetic_main_unavailable': True}])
    assert model.calls == 2 and result.payload.verdict == 'changes_requested', result.model_dump_json()
    assert result.resume_state['quote_audit']['status'] == 'partial'
    assert result.resume_state['quote_audit']['unsupported_claim_ids'] == ['C1']
    assert len(result.payload.issues) == 1 and 'C1' in result.payload.issues[0].location
    for index in (4, 5):
        row = result.resume_state['citation_checks'][index]
        assert row['assessment'] == 'insufficient' and 'unverified' in row['reason']
    assert result.resume_state['human_decisions'][0]['disposition'] == 'applied'
    assert len(canonical_json(result.resume_state).encode()) <= 8192


def test_posthoc_old_java_scope_opinion_is_not_retroactively_promoted_to_pass():
    bound, ctx, responses = recorded('java_synchronized_iteration', 'review-regression')
    result, model, _ = invoke(bound, ctx, responses)
    assert model.calls == 2 and result.payload.verdict == 'blocked'
    assert 'conflicts with its public criterion' in result.payload.summary


@pytest.mark.parametrize('counterevidence', ['', '   '])
def test_empty_supported_counterevidence_is_honest_absence_not_fabricated_check(counterevidence):
    bound, ctx, _ = fixture()
    judgment = main(bound)
    for row in judgment['criteria']:
        row['counterevidence'] = counterevidence
    result, model, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert model.calls == 2 and result.payload.verdict == 'pass'
    assert all(row['counterevidence'] == UNSUPPLIED_COUNTEREVIDENCE for row in result.resume_state['review_checks'])


@pytest.mark.parametrize('assessment', ['insufficient', 'contradicted'])
def test_empty_adverse_reason_is_still_invalid_and_never_converted_to_supported(assessment):
    bound, ctx, _ = fixture()
    judgment = main(bound)
    judgment['criteria'][0].update(assessment=assessment, counterevidence='')
    result, _, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert result.payload.verdict == 'blocked'


def test_empty_positive_rationale_does_not_gain_an_exception():
    bound, ctx, _ = fixture()
    judgment = main(bound)
    judgment['criteria'][0].update(rationale=' ', counterevidence='')
    result, _, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert result.payload.verdict == 'blocked'


def test_valid_quote_gap_retargets_real_evidence_criterion_without_relabeling_factual_uncertainty():
    bound, ctx, _ = fixture()
    judgment = main(bound)
    judgment['criteria'][0].update(assessment='insufficient', rationale='The runtime fact is not established by the attached excerpt.',
        counterevidence='The full page may contain relevant additional context.')
    judgment['criteria'][1].update(assessment='insufficient', rationale='Original quotation lacks an asserted condition.',
        counterevidence='The condition is absent from this original quotation.')
    defect = issue(kind='quote_support', claim_id='C1', report_excerpt=None)
    judgment['issues'] = [defect]  # Main points to factual criterion 0, not citation criterion 1.
    result, _, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=['C1']), judgment])
    assert result.payload.verdict == 'changes_requested'
    assert result.payload.issues[0].criterion == bound.acceptance[1]
    assert result.resume_state['review_checks'][0]['assessment'] == 'insufficient'
    checked = result.resume_state['review_checks'][1]
    assert checked['assessment'] == 'contradicted'
    assert 'condition is absent' in checked['counterevidence']


def test_unknown_source_fact_is_not_promoted_by_the_quote_gap_reconciliation():
    bound, ctx, _ = fixture()
    judgment = main(bound)
    judgment['criteria'][0].update(assessment='insufficient', counterevidence='The source interpretation remains uncertain.')
    defect = issue(kind='source_fact', claim_id='C1', report_excerpt=None)
    defect['evidence_quote'] = ctx.observations[1].payload['data']['text']
    judgment['issues'] = [defect]
    result, _, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert result.payload.verdict == 'blocked'


@pytest.mark.parametrize('malformed_index', [[], {}, True, '0'])
def test_malformed_main_criterion_identity_does_not_crash_or_forge_recovered_check(malformed_index):
    bound, ctx, _ = fixture()
    invalid = {'criteria': [{'criterion_index': malformed_index}], 'issues': None}
    result, _, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=['C1']), invalid])
    assert result.payload.verdict == 'changes_requested'
    assert result.resume_state['review_checks'][0]['assessment'] == 'insufficient'


def test_partial_audit_retains_only_validated_negative_not_malformed_positive_or_duplicate():
    bound, ctx, _ = fixture(two=True)
    partial = audit(bound, ctx, insufficient=['C1'])
    partial['checks'][1]['quote_excerpt'] = 'A witness from a different pair.'
    judgment = main(bound)
    result, model, _ = invoke(bound, ctx, [partial, judgment])
    assert model.calls == 2 and result.payload.verdict == 'changes_requested'
    assert result.resume_state['quote_audit']['status'] == 'partial'
    assert len(result.payload.issues) == 1 and 'C1' in result.payload.issues[0].location
    assert result.resume_state['citation_checks'][1]['assessment'] == 'insufficient'
    assert result.resume_state['review_checks'][0]['assessment'] == 'insufficient'
    guessed = deepcopy(judgment)
    guessed['criteria'][1]['assessment'] = 'contradicted'
    guessed['issues'] = [issue(kind='quote_support', claim_id='C2', report_excerpt=None)]
    result, _, _ = invoke(bound, ctx, [partial, guessed])
    assert len(result.payload.issues) == 1 and 'C1' in result.payload.issues[0].location
    duplicate = deepcopy(partial); duplicate['checks'].append(deepcopy(duplicate['checks'][0]))
    result, model, _ = invoke(bound, ctx, [duplicate])
    assert model.calls == 1 and result.payload.verdict == 'blocked'


def test_safe_human_application_can_survive_main_format_failure_without_claiming_fulfillment():
    bound, ctx, _ = fixture()
    bound, ctx = apply_human_update(bound, ctx, message_id='new-retention-condition',
        content='Also distinguish the retention period.', expected_fingerprint=requirement_fingerprint(bound, ctx),
        acceptance=[*bound.acceptance, 'Also distinguish the retention period.'])
    result, _, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=['C1']), {'issues': None}])
    assert result.payload.verdict == 'changes_requested'
    decision = result.resume_state['human_decisions'][0]
    assert decision['disposition'] == 'applied' and 'unverified' in decision['effect']
    assert result.resume_state['review_checks'][-1]['assessment'] == 'insufficient'


@pytest.mark.parametrize('conflict', ['unapplied', 'explicit_clarification', 'previous_pending'])
def test_unresolved_human_requests_cannot_be_automatically_acknowledged_by_fallback(conflict):
    bound, ctx, _ = fixture()
    invalid = {'issues': None}
    if conflict == 'unapplied':
        ctx.messages.append(Message(message_id='which-retention', sender='human', scope_id=bound.scope_id,
            content='Use the other retention setting.'))
    else:
        bound, ctx = apply_human_update(bound, ctx, message_id='new-retention-condition',
            content='Also distinguish the retention period.', expected_fingerprint=requirement_fingerprint(bound, ctx),
            acceptance=[*bound.acceptance, 'Also distinguish the retention period.'])
        if conflict == 'explicit_clarification':
            invalid['human_decisions'] = [{'message_id': 'new-retention-condition', 'disposition': 'needs_clarification'}]
        else:
            ctx.resume_state['requirements_state'] = {'fingerprint': requirement_fingerprint(bound, ctx),
                'pending_clarification_ids': ['new-retention-condition']}
    result, _, _ = invoke(bound, ctx, [audit(bound, ctx, insufficient=['C1']), invalid])
    assert result.payload.verdict == 'blocked'
    assert not any(row['disposition'] == 'applied' for row in result.resume_state.get('human_decisions', []))


@pytest.mark.parametrize('prohibited', [False, True])
def test_unrelated_optional_advice_preserved_unless_public_requirement_forbids_it(prohibited):
    bound, ctx, _ = fixture()
    proposed = 'Proposed integration: display the documented limit in the settings screen. Tests have not been executed.'
    update_report(bound, ctx, '## Evidence', proposed + '\n\n## Evidence')
    bound.acceptance.append('Do not include proposed integration steps.' if prohibited else
                            'Implementation and test execution are not required for this research note.')
    judgment = main(bound)
    if prohibited:
        judgment['criteria'][-1].update(assessment='contradicted', counterevidence='The report contains the explicitly prohibited proposed step.')
        defect = issue(report_excerpt=proposed)
        defect.update(criterion_index=2, reason='This public task explicitly forbids proposed integration steps.',
            expected='Remove the proposed integration step while retaining the supported research finding.')
        judgment['issues'] = [defect]
    result, model, _ = invoke(bound, ctx, [audit(bound, ctx), judgment])
    assert result.payload.verdict == ('changes_requested' if prohibited else 'pass')
    prompt = model.prompts[1][0]['content']
    assert 'NOT REQUIRED does not mean FORBIDDEN' in prompt
    assert 'A proposed step is not a claim it was implemented/tested.' in prompt
