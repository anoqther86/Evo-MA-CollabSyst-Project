"""Generic verdict reconciliation, no network/provider and no answer hardcoding."""
from copy import deepcopy
import json
from pathlib import Path
import pytest

from evo_ma.agents.reviewer import ReviewerAgentV3, ReviewerAgentV4
from evo_ma.agents.reviewer.verdict_recovery import PACKET, CODE
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices
from test_citation_repair import CapturingModel
from test_v2 import context, reply, task, URL, FACT
from test_reviewer_v4_code import fixture as code_fixture, finding_reply


def fixture():
    statement='The limit is 200 items for standard accounts.'
    ctx=context(report=statement+'\nSource: '+URL)
    bad=reply('changes_requested',statement=statement)
    conflict=deepcopy(bad)
    conflict['payload'].update(verdict='pass',issues=[],summary='All requirements satisfied.')
    return task(),ctx,conflict,bad


def invoke(actions, bound, ctx, *, agent=None):
    model=CapturingModel(actions)
    # This suite isolates the legacy repair/reconciliation path; the current
    # canonical two-stage path has its own quote-review tests.
    result=(agent or ReviewerAgentV4(temporal_policy=TemporalPolicy('2026-11-19'),quote_preflight=False)).step(
        bound,ctx,AgentServices(model=model,tool_catalog=['files.read','code.test','search.fetch']))
    return result,model


def test_conflict_gets_specific_anchored_rework_in_existing_two_calls():
    bound,ctx,conflict,repair=fixture()
    result,model=invoke([conflict,repair],bound,ctx)
    assert result.payload.verdict=='changes_requested' and model.calls==2
    assert result.payload.issues[0].observed==repair['payload']['issues'][0]['observed']
    assert PACKET not in result.resume_state
    feedback=model.prompts[1][-1]['content']
    assert 'SAME full statement' in feedback and 'fallible previous model judgments' in feedback
    assert '200 items' in feedback and '20 items' in feedback


@pytest.mark.parametrize('mutation',['pass','drop','relabel','unrelated_issue','wrong_anchor','wrong_source_events'])
def test_repair_cannot_erase_or_launder_source_bound_adverse_findings(mutation):
    bound,ctx,conflict,repair=fixture()
    if mutation=='pass':
        repair=reply(statement=conflict['resume_state']['citation_checks'][0]['statement'])
    elif mutation=='drop':
        repair['resume_state']['citation_checks']=[]
    elif mutation=='relabel':
        repair['resume_state']['citation_checks'][0]['assessment']='supported'
    elif mutation=='unrelated_issue':
        repair['payload']['issues'][0]['observed']='An unrelated formatting preference.'
    elif mutation=='wrong_anchor':
        repair['resume_state']['citation_checks'][0]['statement']='Unseen content'
    else:
        repair['payload']['issues'][0]['evidence_event_ids']=['read']
    result,model=invoke([conflict,repair],bound,ctx)
    assert result.payload.verdict=='blocked' and model.calls==2
    assert result.resume_state['review_validation']['code']==CODE
    assert PACKET in result.resume_state and '200 items' in result.payload.issues[0].observed
    assert 'not independently proven' in result.payload.issues[0].observed


def test_invalid_second_json_keeps_specific_feedback_and_no_third_call():
    bound,ctx,conflict,_=fixture()
    result,model=invoke([conflict,{'nonsense':'bad'}],bound,ctx)
    assert model.calls==2 and result.payload.verdict=='blocked' and PACKET in result.resume_state


@pytest.mark.parametrize('corruption',['quote','event','read','date'])
def test_invalid_provenance_is_not_retained_as_an_author_defect(corruption):
    bound,ctx,conflict,_=fixture()
    if corruption=='quote':conflict['resume_state']['citation_checks'][0]['quote']='Invented excerpt.'
    if corruption=='event':conflict['resume_state']['citation_checks'][0]['evidence_event_id']='invented'
    if corruption=='read':ctx.observations[0].payload['truncated']=True
    if corruption=='date':ctx.observations[1].payload['data']['published_at']='2030-01-01'
    result,_=invoke([conflict,deepcopy(conflict)],bound,ctx)
    assert result.payload.verdict=='blocked'
    # A time-invalid negative quote is never retained as source-grounded.
    for row in result.resume_state.get(PACKET,{}).get('findings',[]):
        assert row['field']!='citation_checks'


