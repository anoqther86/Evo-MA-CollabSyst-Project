"""Advisory scope regressions; scripted judgments test protocol, not LLM quality."""
from copy import deepcopy
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest
from evo_ma.agents.quote_entailment import statement_fragments

from evo_ma.agents.researcher.proposal_audit import (
    AUDIT_PROMPT, AUDIT_VERSION, ProposalAuditRejected, audit_proposal, validate_judgment,
)
from evo_ma.agents.researcher.v4 import V4_INSTRUCTIONS
from evo_ma.contracts import AgentContext, TaskInput
from test_proposal_audit import judgment
from test_researcher_v2 import task, fetched, URL
from test_researcher_v4 import CapturingModel


def test_archived_real_advisory_branch_is_available_as_discharge_without_execution_proof():
    root=Path(__file__).resolve().parents[3]
    path=root/'docs/reports/role_b_support_rework_20261119b/results/java_synchronized_iteration/candidate/researcher/final.json'
    record=json.loads(path.read_text(encoding='utf-8'))
    audit=[row['data'] for row in record['events'] if row['event']=='researcher_proposal_audit'][-1]
    view=audit['audit_input']; report=view['proposed_report']
    proposed=SimpleNamespace(payload=SimpleNamespace(arguments={'content':report['content'],
        'path':'research.md','mode':'create'}),resume_state={'claims':report['claims'],'handoff':report['handoff']})
    bound=TaskInput.model_validate(view['task'])
    branch=report['handoff']['implementation_steps'][2]
    assert branch in record['diagnostic_draft']['text']
    assert '若存在直接访问底层列表的线程' in branch and '需先消除该直接访问' in branch
    # The old model called this explicit advisory condition unhandled. We do not
    # auto-change its finding: it remains a valid rejection under either version.
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        validate_judgment(audit['raw_judgment'],proposed,bound)
    reassessed=deepcopy(audit['raw_judgment'])
    for check,claim in zip(reassessed['claim_checks'],report['claims']):
        check.update(assertion_checks=[{'statement_part':part,'assessment':'supported',
            'quote_excerpt':claim['quote'],'rationale':'The entire assertion is present in this actual excerpt.'}
            for part in statement_fragments(claim['statement'])],
            quote_compatible_counterexample=None)
    assert validate_judgment(reassessed,proposed,bound)['verdict']=='revise'
    reassessed.update(verdict='pass',issues=[])
    for check in reassessed['report_checks']:
        check.update(assessment='supported',rationale='The brief states the prerequisite without claiming implementation.')
    for check in reassessed['step_checks']:
        check.update(assessment='supported',counterexample_found=False,
            effect_trace='The advice requires removing direct backing access before relying on the wrapper.',
            rationale='The report explicitly states the necessary advisory prerequisite.')
        for condition in check['preconditions']:
            if condition['status']=='unhandled':
                condition.update(status='handled',report_branch_quote=branch)
    assert validate_judgment(reassessed,proposed,bound)['verdict']=='pass'
    source_packet=json.loads((root/'docs/reports/role_b_support_rework_20261119b/inputs-r3/java_synchronized_iteration/researcher.json').read_text(encoding='utf-8'))
    model=CapturingModel([reassessed]); logs=[]
    stamp=audit_proposal(proposed,bound,AgentContext.model_validate(source_packet['context']),model=model,
        log=lambda event,data:logs.append(data),started=time.monotonic(),rejected_cache={},max_attempts=1)
    assert model.calls==1 and stamp['critic_version']==AUDIT_VERSION!=audit['critic_version']
    assert 'Inspect the ENTIRE report' in model.prompts[0][0]['content']
    assert logs[0]['audit_input']['stage_contract']['action_executed'] is False


@pytest.mark.parametrize('source,condition,operation',[
    ('Restoration requires a verified backup.','a verified backup','restoration'),
    ('Pressure measurement requires a calibrated sensor.','a calibrated sensor','pressure measurement'),
])
def test_advisory_prerequisite_and_unsafe_unconditional_recipe_remain_distinct(source,condition,operation):
    bound=task().model_copy(update={'goal':'Explain the documented prerequisite; provide advice only, without implementation or execution.'})
    branch=f'Before {operation}, require {condition}; if it is absent, do not perform {operation}.'
    claim={'claim_id':'C1','statement':source,'quote':source,'source_url':URL,
           'evidence_event_id':'event-1','limitations':'Only the stated prerequisite is documented.'}
    def report(advice):
        return SimpleNamespace(payload=SimpleNamespace(arguments={'content':source+'\n'+advice,
            'path':'research.md','mode':'create'}),resume_state={'claims':[claim],
            'handoff':{'implementation_steps':[advice],'gaps':[]}})
    proposed=report(branch)
    approved=judgment(criteria=[bound.goal],steps=1,quote=source,statement=source)
    approved['step_checks'][0].update(preconditions=[{'condition':condition,'status':'handled',
        'task_quote':None,'report_branch_quote':branch}],rationale='The advice states the documented prerequisite.')
    assert validate_judgment(approved,proposed,bound)['verdict']=='pass'
    unsafe=f'Perform {operation} even when {condition} is absent.'
    adverse=judgment(criteria=[bound.goal],steps=1,quote=source,statement=source,verdict='revise',excerpt=unsafe)
    adverse['step_checks'][0].update(preconditions=[{'condition':condition,'status':'unhandled',
        'task_quote':None,'report_branch_quote':None}],counterexample_found=True,
        unresolved_conflict_claim_ids=['C1'])
    adverse['issues'][0].update(problem='The advice bypasses the documented prerequisite.',
        correction=branch,counterexample_or_check=f'Consider an input without {condition}.')
    model=CapturingModel([adverse])
    with pytest.raises(ProposalAuditRejected):
        audit_proposal(report(unsafe),bound,AgentContext(observations=[fetched(text=source)]),
            model=model,log=lambda *args:None,started=time.monotonic(),rejected_cache={})
    fabricated=deepcopy(approved)
    with pytest.raises(ValueError,match='actual report branch'):
        validate_judgment(fabricated,report(unsafe),bound)
    assert model.calls==1


def test_scope_instruction_does_not_make_optional_schema_fields_mandatory():
    assert 'leave implementation_steps and test_ideas empty unless\nrequested' in V4_INSTRUCTIONS
    assert 'In addition to sourced API\nfacts, include' not in V4_INSTRUCTIONS
    assert 'When actual implementation or verification IS requested, retain that requirement' in AUDIT_PROMPT
    assert 'a genuinely unconditional unsafe recipe' in AUDIT_PROMPT
