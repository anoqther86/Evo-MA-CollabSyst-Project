"""Quote-isolated critic contract, scope and adverse-preserving repair.

Scripted model responses verify the controller protocol, not semantic accuracy.
Archived real API judgments are counterexamples, never expected task answers.
"""
from copy import deepcopy
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from evo_ma.agents.quote_entailment import statement_fragments

from evo_ma.agents.researcher.proposal_audit import (
    AUDIT_PROMPT, AUDIT_VERSION, JUDGMENT_SCHEMA_VERSION, ProposalJudgment,
    ProposalAuditRejected, ProposalAuditUnavailable, audit_proposal,
    audit_source_fingerprint, validate_judgment,
)
from evo_ma.contracts import AgentContext, AgentReply, TaskInput, canonical_json
from test_proposal_audit import judgment, run, audits
from test_researcher_v2 import task, write, fetched, claim, QUOTE, STATEMENT, URL
from test_researcher_v4 import CapturingModel


def proposal(statement=STATEMENT, quote=QUOTE):
    raw = write(content=statement+'\n'+URL, claims=[claim(statement=statement, quote=quote)])
    raw['task_id'] = task().task_id
    return AgentReply.model_validate(raw)


def test_new_schema_requires_explicit_attached_quote_coverage_without_legacy_autopass():
    assert JUDGMENT_SCHEMA_VERSION == '5'
    schema = ProposalJudgment.model_json_schema()
    assert schema['title'] == 'ResearchProposalAuditV5'
    fields = schema['$defs']['ClaimCheck']
    assert {'quote_coverage','support_excerpt','uncovered_excerpt','assertion_checks','quote_compatible_counterexample'} <= set(fields['required'])
    old = judgment()
    for name in ('quote_coverage','support_excerpt','uncovered_excerpt'):
        del old['claim_checks'][0][name]
    with pytest.raises(ValidationError):
        validate_judgment(old,proposal(),task())


@pytest.mark.parametrize('change', [
    {'support_excerpt':'A real fact from a different paragraph.'},
    {'support_excerpt':QUOTE[:25]+' ... '+QUOTE[-15:]},
    {'support_excerpt':None},
    {'support_excerpt':' '},
    {'quote_coverage':'partial','uncovered_excerpt':STATEMENT},
    {'quote_coverage':'none','support_excerpt':None,'uncovered_excerpt':STATEMENT},
    {'uncovered_excerpt':STATEMENT},
])
def test_supported_claim_needs_consistent_coverage_and_own_contiguous_excerpt(change):
    raw = judgment()
    raw['claim_checks'][0].update(change)
    with pytest.raises(ValueError):
        validate_judgment(raw,proposal(),task())


@pytest.mark.parametrize('coverage,support', [('partial',QUOTE),('none',None)])
def test_inadequate_attached_quote_can_request_specific_rework(coverage,support):
    raw = judgment(verdict='revise')
    raw['claim_checks'][0].update(assessment='insufficient',quote_coverage=coverage,
        support_excerpt=support,uncovered_excerpt=STATEMENT)
    raw['claim_checks'][0]['assertion_checks'][0].update(assessment='insufficient',quote_excerpt=support)
    raw['issues'][0].update(problem='Attached excerpt does not establish the complete assertion.',
        correction='Split the assertion or retrieve an actual excerpt covering the missing part.',
        counterexample_or_check='Compare each resulting assertion with its own attached excerpt.')
    result = validate_judgment(raw,proposal(),task())
    assert result['verdict']=='revise' and result['claim_checks'][0]['quote_coverage']==coverage


def test_uncovered_span_must_be_a_literal_part_of_actual_statement():
    raw = judgment(verdict='revise')
    raw['claim_checks'][0].update(assessment='insufficient',quote_coverage='partial',
        uncovered_excerpt='Invented requirement not present in this report.')
    raw['claim_checks'][0]['assertion_checks'][0]['assessment']='insufficient'
    with pytest.raises(ValueError,match='exact uncovered'):
        validate_judgment(raw,proposal(),task())


@pytest.mark.parametrize('statement,quote,missing', [
    ('The pump supports saline and guarantees dry-run safety.', 'The pump supports saline.', 'guarantees dry-run safety'),
    ('La batterie tient dix heures et fonctionne sous la pluie.', 'La batterie tient dix heures.', 'fonctionne sous la pluie'),
    ('传感器支持低温测量，并保证在真空中工作。', '传感器支持低温测量。', '保证在真空中工作'),
])
def test_multilingual_compound_gaps_survive_a_format_repair(statement,quote,missing):
    proposed = proposal(statement,quote)
    malformed = judgment(quote=quote,statement=statement)
    malformed['claim_checks'][0].update(quote_coverage='partial', uncovered_excerpt=missing)
    # The first model identified a real gap but left overall pass inconsistent.
    # A second positive label cannot erase that signal on unchanged report bytes.
    repaired = judgment(quote=quote,statement=statement)
    model = CapturingModel([malformed,repaired])
    records = []
    with pytest.raises(ProposalAuditUnavailable,match='INVALID_JUDGMENT'):
        audit_proposal(proposed,task(),AgentContext(observations=[fetched(text=quote)]),
            model=model,log=lambda event,data:records.append(data),started=time.monotonic(),rejected_cache={})
    assert model.calls==2
    assert records[-1]['validation_diagnostic']['reason']=='REPAIR_ERASED_ADVERSE_SIGNALS'