def test_trusted_controller_resume_keeps_conflict_but_model_packet_does_not_create_it():
    bound,ctx,conflict,_=fixture()
    blocked,_=invoke([conflict,deepcopy(conflict)],bound,ctx)
    ctx.resume_state=blocked.resume_state
    safe=reply(statement=conflict['resume_state']['citation_checks'][0]['statement'])
    again,model=invoke([safe,deepcopy(safe)],bound,ctx)
    assert again.payload.verdict=='blocked' and PACKET in again.resume_state
    good=reply();good['resume_state'][PACKET]=blocked.resume_state[PACKET]
    clean,_=invoke([good],task(),context())
    assert clean.payload.verdict=='pass' and PACKET not in clean.resume_state


@pytest.mark.parametrize('change',['source','task','policy','artifact'])
def test_changed_evidence_or_requirement_allows_fresh_judgment_not_permanent_latch(change):
    # Deliberately wrong model criticism of a correct report is fallible, not
    # a source-certified truth. Each arm changes ONLY its named control input.
    bound,ctx=task(),context()
    conflict=reply('changes_requested')
    conflict['payload'].update(verdict='pass',issues=[])
    blocked,_=invoke([conflict,deepcopy(conflict)],bound,ctx)
    ctx.resume_state=blocked.resume_state
    supported=reply()
    if change=='source':
        # Add an independent actual fetch; do not rewrite the old receipt.
        fresh=deepcopy(ctx.observations[1])
        fresh.request_id='new-fetch-request'
        fresh.payload['request_id']='new-fetch-request'
        fresh.evidence_event_ids=['new-fetch']
        ctx.observations.append(fresh)
        supported['resume_state']['citation_checks'][0]['evidence_event_id']='new-fetch'
        supported['payload']['evidence_event_ids'].append('new-fetch')
    if change=='task':
        bound.goal='Assess the newly clarified account policy.'
    elif change=='policy':
        pass
    elif change=='artifact':
        bound.inputs[0].version=2
        ctx.observations[0].payload['data']['artifact_ref']['version']=2
        supported['payload']['reviewed_artifacts'][0]['version']=2
    agent=ReviewerAgentV4(temporal_policy=TemporalPolicy('2026-11-20' if change=='policy' else '2026-11-19'))
    result,model=invoke([supported],bound,ctx,agent=agent)
    assert result.payload.verdict=='pass' and model.calls==1 and PACKET not in result.resume_state
    assert PACKET not in model.prompts[0][-1]['content']


def test_actual_controller_human_correction_rechecks_false_negative():
    from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
    bound,ctx=task(),context()
    conflict=reply('changes_requested');conflict['payload'].update(verdict='pass',issues=[])
    blocked,_=invoke([conflict,deepcopy(conflict)],bound,ctx)
    ctx.resume_state=blocked.resume_state
    bound,ctx=apply_human_update(bound,ctx,message_id='correct-scope',
        content='Assess standard accounts only; premium accounts are out of scope.',
        expected_fingerprint=requirement_fingerprint(bound,ctx),
        goal='Review the report about standard accounts only.')
    corrected=reply()
    corrected['resume_state']['human_decisions']=[{'message_id':'correct-scope','disposition':'applied',
        'rationale':'The controller narrowed the task to standard accounts.',
        'effect':'Reassess the source-supported account scope against the current acceptance criteria.'}]
    result,model=invoke([corrected],bound,ctx)
    assert model.calls==1 and result.payload.verdict=='pass' and PACKET not in result.resume_state


def test_overflow_packet_never_silently_resets_to_pass_on_resume():
    from evo_ma.agents.reviewer.verdict_recovery import VERSION, _snapshot
    bound,ctx=task(),context()
    agent=ReviewerAgentV4(temporal_policy=TemporalPolicy('2026-11-19'))
    ctx.resume_state[PACKET]={'version':VERSION,'snapshot':_snapshot(agent,bound,ctx),'overflow':True,'findings':[],'source_urls':[]}
    result,model=invoke([reply()],bound,ctx,agent=agent)
    assert model.calls==1 and result.payload.verdict=='blocked'
    assert result.resume_state[PACKET]['overflow'] is True
    assert 'fresh current artifact/source read' in result.payload.summary


