"""Current report-pair binding is representation, never semantic adjudication."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import pytest

from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.reviewer.report_registry import CODE, report_registry
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentReply, ArtifactRef, TaskInput, AgentContext, AgentServices
from test_citation_repair import CapturingModel
from test_v2 import task, context, reply, URL, FACT


def fixture(two=False):
    statements=[FACT]+(['The documented voltage is 12 volts.'] if two else [])
    text='## Research findings\n\n'+''.join(s+'\nSource: '+URL+'\n\n' for s in statements)
    text+='## Evidence\n\n'+''.join(f'- **C{i+1}** (line {3+3*i}) → S1\n  - Quote: {s}\n  - Conditions: documented scope\n' for i,s in enumerate(statements))
    text+=f'\n- S1: <{URL}>; event: `forged-print-event`; origin: `snapshot`\n'
    bound,ctx,good=task(),context(report=text,body=' '.join(statements)),reply()
    ref=bound.inputs[0].model_dump();ref['sha256']=hashlib.sha256(text.encode()).hexdigest()
    bound.inputs=[ArtifactRef.model_validate(ref)];ctx.observations[0].payload['data']['artifact_ref']=ref
    good['payload']['reviewed_artifacts']=[ref]
    for s in statements[1:]:
        row=deepcopy(good['resume_state']['citation_checks'][0]);row.update(statement=s,quote=s)
        good['resume_state']['citation_checks'].append(row)
    return bound,ctx,good


def invoke(bound,ctx,actions):
    model=CapturingModel(actions)
    # This suite tests representation/alias guards independently of the new
    # two-stage semantic reviewer, covered in test_quote_review.py.
    out=ReviewerAgentV4(temporal_policy=TemporalPolicy('2026-11-19'),quote_preflight=False).step(bound,ctx,AgentServices(model=model))
    return out,model


def test_current_pairs_pass_and_forged_printed_events_do_not_become_provenance():
    bound,ctx,good=fixture(two=True)
    good['resume_state']['citation_checks']=[{'report_claim_id':f'C{i+1}','assessment':'supported','reason':'Compared whole original pair.'} for i in range(2)]
    result,model=invoke(bound,ctx,[good])
    assert result.payload.verdict=='pass' and model.calls==1
    assert all(row['evidence_event_id']=='fetch' for row in result.resume_state['citation_checks'])


@pytest.mark.parametrize('fault',['replacement_quote','omitted_claim','unknown_id','conflicting_alias','wrong_source'])
def test_pass_requires_every_actual_pair_without_substitution(fault):
    bound,ctx,good=fixture(two=True);bad=deepcopy(good)
    check=bad['resume_state']['citation_checks'][0]
    if fault=='replacement_quote':
        ctx.observations[1].payload['data']['text']+=' Alternate correct wording.'
        check['quote']='Alternate correct wording.'
    if fault=='omitted_claim':bad['resume_state']['citation_checks'].pop()
    if fault=='unknown_id':check['report_claim_id']='C404'
    if fault=='conflicting_alias':check.update(report_claim_id='C1',quote='Different text.')
    if fault=='wrong_source':check['source_url']='https://different.example.org/'
    result,model=invoke(bound,ctx,[bad,deepcopy(bad)])
    assert result.payload.verdict=='blocked' and model.calls==2
    assert result.resume_state['review_validation']['code']==CODE
    fixed,model=invoke(bound,ctx,[bad,good])
    assert fixed.payload.verdict=='pass' and model.calls==2


def test_declared_pair_ids_and_lines_cannot_be_forged_or_reused_across_changed_bytes():
    bound,ctx,_=fixture(two=True)
    original=report_registry(bound,ctx)
    ctx.observations[0].payload['data']['text']=ctx.observations[0].payload['data']['text'].replace('(line 6)','(line 3)')
    assert report_registry(bound,ctx)['status']=='invalid'
    bound.inputs[0].sha256=hashlib.sha256(ctx.observations[0].payload['data']['text'].encode()).hexdigest()
    ctx.observations[0].payload['data']['artifact_ref']=bound.inputs[0].model_dump()
    # Duplicate body selection leaves one declared claim unreviewable.
    assert report_registry(bound,ctx)['status']=='invalid'
    assert original['pairs'][1]['line_start']==6


def test_untrusted_huge_line_number_is_invalid_not_a_parser_crash():
    bound,ctx,_=fixture()
    text=ctx.observations[0].payload['data']['text'].replace('(line 3)','(line '+'9'*5000+')')
    bound.inputs[0].sha256=hashlib.sha256(text.encode()).hexdigest()
    ctx.observations[0].payload['data'].update(text=text,artifact_ref=bound.inputs[0].model_dump())
    assert report_registry(bound,ctx)['status']=='invalid'


def test_ordinary_documents_keep_existing_full_check_format():
    result,model=invoke(task(),context(),[reply()])
    assert result.payload.verdict=='pass' and model.calls==1


def test_ordinary_manual_headings_do_not_claim_the_canonical_renderer_contract():
    bound,ctx=task(),context(report='## Research findings\n\n'+FACT+'\nSource: '+URL+'\n\n## Evidence\n\nA manually written bibliography: '+URL)
    assert report_registry(bound,ctx)['status']=='not_applicable'
    result,model=invoke(bound,ctx,[reply()])
    assert result.payload.verdict=='pass' and model.calls==1


@pytest.mark.parametrize('malformed',[None,7])
def test_malformed_check_list_is_a_bounded_diagnostic_not_a_crash(malformed):
    bound,ctx,good=fixture();good['resume_state']['citation_checks']=malformed
    result,model=invoke(bound,ctx,[good,deepcopy(good)])
    assert result.payload.verdict=='blocked' and model.calls==2


def test_identical_quote_at_different_source_cannot_satisfy_original_report_pair():
    from test_v2 import observation
    from evo_ma.contracts import Observation
    bound,ctx,good=fixture()
    ctx.observations.append(Observation.model_validate(observation('other',{
        'tool_name':'search.fetch','url':'https://other.example.org/manual','status':'fetched','text':FACT})))
    check=good['resume_state']['citation_checks'][0]
    check.pop('source_url');check.pop('evidence_event_id');check['source_request_id']='other-request'
    result,model=invoke(bound,ctx,[good,deepcopy(good)])
    assert result.payload.verdict=='blocked' and model.calls==2


def test_same_claim_id_across_two_current_artifacts_is_ambiguous():
    from evo_ma.contracts import Observation
    bound,ctx,_=fixture()
    second=bound.inputs[0].model_copy(update={'artifact_id':'second'})
    bound.inputs.append(second)
    raw=ctx.observations[0].model_dump();raw['request_id']=raw['payload']['request_id']='second-read'
    raw['evidence_event_ids']=['second-read-event'];raw['payload']['data']['artifact_ref']=second.model_dump()
    ctx.observations.append(Observation.model_validate(raw))
    assert report_registry(bound,ctx)['status']=='invalid'


@pytest.mark.parametrize('verified',[False,True])
def test_body_and_appendix_source_aliases_require_the_actual_redirect_receipt(verified):
    bound,ctx,good=fixture();alias='https://redirect.example.org/guide'
    text=ctx.observations[0].payload['data']['text'].replace('Source: '+URL,'Source: '+alias)
    bound.inputs[0].sha256=hashlib.sha256(text.encode()).hexdigest()
    ctx.observations[0].payload['data'].update(text=text,artifact_ref=bound.inputs[0].model_dump())
    good['payload']['reviewed_artifacts']=[bound.inputs[0].model_dump()]
    if verified:ctx.observations[1].payload['data']['requested_url']=alias
    assert report_registry(bound,ctx)['status']==('ready' if verified else 'invalid')
    if verified:
        good['resume_state']['citation_checks'][0]['source_url']=alias
        result,model=invoke(bound,ctx,[good])
        assert model.calls==1 and result.payload.verdict=='pass'


def test_shorthand_negative_citation_still_gets_the_existing_verdict_recovery():
    bound,ctx,good=fixture();conflict=deepcopy(good)
    conflict['resume_state']['citation_checks']=[{'report_claim_id':'C1','assessment':'insufficient','reason':'An unverified model concern.'}]
    repair=deepcopy(conflict);criterion=bound.acceptance[0]
    repair['payload'].update(verdict='changes_requested',issues=[{'criterion':criterion,'location':'C1',
        'observed':'{{report_claim:C1}}','expected':'Supply the missing support or narrow this assertion.',
        'severity':'error','evidence_event_ids':['read','fetch']}])
    repair['resume_state']['review_checks'][0]['assessment']='contradicted'
    result,model=invoke(bound,ctx,[conflict,repair])
    assert model.calls==2 and result.payload.verdict=='changes_requested'


def test_html_escaped_attached_quote_decodes_once_and_actual_source_url_stays_bound():
    bound,ctx,good=fixture()
    text=ctx.observations[0].payload['data']['text'].replace('  - Quote: '+FACT,'  - Quote: &lt;a href="https://sample.example.org/"&gt;Link&lt;/a&gt;')
    bound.inputs[0].sha256=hashlib.sha256(text.encode()).hexdigest()
    ctx.observations[0].payload['data'].update(text=text,artifact_ref=bound.inputs[0].model_dump())
    pair=report_registry(bound,ctx)['pairs'][0]
    assert pair['quote']=='<a href="https://sample.example.org/">Link</a>' and pair['source_url']==URL


@pytest.mark.parametrize('mode,case',[('w3c-review-replay','web_image_accessibility'),('python-review','python_named_temporary_file')])
def test_latest_actual_diagnostic_response_reaches_one_repair_with_real_pair_ids(mode,case):
    root=Path(__file__).resolve().parents[3]/'docs/reports/role_b_support_rework_20261119b'
    packet=json.loads((root/f'results/{case}/candidate/generated-handoff/reviewer.json').read_text(encoding='utf-8'))
    raw=json.loads((root/f'diagnostics-r3/results/{mode}/audit/call-01-result.json').read_text(encoding='utf-8'))['result']['content']
    bound,ctx=TaskInput.model_validate(packet['task']),AgentContext.model_validate(packet['context'])
    registry=report_registry(bound,ctx)
    assert registry['status']=='ready'
    fixed=deepcopy(raw);criterion=bound.acceptance[-1]
    fixed['payload'].update(verdict='changes_requested',summary='Repair the original attached quotation.',issues=[{
        'criterion':criterion,'location':'Original evidence appendix, C1','observed':'{{report_claim:C1}}',
        'expected':'Replace the attached excerpt with a contiguous passage supporting the complete assertion, or narrow the assertion.',
        'severity':'error','evidence_event_ids':['read-event-1','fetch-event-1']}])
    fixed['resume_state']['missing_support_checks']=[]
    for check in fixed['resume_state']['review_checks']:
        check['assessment']='contradicted' if check['criterion']==criterion else 'supported'
    fixed['resume_state']['citation_checks']=[{'report_claim_id':pair['claim_id'],'assessment':'insufficient' if i==0 else 'supported',
        'reason':'The original attached quote needs its missing factual clause verified.'} for i,pair in enumerate(registry['pairs'])]
    result,model=invoke(bound,ctx,[raw,fixed])
    assert model.calls==2 and result.payload.verdict=='changes_requested'
    assert result.payload.issues[0].observed==registry['pairs'][0]['statement']
    assert 'report_claim_id' in model.prompts[1][-1]['content']
