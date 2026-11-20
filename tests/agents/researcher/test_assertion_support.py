"""Whole-statement accounting and quote-bound assertion obligations.

These scripted semantic labels verify the guard, not the accuracy of a model.
"""
from copy import deepcopy
import time
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.proposal_audit import (
    ProposalAuditUnavailable, audit_proposal, validate_judgment, _judgment_diagnostic,
)
from evo_ma.agents.quote_entailment import statement_fragments
from evo_ma.contracts import AgentContext
from test_proposal_audit import judgment
from test_researcher_v2 import task, fetched, URL
from test_researcher_v4 import CapturingModel


CASES=[
    ('open_channel(retry=True, close=True)', 'The close option defaults to true and ',
     'records are flushed on close.', 'A channel can expose this signature without flushing any records.'),
    ('Cooling starts when input becomes idle.', 'Cooling starts when input becomes idle and ',
     'on complete shutdown.', 'A system may start cooling on idle while shutdown immediately removes power.'),
    ('The pump supports saline.', 'The pump supports saline and ',
     'is safe to run dry.', 'A saline-compatible pump can still require liquid during operation.'),
]


def fixture(source,first,second,counterexample):
    statement=first+second
    claim={'claim_id':'C1','statement':statement,'quote':source,'source_url':URL,
           'evidence_event_id':'event-1','limitations':'No external facts beyond the supplied quote are verified.'}
    proposed=SimpleNamespace(payload=SimpleNamespace(arguments={'content':statement,'path':'research.md','mode':'create'}),
        resume_state={'claims':[claim]})
    raw=judgment(verdict='revise',quote=source,statement=statement,excerpt=statement)
    raw['claim_checks'][0].update(assessment='insufficient',quote_coverage='partial',uncovered_excerpt=second,
        assertion_checks=[{'statement_part':first,'assessment':'supported','quote_excerpt':source,
            'rationale':'This part follows from the actual supplied quote.'},
            {'statement_part':second,'assessment':'insufficient','quote_excerpt':None,
            'rationale':'The supplied quote does not establish this additional behavior.'}],
        quote_compatible_counterexample=counterexample)
    raw['issues'][0].update(problem='The second assertion is not established by the attached quote.',
        correction='Find an actual supporting passage or remove the unsupported assertion.',
        counterexample_or_check=counterexample)
    return proposed,raw


@pytest.mark.parametrize('source,first,second,counterexample',CASES)
def test_independently_falsifiable_behavior_requires_its_own_evidence(source,first,second,counterexample):
    proposed,raw=fixture(source,first,second,counterexample)
    result=validate_judgment(raw,proposed,task())
    assert result['verdict']=='revise'
    assert result['claim_checks'][0]['assertion_checks'][1]['quote_excerpt'] is None
    assert result['claim_checks'][0]['quote_compatible_counterexample']==counterexample


@pytest.mark.parametrize('mutation',['omit','reorder','duplicate','alter_space','borrow_quote','positive_without_quote','erase_reason'])
def test_every_statement_character_and_positive_part_must_remain_bound(mutation):
    proposed,raw=fixture(*CASES[0])
    parts=raw['claim_checks'][0]['assertion_checks']
    if mutation=='omit':parts.pop()
    elif mutation=='reorder':parts.reverse()
    elif mutation=='duplicate':parts.append(deepcopy(parts[0]))
    elif mutation=='alter_space':parts[0]['statement_part']=parts[0]['statement_part'].rstrip()
    elif mutation=='borrow_quote':parts[0]['quote_excerpt']='A different source explicitly guarantees flushing.'
    elif mutation=='positive_without_quote':parts[0]['quote_excerpt']=None
    else:parts[0]['rationale']=' '
    with pytest.raises(ValueError):validate_judgment(raw,proposed,task())


def test_model_cannot_hide_compound_fact_by_returning_one_complete_positive_row():
    proposed,_=fixture(*CASES[0])
    claim=proposed.resume_state['claims'][0]
    raw=judgment(quote=claim['quote'],statement=claim['statement'])
    raw['claim_checks'][0]['assertion_checks']=[{'statement_part':claim['statement'],
        'assessment':'supported','quote_excerpt':claim['quote'],'rationale':'Both parts are asserted to follow.'}]
    with pytest.raises(ValueError,match='controller fragment'):
        validate_judgment(raw,proposed,task())


def test_current_claim_generates_controller_catalog_in_existing_single_critic_call():
    proposed,raw=fixture(*CASES[0]); claim=proposed.resume_state['claims'][0]
    model=CapturingModel([raw]); logs=[]
    from evo_ma.agents.researcher.proposal_audit import ProposalAuditRejected
    with pytest.raises(ProposalAuditRejected):
        audit_proposal(proposed,task(),AgentContext(observations=[fetched(text=claim['quote'])]),
            model=model,log=lambda event,data:logs.append(data),started=time.monotonic(),
            rejected_cache={},max_attempts=1)
    assert model.calls==1
    assert logs[0]['audit_input']['claim_fragment_catalog']==[
        {'claim_id':'C1','statement_parts':statement_fragments(claim['statement'])}]