def test_unrelated_new_fetch_cannot_launder_same_evidence_conflict():
    bound,ctx,conflict,_=fixture()
    blocked,_=invoke([conflict,deepcopy(conflict)],bound,ctx)
    ctx.resume_state=blocked.resume_state
    unrelated=deepcopy(ctx.observations[1])
    unrelated.request_id=unrelated.payload['request_id']='unrelated-request'
    unrelated.evidence_event_ids=['unrelated-fetch']
    unrelated.payload['data'].update(url='https://example.org/unrelated',text='A different topic.')
    ctx.observations.append(unrelated)
    laundering=reply(statement=conflict['resume_state']['citation_checks'][0]['statement'])
    result,model=invoke([laundering,deepcopy(laundering)],bound,ctx)
    assert result.payload.verdict=='blocked' and model.calls==2 and PACKET in result.resume_state


@pytest.mark.parametrize('bad_field,bad_value',[('read_event_id',[]),('read_event_id',{}),('test_event_ids',['read'])])
def test_later_malformed_code_findings_are_not_grounded_by_earlier_conflict(bad_field,bad_value):
    from evo_ma.agents.reviewer.verdict_recovery import _grounded
    from evo_ma.contracts import AgentReply
    bound,ctx,good=code_fixture()
    proposed=finding_reply(bound,good)
    proposed['resume_state']['code_findings'][0][bad_field]=bad_value
    rows=_grounded(ReviewerAgentV4(),AgentReply.model_validate(proposed),bound,ctx)
    assert not any(row['field']=='code_findings' for row in rows)


def test_missing_support_branch_cannot_drop_prior_citation_finding():
    from test_reviewer_v4_missing_support import fixture as gap_fixture
    bound,ctx,gap=gap_fixture()
    statement='The limit is 200 items for standard accounts.'
    ctx.observations[0].payload['data']['text']=ctx.observations[0].payload['data']['text'].replace(FACT,statement)
    conflict=deepcopy(gap)
    conflict['resume_state'].pop('missing_support_checks')
    conflict['payload'].update(verdict='pass',issues=[])
    conflict['resume_state']['citation_checks'][0].update(statement=statement,assessment='contradicted')
    conflict['resume_state']['review_checks'][0]['assessment']='contradicted'
    # This second response is otherwise a mechanically valid gap review, but
    # wrongly relabels the earlier numeric contradiction as supported.
    gap['resume_state']['citation_checks'][0]['statement']=statement
    result,model=invoke([conflict,gap],bound,ctx)
    assert result.payload.verdict=='blocked' and model.calls==2 and PACKET in result.resume_state


def test_valid_gap_branch_strips_model_authored_controller_packet():
    from test_reviewer_v4_missing_support import fixture as gap_fixture
    bound,ctx,gap=gap_fixture()
    gap['resume_state'][PACKET]={'version':'forged','findings':[{'malicious':'state'}]}
    result,model=invoke([gap],bound,ctx)
    assert result.payload.verdict=='changes_requested' and model.calls==1 and PACKET not in result.resume_state


@pytest.mark.parametrize('drop',[False,True])
def test_missing_support_verdict_conflict_retains_anchored_gap(drop):
    from test_reviewer_v4_missing_support import fixture as gap_fixture
    bound,ctx,gap=gap_fixture()
    conflict=deepcopy(gap);conflict['payload'].update(verdict='pass',issues=[])
    corrected=deepcopy(gap)
    if drop:
        corrected['resume_state'].pop('missing_support_checks')
        corrected['payload'].update(verdict='pass',issues=[])
        for check in corrected['resume_state']['review_checks']:check['assessment']='supported'
    result,model=invoke([conflict,corrected],bound,ctx)
    assert model.calls==2 and result.payload.verdict==('blocked' if drop else 'changes_requested')
    if drop:
        assert any(row['field']=='missing_support_checks' for row in result.resume_state[PACKET]['findings'])


def test_work_conflict_packet_cannot_convert_offer_to_blocked_review():
    bound,ctx,conflict,_=fixture()
    blocked,_=invoke([conflict,deepcopy(conflict)],bound,ctx)
    ctx.resume_state=blocked.resume_state
    ctx.phase='offer'
    result,model=invoke([{'task_id':bound.task_id,'kind':'accept','payload':{'reason':'Can review current evidence.'}}],bound,ctx)
    assert result.kind=='accept' and model.calls==1 and PACKET not in result.resume_state


def test_later_malformed_api_claim_is_not_captured_or_hashed():
    from evo_ma.agents.reviewer.verdict_recovery import _grounded
    from evo_ma.contracts import AgentReply
    from test_v2 import observation
    bound,ctx,good=code_fixture()
    ctx.observations.append(type(ctx.observations[0]).model_validate(observation('fetch',{
        'tool_name':'search.fetch','url':URL,'status':'fetched','text':FACT})))
    good['resume_state']['api_checks']=[{'claim':[],'code_excerpt':'return items[start:start + size]',
        'source_url':URL,'quote':FACT,'evidence_event_id':'fetch','assessment':'contradicted','reason':'Model finding.'}]
    rows=_grounded(ReviewerAgentV4(),AgentReply.model_validate(good),bound,ctx)
    assert not any(row['field']=='api_checks' for row in rows)


