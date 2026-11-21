"""Generic actual-agent evidence gates with scripted outputs, no provider."""
from copy import deepcopy
import hashlib
import json
import pytest

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.proposal_audit import require_audited_completion
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentReply, AgentContext, AgentServices
from test_researcher_v2 import task, fetched, claim, write, receipt, written_and_exported, submit, CATALOG, URL
from test_researcher_v4 import CapturingModel
from test_proposal_audit import judgment


def run(actions, *, sources=None, policy=None, audited=False):
    agent=ResearcherAgentV4(proposal_audit=audited, temporal_policy=policy or TemporalPolicy('2026-11-19'))
    model=CapturingModel(actions)
    ctx=AgentContext(observations=sources or [fetched()])
    result=agent.step(task(),ctx,AgentServices(model=model,tool_catalog=CATALOG))
    return result,model,agent,ctx


def test_wrong_quantity_cannot_be_written_and_has_specific_bounded_repair():
    statement='Batch mode supports 200 records.'
    bad=write(content=statement+'\n'+URL,claims=[claim(statement=statement)])
    result,model,_,_=run([bad,deepcopy(bad)])
    assert result.kind=='fail' and model.calls==2
    assert 'QUANTITY_NOT_ESTABLISHED' in str(model.prompts[1])
    assert 'EVIDENCE_POLICY_UNRESOLVED' in result.payload.message


def test_valid_correction_can_complete_write_without_changing_task_or_quote():
    statement='Batch mode supports 200 records.'
    bad=write(content=statement+'\n'+URL,claims=[claim(statement=statement)])
    result,model,_,_=run([bad,write()])
    assert result.kind=='tool' and result.payload.tool_name=='files.write' and model.calls==2
    assert result.resume_state['claims'][0]['quote']==claim()['quote']


@pytest.mark.parametrize('incorrect', [
    'Bounded excerpt from a local study card; the card is a simulated record, not independent verification of the upstream publication.',
    '该资料卡是模拟记录，未独立核实上游出版物。',
])
def test_source_card_limit_repaired_before_independent_audit(incorrect):
    quote = claim()['quote']
    upstream = 'https://standards.example.org/export'
    text = ('Source metadata: Standards Office. Publication date 2024-04-08. Title: Export bulletin.\n'
            f'Verbatim source excerpt: {quote}\nUpstream publication: {upstream}\n'
            'This complete local study card contains a bounded excerpt of the upstream publication.')
    primary = fetched(text=text, source_origin='local_evidence_card_with_primary_excerpt',
        body_kind='complete_local_card', title='Export bulletin', published_at='2024-04-08',
        sha256=hashlib.sha256(text.encode()).hexdigest(), provenance=f'Standards Office, 2024-04-08, {upstream}')
    corrected = 'The local card excerpts the attributed bulletin. Its date was not independently verified.'
    bad, good = write(claims=[claim(limitations=incorrect)]), write(claims=[claim(limitations=corrected)])
    reply, model, _, _ = run([bad, good, judgment()], sources=[primary], audited=True)
    assert model.calls == 3 and reply.kind == 'tool' and reply.payload.tool_name == 'files.write'
    assert 'PRIMARY_CARD_MISLABELED' in model.prompts[1][-1]['content']
    assert reply.resume_state['claims'][0]['limitations'] == corrected
    assert reply.resume_state['claims'][0]['quote'] == quote


@pytest.mark.parametrize('dates,policy,status',[
    ({'published_at':'2030-01-01'},TemporalPolicy('2026-11-19'),'FUTURE'),
    ({'published_at':'2020-01-01','retrieved_at':'2026-11-19'},TemporalPolicy('2026-11-19',max_age_days=30),'STALE'),
    ({'retrieved_at':'2026-11-19'},TemporalPolicy('2026-11-19',require_publication_date=True),'UNKNOWN'),
    ({'published_at':'11/12/2026'},TemporalPolicy('2026-11-19'),'INVALID'),
])
def test_actual_write_obeys_trusted_date_policy(dates,policy,status):
    result,model,_,_=run([write(),write()],sources=[fetched(**dates)],policy=policy)
    assert result.kind=='fail' and model.calls==2
    assert 'SOURCE_TIME_'+status in str(model.prompts[1])


@pytest.mark.parametrize('dates',[
    {}, {'published_at':'2020-01-01'},
    {'published_at':'2026-11-19','event_date':'2030-01-01'},
])
def test_undated_or_old_stable_evidence_and_scheduled_events_not_blanket_rejected(dates):
    result,_,_,_=run([write()],sources=[fetched(**dates)])
    assert result.kind=='tool'


