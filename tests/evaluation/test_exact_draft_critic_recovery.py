"""Actual archived replay and fail-closed critic recovery; all judgments scripted."""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

REPO=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/'scripts/local'))
import prepare_exact_draft_critic_recovery as helper
from evo_ma.agents.quote_entailment import statement_fragments
from evo_ma.agents.researcher.proposal_audit import AXES
from evo_ma.contracts import ModelResult, ErrorInfo


def scripted_pass(data):
    proposed=data['audit']['audit_input']['proposed_report']
    return {'verdict':'pass','claim_checks':[
        {'claim_id':row['claim_id'],'assessment':'supported','quote_coverage':'complete','support_excerpt':row['quote'],
         'uncovered_excerpt':None,'assertion_checks':[{'statement_part':part,'assessment':'supported',
            'quote_excerpt':row['quote'],'rationale':'Scripted plumbing fixture only.'} for part in statement_fragments(row['statement'])],
         'quote_compatible_counterexample':None,'rationale':'Scripted plumbing fixture only.'} for row in proposed['claims']],
        'step_checks':[],'criterion_checks':[{'criterion':criterion,'assessment':'supported','coverage':'addressed',
            'rationale':'Scripted plumbing fixture only.'} for criterion in data['audit']['audit_input']['task']['acceptance']],
        'report_checks':[{'axis':axis,'assessment':'supported','rationale':'Scripted plumbing fixture only.'} for axis in AXES],
        'issues':[]}


def test_actual_two_author_replays_reproduce_exact_critic_and_validated_write_without_delivery():
    data=helper.bundle();result=helper.replay_offline(data,helper.ScriptedCritic([scripted_pass(data)]))
    assert result['state']=={'authors_replayed':2,'critic_requests':1,'mismatch':None}
    assert result['would_return_accepted_write_under_scripted_judgment']
    assert not result['actual_delivery_performed'] and result['paid_calls']==0 and not result['semantic_accuracy_claim']
    audit=next(row['data'] for row in result['events'] if row['event']=='researcher_proposal_audit')
    assert audit['audit_input']==data['audit']['audit_input']


def test_invalid_or_truncated_judgment_never_returns_accepted_write():
    data=helper.bundle();result=helper.replay_offline(data,helper.ScriptedCritic([{'verdict':'pass'},{'verdict':'pass'}]))
    assert not result['would_return_accepted_write_under_scripted_judgment']
    assert result['state']['critic_requests']==2 and not result['actual_delivery_performed']


def test_format_repair_is_bounded_and_still_runs_full_production_validation():
    data=helper.bundle();result=helper.replay_offline(data,helper.ScriptedCritic([{'verdict':'pass'},scripted_pass(data)]))
    assert result['state']['critic_requests']==2
    assert result['would_return_accepted_write_under_scripted_judgment']


def test_changed_source_or_audit_cannot_reuse_historical_author_or_approval():
    data=helper.bundle();bad=deepcopy(data)
    source=next(row for row in bad['packet']['context']['observations'] if row['payload'].get('data',{}).get('tool_name')=='search.fetch')
    source['payload']['data']['text']+=' Changed source body.'
    result=helper.replay_offline(bad,helper.ScriptedCritic([scripted_pass(data)]))
    assert not result['would_return_accepted_write_under_scripted_judgment'] and result['state']['mismatch']
    bad=deepcopy(data);bad['draft']['text']+=' forged'
    with pytest.raises(ValueError):helper.replay_offline(bad,helper.ScriptedCritic([scripted_pass(data)]))


def test_live_or_external_model_path_is_refused_without_any_call():
    data=helper.bundle();model=helper.ScriptedCritic([scripted_pass(data)])
    with pytest.raises(PermissionError):helper.replay_offline(data,model,live=True)
    with pytest.raises(PermissionError):helper.replay_offline(data,object())
    assert model.calls==0


def test_valid_semantic_rejection_stops_without_retrying_critic_until_pass():
    data=helper.bundle();bad=scripted_pass(data);criterion=bad['criterion_checks'][0]['criterion']
    bad['verdict']='revise';bad['criterion_checks'][0].update(assessment='revise',coverage='unresolved')
    bad['report_checks'][0]['assessment']='revise'
    bad['issues']=[{'criterion':criterion,'report_excerpt':data['audit']['audit_input']['proposed_report']['claims'][0]['statement'],
        'problem':'Scripted negative fixture: required condition missing.','correction':'Substantiate the condition with its own source.',
        'counterexample_or_check':'Check the stated applicability against the exact quote.'}]
    model=helper.ScriptedCritic([bad,scripted_pass(data)])
    result=helper.replay_offline(data,model)
    assert not result['would_return_accepted_write_under_scripted_judgment']
    assert model.calls==1 and result['state']['critic_requests']==1


def test_transport_or_model_error_stops_without_format_retry():
    data=helper.bundle();model=helper.ScriptedCritic([
        ModelResult(ok=False,error=ErrorInfo(code='MODEL_ERROR',message='Scripted provider failure.')),
        scripted_pass(data)])
    result=helper.replay_offline(data,model)
    assert not result['would_return_accepted_write_under_scripted_judgment']
    assert model.calls==1 and result['state']['critic_requests']==1