@pytest.mark.parametrize('extra',['oops',{},None])
def test_citation_extra_malformed_event_list_cannot_crash_binding(extra):
    bound,ctx,conflict,repair=fixture()
    conflict['resume_state']['citation_checks'][0]['evidence_event_ids']=extra
    result,model=invoke([conflict,repair],bound,ctx)
    assert model.calls==2 and result.payload.verdict=='changes_requested'


def test_api_finding_cannot_bind_a_code_excerpt_from_an_auxiliary_document():
    import hashlib
    from evo_ma.agents.reviewer.verdict_recovery import _grounded
    from evo_ma.contracts import AgentReply, ArtifactRef, Observation
    from test_v2 import observation
    bound,ctx,good=code_fixture()
    document='A recommendation: use invented_call().'
    ref={'artifact_id':'notes','version':1,'sha256':hashlib.sha256(document.encode()).hexdigest(),'media_type':'text/markdown'}
    bound.inputs.append(ArtifactRef.model_validate(ref))
    good['payload']['reviewed_artifacts'].append(ref)
    ctx.observations.extend([Observation.model_validate(observation('notes-read',{
        'tool_name':'files.read','artifact_ref':ref,'text':document})),
        Observation.model_validate(observation('fetch',{'tool_name':'search.fetch','url':URL,'status':'fetched','text':FACT}))])
    good['resume_state']['api_checks']=[{'claim':'An unrelated API fact.','code_excerpt':'invented_call()',
        'source_url':URL,'quote':FACT,'evidence_event_id':'fetch','assessment':'contradicted','reason':'A model judgment.'}]
    rows=_grounded(ReviewerAgentV4(),AgentReply.model_validate(good),bound,ctx)
    assert not any(row['field']=='api_checks' for row in rows)


def test_extra_code_metadata_cannot_expand_the_source_scope_to_unrelated_url():
    from evo_ma.agents.reviewer.verdict_recovery import _source_urls
    bound,ctx,good=code_fixture()
    row={'field':'code_findings','check':{'source_url':'https://example.org/unrelated'},'source_events':[]}
    assert _source_urls([row],ctx)==[]


@pytest.mark.parametrize('sample',[
    '&lt;a href="https://samples.example.org/"&gt;Example&lt;/a&gt;',
    '`<a href="https://samples.example.org/">Example</a>`',
    '```html\n<a href="https://samples.example.org/">Example</a>\n```',
    '~~~javascript\nconst endpoint="https://samples.example.org/";\n~~~',
])
def test_document_literal_code_urls_are_not_required_evidence_sources(sample):
    from evo_ma.agents.reviewer.artifact_citations import document_reference_urls
    assert document_reference_urls('Source: '+URL+'\n'+sample)=={URL}


@pytest.mark.parametrize('reference',[
    'Source: https://samples.example.org/',
    'Source: `https://samples.example.org/`',
    '[Documentation](https://samples.example.org/)',
    '<a href="https://samples.example.org/">Documentation</a>',
    'The referenced manual is https://samples.example.org/',
])
def test_real_document_references_remain_required_even_next_to_code(reference):
    from evo_ma.agents.reviewer.artifact_citations import document_reference_urls
    assert 'https://samples.example.org/' in document_reference_urls(reference)


def archived_w3c_gap():
    from evo_ma.contracts import TaskInput
    root=Path(__file__).resolve().parents[3]/'docs/reports/role_b_support_rework_20261119b/results/web_image_accessibility/candidate'
    packet=json.loads((root/'generated-handoff/reviewer.json').read_text(encoding='utf-8'))
    raw=json.loads((root/'review-generated/call-01-result.json').read_text(encoding='utf-8'))['result']['content']
    research=json.loads((root/'researcher/final.json').read_text(encoding='utf-8'))
    claims=next(event['data']['audit_input']['proposed_report']['claims'] for event in research['events']
                if event['event']=='researcher_proposal_audit')
    return TaskInput.model_validate(packet['task']),AgentContext.model_validate(packet['context']),raw,claims