def test_model_cannot_replace_controller_policy_with_future_cutoff():
    raw=write();raw['resume_state']['evidence_policy']={'as_of':'2100-01-01'}
    result,model,_,_=run([raw,deepcopy(raw)],sources=[fetched(published_at='2030-01-01')])
    assert result.kind=='fail'
    assert '2026-11-19' in str(model.prompts[0])


def test_policy_bound_audit_receipt_cannot_be_reused_under_changed_cutoff():
    result,model,agent,ctx=run([write(),judgment()],audited=True)
    assert result.kind=='tool' and model.calls==2
    stamp=result.resume_state['proposal_audit']
    assert stamp['evidence_policy_fingerprint']==agent.evidence_policy_hash
    audit_input=json.loads(model.prompts[1][-1]['content'])
    assert audit_input['evidence_policy']==agent.evidence_policy
    actual_write=receipt({'tool_name':'files.write','path':'research.md',
        'sha256':hashlib.sha256(result.payload.arguments['content'].encode()).hexdigest(),
        'validated_proposal_audit':stamp},number=2)
    ctx.observations.append(actual_write)
    export=AgentReply(task_id=task().task_id,kind='tool',payload={'tool_name':'artifacts.export','arguments':{'paths':['research.md']}})
    require_audited_completion(export,task(),ctx,evidence_policy_hash=agent.evidence_policy_hash)
    other=ResearcherAgentV4(temporal_policy=TemporalPolicy('2026-11-18'))
    with pytest.raises(ValueError):
        require_audited_completion(export,task(),ctx,evidence_policy_hash=other.evidence_policy_hash)


def test_explicit_startup_policy_types_cannot_be_model_like_dicts():
    with pytest.raises(TypeError):
        ResearcherAgentV4(temporal_policy={'as_of':'2026-11-19'})
    with pytest.raises(TypeError):
        ResearcherAgentV4(semantic_screen='off')


@pytest.mark.parametrize('mode', ['export', 'submit'])
@pytest.mark.parametrize('violation', ['future', 'quantity'])
def test_old_report_release_is_screened_using_actual_receipts(mode, violation):
    ref, wrote, exported = written_and_exported()
    source = fetched(published_at='2030-01-01') if violation == 'future' else fetched()
    if violation == 'quantity':
        wrote.payload['data']['validated_claims'][0]['statement'] = 'Batch mode supports 200 records.'
    raw = submit(ref) if mode == 'submit' else {'kind':'tool','payload':{
        'tool_name':'artifacts.export','arguments':{'paths':['research.md']}}}
    # Even a safe model-authored replacement is not the actual report's claims.
    raw['resume_state'] = {'claims':[claim()]}
    result, model, _, _ = run([raw,deepcopy(raw)],sources=[source,wrote,exported])
    assert result.kind == 'fail' and model.calls == 2
    expected = 'SOURCE_TIME_FUTURE' if violation == 'future' else 'QUANTITY_NOT_ESTABLISHED'
    assert expected in str(model.prompts[1])


@pytest.mark.parametrize('mode', ['export', 'submit'])
def test_eligible_old_report_can_be_released_without_rewriting(mode):
    ref, wrote, exported = written_and_exported()
    raw = submit(ref) if mode == 'submit' else {'kind':'tool','payload':{
        'tool_name':'artifacts.export','arguments':{'paths':['research.md']}}}
    result, model, _, _ = run([raw],sources=[fetched(),wrote,exported])
    assert result.kind == ('submit' if mode == 'submit' else 'tool') and model.calls == 1


@pytest.mark.parametrize('change', ['body','date'])
def test_audit_receipt_is_bound_to_current_source_snapshot(change):
    result, _, agent, ctx = run([write(),judgment()],audited=True)
    actual_write = receipt({'tool_name':'files.write','path':'research.md',
        'sha256':hashlib.sha256(result.payload.arguments['content'].encode()).hexdigest(),
        'validated_proposal_audit':result.resume_state['proposal_audit']},number=2)
    ctx.observations.append(actual_write)
    export = AgentReply(task_id=task().task_id,kind='tool',payload={
        'tool_name':'artifacts.export','arguments':{'paths':['research.md']}})
    require_audited_completion(export,task(),ctx,evidence_policy_hash=agent.evidence_policy_hash)
    if change == 'body':
        ctx.observations[0].payload['data']['text'] += ' An additional limitation is unresolved.'
    else:
        ctx.observations[0].payload['data']['published_at'] = '2030-01-01'
    with pytest.raises(ValueError):
        require_audited_completion(export,task(),ctx,evidence_policy_hash=agent.evidence_policy_hash)