def test_critic_sees_only_attached_quotes_and_metadata_not_whole_bodies_or_projection_aliases():
    hidden='UNATTACHED_BODY_FACT_31607'
    source=fetched(text=QUOTE+' '+hidden, model_view_passages=[{'text':hidden,'start':0,'end':1}],snippet=hidden)
    ctx=AgentContext(observations=[source],resume_state={
        'source_view_focus':hidden,'memory':hidden,'source_context_view':{'text':hidden},
        'search_plan':{'snippet':hidden},'old_report':hidden})
    result, model, logs=run([write(),judgment()],context=ctx)
    assert result.kind=='tool'
    view=audits(logs)[0]['audit_input']
    assert view['context']['observations']==[]
    assert set(view['context']['resume_state'])=={'claims'}
    assert view['citation_pairs'][0]['attached_quote']==QUOTE
    assert hidden not in canonical_json(model.prompts[1])
    assert view['source_receipt_index'][0]['body_withheld_for_quote_support_audit'] is True
    assert view['audit_binding']['source_fingerprint']==audit_source_fingerprint(ctx)
    changed=ctx.model_copy(deep=True)
    changed.observations[0].payload['data']['text']+=' Changed full source.'
    assert audit_source_fingerprint(changed)!=view['audit_binding']['source_fingerprint']


def test_pending_write_stage_and_optional_schema_fields_do_not_invent_execution_requirements():
    raw=write()
    raw['resume_state']['stage_contract']={'action_executed':True,'require_existing_written_artifact':True}
    raw['resume_state']['handoff']={'status':'complete','addressed_criteria':[task().goal],
        'gaps':[],'implementation_steps':[],'test_ideas':[]}
    result, _, logs=run([raw,judgment()])
    stage=audits(logs)[0]['audit_input']['stage_contract']
    assert result.kind=='tool'
    assert stage['stage']=='pre_write_research_audit' and stage['action_executed'] is False
    assert stage['pending_action']=={'tool_name':'files.write','path':'research.md','mode':'create'}
    assert not stage['require_existing_written_artifact']
    assert not stage['implementation_steps_required_by_schema'] and not stage['test_ideas_required_by_schema']
    assert stage['implementation_step_count']==stage['test_idea_count']==0


def test_explicit_user_design_and_test_requirement_is_not_removed_by_scope_contract():
    bound=task().model_copy(update={'acceptance':['Provide a concrete boundary test plan for the documented limit.']})
    raw=write()
    rejected=judgment(criteria=bound.acceptance,verdict='revise')
    rejected['issues'][0].update(problem='The explicitly requested boundary test plan is missing.',
        correction='Add a proposed boundary test plan; do not claim it was executed.',
        counterexample_or_check='Check that the requested limit boundary appears in the plan.')
    result, _, logs=run([raw,rejected,deepcopy(raw)],public_task=bound)
    assert result.kind=='fail'
    event=audits(logs)[0]
    assert event['audit_input']['task']['acceptance']==bound.acceptance
    assert event['verdict']=='revise'
    assert 'not a waiver' in AUDIT_PROMPT


def test_real_archived_java_approval_requires_new_quote_coverage_and_can_reject_missing_warning():
    repo=Path(__file__).resolve().parents[3]
    path=repo/'docs/reports/role_b_live_comparison_20261119/results/java_synchronized_iteration/candidate/researcher/final.json'
    record=json.loads(path.read_text(encoding='utf-8'))
    audit=next(row['data'] for row in record['events'] if row['event']=='researcher_proposal_audit')
    view=audit['audit_input']; report=view['proposed_report']
    proposed=SimpleNamespace(payload=SimpleNamespace(arguments={'content':report['content']}),resume_state={
        'claims':report['claims'],'handoff':report['handoff']})
    bound=TaskInput.model_validate(view['task'])
    with pytest.raises(ValidationError):
        validate_judgment(audit['raw_judgment'],proposed,bound)
    revised=deepcopy(audit['raw_judgment'])
    for row,claim_row in zip(revised['claim_checks'],report['claims']):
        row.update(quote_coverage='complete',support_excerpt=claim_row['quote'],uncovered_excerpt=None)
        row.update(assertion_checks=[{'statement_part':part,'assessment':'supported',
            'quote_excerpt':claim_row['quote'],'rationale':'The actual attached excerpt is the sole supporting text.'}
            for part in statement_fragments(claim_row['statement'])],
            quote_compatible_counterexample=None)
    target=report['claims'][2]
    assert '不确定行为' in target['statement'] and 'non-deterministic' not in target['quote']
    revised['claim_checks'][2].update(assessment='insufficient',quote_coverage='none',
        support_excerpt=None,uncovered_excerpt=target['statement'])
    revised['claim_checks'][2]['assertion_checks'][0].update(assessment='insufficient',quote_excerpt=None)
    revised['verdict']='revise'
    revised['report_checks'][0].update(assessment='revise',rationale='The warning is not in its attached quote.')
    revised['issues']=[{'criterion':bound.acceptance[-1],'report_excerpt':target['statement'],
        'problem':'The attached quotation does not contain this warning.',
        'correction':'Select the actual warning as a contiguous quote for this assertion.',
        'counterexample_or_check':'Verify the selected quote itself states the consequence.'}]
    assert validate_judgment(revised,proposed,bound)['verdict']=='revise'


def test_source_metadata_index_remains_bounded_even_with_many_bound_receipts():
    observations=[]
    for index in range(30):
        source=fetched(number=index+1)
        source.evidence_event_ids=['event-1']
        observations.append(source)
    result, _, logs=run([write(),judgment()],context=AgentContext(observations=observations))
    assert result.kind=='tool'
    view=audits(logs)[0]['audit_input']
    assert len(view['source_receipt_index'])==16 and view['source_receipts_omitted_from_index']==14