def test_archived_bad_gap_anchor_retains_real_diagnosis_and_gets_bounded_repair():
    bound,ctx,raw,claims=archived_w3c_gap()
    fixed=deepcopy(raw)
    fixed['resume_state']['missing_support_checks']=[]
    for index in range(3):
        check=fixed['resume_state']['citation_checks'][index]
        check.update(quote=claims[index]['quote'],assessment='insufficient',
            reason='The submitted attached excerpt is navigation text, not support for this complete statement.')
        fixed['payload']['issues'][index]['observed']=check['statement']+' The attached quote is navigation text.'
    result,model=invoke([raw,fixed],bound,ctx)
    assert result.payload.verdict=='changes_requested' and model.calls==2
    assert 'source_availability_check' not in result.resume_state
    assert 'ATTACHED QUOTE' in model.prompts[1][-1]['content']
    assert 'retained_findings' in model.prompts[1][-1]['content']
    assert 'https://www.w3.org/' not in ReviewerAgentV4()._cited_urls(bound,ctx)


def test_bad_gap_anchor_repair_cannot_erase_useful_adverse_criterion_to_pass():
    bound,ctx,raw,_=archived_w3c_gap()
    erased=deepcopy(raw);erased['payload'].update(verdict='pass',issues=[])
    erased['resume_state']['missing_support_checks']=[]
    for check in erased['resume_state']['review_checks']:check['assessment']='supported'
    result,model=invoke([raw,erased],bound,ctx)
    assert result.payload.verdict=='blocked' and model.calls==2 and PACKET in result.resume_state
    assert 'source_availability_check' not in result.resume_state


def test_same_agent_reused_for_another_task_does_not_retain_private_latch():
    agent=ReviewerAgentV4(temporal_policy=TemporalPolicy('2026-11-19'))
    bound,ctx,conflict,_=fixture()
    blocked,_=invoke([conflict,deepcopy(conflict)],bound,ctx,agent=agent)
    assert blocked.payload.verdict=='blocked'
    clean,_=invoke([reply()],task(),context(),agent=agent)
    assert clean.payload.verdict=='pass'


def test_legacy_v3_still_has_old_single_call_block_behavior():
    bound,ctx,conflict,_=fixture()
    result,model=invoke([conflict],bound,ctx,agent=ReviewerAgentV3())
    assert result.payload.verdict=='blocked' and model.calls==1 and PACKET not in result.resume_state


def test_code_defect_conflict_repair_preserves_actual_code_anchor():
    bound,ctx,good=code_fixture()
    repair=finding_reply(bound,good)
    conflict=deepcopy(repair);conflict['payload'].update(verdict='pass',issues=[])
    result,model=invoke([conflict,repair],bound,ctx)
    assert model.calls==2 and result.payload.verdict=='changes_requested'
    assert 'return items[start:start + size]' in result.payload.issues[0].observed


def test_code_repair_cannot_drop_prior_code_defect_and_pass():
    bound,ctx,good=code_fixture()
    conflict=finding_reply(bound,good);conflict['payload'].update(verdict='pass',issues=[])
    result,model=invoke([conflict,good],bound,ctx)
    assert model.calls==2 and result.payload.verdict=='blocked' and PACKET in result.resume_state


def test_real_archived_verdict_conflict_replays_without_provider():
    root=Path(__file__).resolve().parents[3]/'docs/reports/role_b_live_comparison_20261119/results/web_image_accessibility/candidate/review-adverse'
    packet=json.loads((root/'public-input/input.json').read_text(encoding='utf-8'))
    raw=json.loads((root/'call-01-result.json').read_text(encoding='utf-8'))['result']['content']
    from evo_ma.contracts import TaskInput
    bound,ctx=TaskInput.model_validate(packet['task']),AgentContext.model_validate(packet['context'])
    # A separately constructed, source-anchored correction repairs the output
    # envelope; it is scripted and not credited as live model recovery.
    fixed=deepcopy(raw);bad=fixed['resume_state']['citation_checks'][0]
    criterion=bound.acceptance[1]
    for row in fixed['resume_state']['review_checks']:
        if row['criterion']==criterion:row['assessment']='contradicted'
    fixed['payload'].update(verdict='changes_requested',summary='Correct the alt equivalence claim.',issues=[{
        'criterion':criterion,'location':'report.md:3','observed':bad['statement'],
        'expected':'Use explicit empty alt for the stated decorative image; remove the omitted-alt equivalence.',
        'severity':'error','evidence_event_ids':['read-event-1','fetch-event-1']}])
    result,model=invoke([raw,fixed],bound,ctx)
    assert model.calls==2 and result.payload.verdict=='changes_requested'