@pytest.mark.parametrize('signal',['assertion','counterexample'])
def test_schema_repair_cannot_erase_a_new_part_gap_or_counterexample(signal):
    proposed,adverse=fixture(*CASES[0])
    claim=proposed.resume_state['claims'][0]
    approved=judgment(quote=claim['quote'],statement=claim['statement'])
    malformed=deepcopy(approved)
    if signal=='assertion':
        malformed['claim_checks'][0]['assertion_checks']=adverse['claim_checks'][0]['assertion_checks']
    else:
        malformed['claim_checks'][0]['quote_compatible_counterexample']=CASES[0][3]
    model=CapturingModel([malformed,approved]); logs=[]
    with pytest.raises(ProposalAuditUnavailable):
        audit_proposal(proposed,task(),AgentContext(observations=[fetched(text=claim['quote'])]),model=model,
            log=lambda event,data:logs.append(data),started=time.monotonic(),rejected_cache={})
    assert model.calls==2
    assert logs[-1]['validation_diagnostic']['reason']=='REPAIR_ERASED_ADVERSE_SIGNALS'


def test_no_legacy_assertion_accounting_is_synthesized_for_an_old_approval():
    proposed,_=fixture(*CASES[0]); claim=proposed.resume_state['claims'][0]
    old=judgment(quote=claim['quote'],statement=claim['statement'])
    del old['claim_checks'][0]['assertion_checks']
    del old['claim_checks'][0]['quote_compatible_counterexample']
    with pytest.raises(ValueError):validate_judgment(old,proposed,task())


def test_assertion_repair_diagnostic_identifies_trusted_schema_fields_without_echoing_data():
    proposed,raw=fixture(*CASES[0])
    del raw['claim_checks'][0]['assertion_checks'][0]['quote_excerpt']
    with pytest.raises(ValueError) as error:validate_judgment(raw,proposed,task())
    diagnostic=_judgment_diagnostic(error.value)
    assert diagnostic['errors'][0]['path']==['claim_checks',0,'assertion_checks',0,'quote_excerpt']


def test_negative_part_after_sixth_fragment_cannot_be_erased_in_format_repair():
    statement=';'.join(f'Property {index} holds' for index in range(8))+'.'
    proposed,_=fixture(statement,statement,'','The eighth property need not hold.')
    approved=judgment(quote=statement,statement=statement)
    malformed=deepcopy(approved)
    malformed['claim_checks'][0]['assertion_checks'][7].update(assessment='insufficient',quote_excerpt=None)
    model=CapturingModel([malformed,approved]); logs=[]
    with pytest.raises(ProposalAuditUnavailable):
        audit_proposal(proposed,task(),AgentContext(observations=[fetched(text=statement)]),model=model,
            log=lambda event,data:logs.append(data),started=time.monotonic(),rejected_cache={})
    assert model.calls==2
    assert logs[-1]['validation_diagnostic']['reason']=='REPAIR_ERASED_ADVERSE_SIGNALS'


def test_combined_fragment_diagnostic_points_to_actual_coverage_error():
    proposed,_=fixture(*CASES[0]); claim=proposed.resume_state['claims'][0]
    raw=judgment(quote=claim['quote'],statement=claim['statement'])
    raw['claim_checks'][0]['assertion_checks'][0]['statement_part']=claim['statement']
    raw['claim_checks'][0]['assertion_checks'].pop()
    with pytest.raises(ValueError) as caught:validate_judgment(raw,proposed,task())
    assert _judgment_diagnostic(caught.value)['reason']=='ASSERTION_COVERAGE'


def test_excessive_fragment_count_is_unavailable_before_any_model_call():
    statement=';'.join(f'Property {index} holds' for index in range(17))+'.'
    proposed=SimpleNamespace(payload=SimpleNamespace(arguments={'content':statement,'path':'research.md','mode':'create'}),
        resume_state={'claims':[{'claim_id':'C1','statement':statement,'quote':statement,'source_url':URL,
           'evidence_event_id':'event-1','limitations':'Only the supplied source was checked.'}]})
    model=CapturingModel([]); logs=[]
    with pytest.raises(ProposalAuditUnavailable,match='INPUT_LIMIT'):
        audit_proposal(proposed,task(),AgentContext(observations=[fetched(text=statement)]),model=model,
            log=lambda event,data:logs.append(data),started=time.monotonic(),rejected_cache={})
    assert model.calls==0 and logs[0]['error']=='INPUT_LIMIT' and logs[0]['verdict']=='unavailable'
