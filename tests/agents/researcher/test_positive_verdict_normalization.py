"""One narrowly validated vocabulary recovery; no approval from missing checks."""
from copy import deepcopy
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.proposal_audit import (
    ProposalAuditUnavailable, audit_proposal, validate_judgment,
)
from evo_ma.contracts import AgentContext, TaskInput
from test_proposal_audit import judgment, audits, run, with_design
from test_researcher_v2 import task, write, fetched
from test_researcher_v4 import CapturingModel


def proposal(raw=None):
    raw=raw or write()
    return SimpleNamespace(payload=SimpleNamespace(arguments=raw['payload']['arguments']),
                           resume_state=raw['resume_state'])


def supported_alias(**kwargs):
    raw=judgment(**kwargs)
    raw['verdict']='supported'
    return raw


def test_supported_top_label_normalizes_only_a_fully_validated_positive_judgment_and_logs_original():
    raw=supported_alias(); before=deepcopy(raw)
    result,model,logs=run([write(),raw])
    assert result.kind=='tool' and model.calls==2 and raw==before
    audit=audits(logs)[0]
    assert audit['raw_judgment']['verdict']=='supported' and audit['judgment']['verdict']=='pass'
    assert audit['validated_normalization']['original']=='supported'
    assert audit['validated_normalization']['canonical']=='pass'
    assert audit['judgment']['claim_checks']==raw['claim_checks']


@pytest.mark.parametrize('fault', ['missing_verdict','missing_claim_checks','empty_claim_checks','missing_report_check',
    'missing_criterion','claim_adverse','open_counterexample','issue','unresolved_criterion','empty_rationale',
    'invented_claim','omitted_assertion','unsupported_assertion','unhandled_condition','found_counterexample'])
def test_positive_alias_never_waives_incomplete_adverse_or_unbound_checks(fault):
    raw=supported_alias(steps=1)
    target=proposal(with_design())
    if fault=='missing_verdict': del raw['verdict']
    elif fault=='missing_claim_checks': del raw['claim_checks']
    elif fault=='empty_claim_checks': raw['claim_checks']=[]
    elif fault=='missing_report_check': raw['report_checks'].pop()
    elif fault=='missing_criterion': raw['criterion_checks']=[]
    elif fault=='claim_adverse': raw['claim_checks'][0]['assessment']='insufficient'
    elif fault=='open_counterexample': raw['claim_checks'][0]['quote_compatible_counterexample']='A required condition is absent.'
    elif fault=='issue': raw['issues']=judgment(verdict='revise')['issues']
    elif fault=='unresolved_criterion': raw['criterion_checks'][0]['coverage']='unresolved'
    elif fault=='empty_rationale': raw['report_checks'][0]['rationale']=' '
    elif fault=='invented_claim': raw['claim_checks'][0]['claim_id']='UNKNOWN'
    elif fault=='omitted_assertion': raw['claim_checks'][0]['assertion_checks']=[]
    elif fault=='unsupported_assertion': raw['claim_checks'][0]['assertion_checks'][0]['assessment']='insufficient'
    elif fault=='unhandled_condition':
        raw['step_checks'][0]['preconditions']=[{'condition':'Required mode is unknown','status':'unhandled',
                                              'task_quote':None,'report_branch_quote':None}]
    else: raw['step_checks'][0]['counterexample_found']=True
    with pytest.raises(ValueError): validate_judgment(raw,target,task())


@pytest.mark.parametrize('label',['SUPPORTED','supported ','approved','complete','addressed','yes'])
def test_other_positive_sounding_labels_are_not_aliases(label):
    raw=judgment();raw['verdict']=label
    with pytest.raises(ValueError): validate_judgment(raw,proposal(),task())


@pytest.mark.parametrize('assessment',['supported','addressed','explicit_gap'])
def test_top_alias_requires_explicit_current_criterion_coverage_without_synthesis(assessment):
    raw=supported_alias()
    raw['criterion_checks'][0]['assessment']=assessment
    del raw['criterion_checks'][0]['coverage']
    with pytest.raises(ValueError): validate_judgment(raw,proposal(),task())


def test_a_positive_alias_cannot_erase_a_prior_valid_adverse_signal_during_format_repair():
    malformed=judgment()
    malformed['claim_checks'][0]['assertion_checks'][0]['assessment']='insufficient'
    model=CapturingModel([malformed,supported_alias()]);logs=[]
    with pytest.raises(ProposalAuditUnavailable):
        audit_proposal(proposal(),task(),AgentContext(observations=[fetched()]),model=model,
            log=lambda event,data:logs.append(data),started=time.monotonic(),rejected_cache={})
    assert model.calls==2
    assert logs[-1]['validation_diagnostic']['reason']=='REPAIR_ERASED_ADVERSE_SIGNALS'
    assert all('validated_normalization' not in row for row in logs)


def test_changed_public_criteria_are_not_repaired_by_positive_verdict_alias():
    changed=task().model_copy(update={'acceptance':['A new exact public requirement.']})
    with pytest.raises(ValueError,match='required checks'):
        validate_judgment(supported_alias(),proposal(),changed)


def test_actual_archived_java_positive_vocabulary_failures_validate_without_rewriting_checks():
    root=Path(__file__).resolve().parents[3]
    file=root/'docs/reports/role_b_closed_loop_20261119c/results/java_synchronized_iteration/generate/final.json'
    record=json.loads(file.read_text(encoding='utf-8'))
    old=[row['data'] for row in record['events'] if row['event']=='researcher_proposal_audit']
    assert len(old)==2
    for event in old:
        view=event['audit_input'];report=view['proposed_report'];raw=event['raw_judgment']
        proposed=SimpleNamespace(payload=SimpleNamespace(arguments={'content':report['content']}),
            resume_state={'claims':report['claims'],'handoff':report['handoff']})
        before=deepcopy(raw)
        checked=validate_judgment(raw,proposed,TaskInput.model_validate(view['task']))
        assert raw==before and raw['verdict']=='supported' and checked['verdict']=='pass'
        assert all(checked[key]==raw[key] for key in ('claim_checks','step_checks','report_checks','criterion_checks','issues'))
