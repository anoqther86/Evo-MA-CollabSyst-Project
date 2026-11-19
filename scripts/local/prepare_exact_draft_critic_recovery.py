"""Offline-only readiness for an UNAUTHORIZED critic-only quota extension.

This module has no credential/provider client, network, ledger mutation, or
artifact-delivery path. It replays historical author messages into the real
Researcher guard and accepts ONLY local scripted critic results for tests.
Live execution remains refused until explicit user authorization and a separate
additive ledger amendment exist. Existing Reviewer pass is never imported.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

REPO=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(REPO/'src'))

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.proposal_audit import AUDIT_PROMPT
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, ErrorInfo, ModelResult, ModelUsage, TaskInput, canonical_json

REPORT=REPO/'docs/reports/role_b_closed_loop_20261119d'
PHASE=REPORT/'timeout-recovery/results/revise'
EXPECTED_DRAFT_SHA='56cc64a3c67aa5c3024f51f8347ad6ab2b78f7788a3c6e673183fbdb5f7d8644'


def sha(value):return hashlib.sha256(value).hexdigest()
def read(path):return json.loads(path.read_text(encoding='utf-8'))


def bundle():
    final=read(PHASE/'final.json');packet=read(PHASE/'public/input.json')
    audits=[row['data'] for row in final['events'] if row['event']=='researcher_proposal_audit']
    if len(audits)!=1:raise ValueError('Expected one actual failed audit.')
    audit=audits[0];critic=read(PHASE/'call-03-request.json');draft=final['diagnostic_draft']
    if (audit['verdict']!='unavailable' or final['artifact'] is not None or draft['sha256']!=EXPECTED_DRAFT_SHA
            or sha(draft['text'].encode())!=EXPECTED_DRAFT_SHA
            or audit['audit_input']['proposed_report']['content']!=draft['text']
            or json.loads(critic['messages'][-1]['content'])!=audit['audit_input']
            or sha(canonical_json(audit['audit_input']).encode())!=audit['input_sha256']):
        raise ValueError('Exact unavailable audit/draft binding mismatch.')
    return {'packet':packet,'audit':audit,'draft':draft,'critic_request':critic,
        'author_requests':[read(PHASE/f'call-0{i}-request.json') for i in (1,2)],
        'author_results':[read(PHASE/f'call-0{i}-result.json')['result'] for i in (1,2)]}


class ScriptedCritic:
    """Local test fixture only; no callable/delegate can perform HTTP."""
    def __init__(self,responses):
        if not isinstance(responses,list):raise TypeError('Only local response lists are accepted.')
        self.responses=deepcopy(responses);self.calls=0

    def next(self):
        if self.calls>=len(self.responses):
            return ModelResult(ok=False,error=ErrorInfo(code='MODEL_ERROR',message='Local scripted fixture exhausted.'))
        raw=self.responses[self.calls];self.calls+=1
        if isinstance(raw,ModelResult):return raw
        return ModelResult(ok=True,content=raw,usage=ModelUsage())


def replay_offline(data,scripted,*,live=False):
    if live or type(scripted) is not ScriptedCritic:
        raise PermissionError('No API authorization: explicit future user consent and additive quota amendment are required.')
    if sha(data['draft']['text'].encode())!=EXPECTED_DRAFT_SHA:
        raise ValueError('Historical draft bytes changed.')
    events=[];state={'authors_replayed':0,'critic_requests':0,'mismatch':None}
    class ExactReplay:
        def generate_json(self,messages,schema,budget):
            identity={'messages':messages,'schema':schema}
            index=state['authors_replayed']
            if index<2:
                old=data['author_requests'][index]
                if canonical_json(identity)!=canonical_json({key:old[key] for key in ('messages','schema')}):
                    state['mismatch']='Historical author request no longer reproduces exactly.'
                    return ModelResult(ok=False,error=ErrorInfo(code='MODEL_ERROR',message=state['mismatch']))
                state['authors_replayed']+=1
                old_result=ModelResult.model_validate(data['author_results'][index])
                # Content is exact historical data; replay does not claim new usage.
                return old_result.model_copy(update={'usage':ModelUsage()})
            if messages[0].get('content')!=AUDIT_PROMPT or state['critic_requests']>=2:
                state['mismatch']='Only the existing internal critic and one format repair are permitted.'
                return ModelResult(ok=False,error=ErrorInfo(code='MODEL_ERROR',message=state['mismatch']))
            old=data['critic_request']
            if (schema!=old['schema'] or messages[:2]!=old['messages'][:2]
                    or state['critic_requests']==0 and messages!=old['messages']):
                state['mismatch']='Regenerated critic envelope/schema differs from the actual failed audit.'
                return ModelResult(ok=False,error=ErrorInfo(code='MODEL_ERROR',message=state['mismatch']))
            state['critic_requests']+=1
            return scripted.next()
    agent=ResearcherAgentV4(proposal_audit=True,cache_layout=True,temporal_policy=TemporalPolicy(data['packet']['as_of']))
    reply=agent.step(TaskInput.model_validate(data['packet']['task']),AgentContext.model_validate(data['packet']['context']),
        AgentServices(model=ExactReplay(),tool_catalog=['search.query','search.fetch','files.read','files.write','artifacts.export'],
            log=lambda event,payload:events.append({'event':event,'data':payload})))
    accepted=reply.kind=='tool' and reply.payload.tool_name=='files.write'
    if accepted:
        if (reply.payload.arguments['content']!=data['draft']['text']
                or reply.resume_state.get('proposal_audit',{}).get('report_sha256')!=EXPECTED_DRAFT_SHA
                or reply.resume_state['proposal_audit'].get('verdict')!='pass'):
            raise ValueError('Acceptance does not bind the exact original draft and validated audit.')
    return {'reply':reply.model_dump(mode='json'),'events':events,'state':state,
        'would_return_accepted_write_under_scripted_judgment':accepted,
        'actual_delivery_performed':False,'paid_calls':0,'semantic_accuracy_claim':False}


def prepare():
    data=bundle();target=REPORT/'acceptance-recovery-proposal';target.mkdir(exist_ok=False)
    source_files=[PHASE/'final.json',PHASE/'public/input.json',
        *[PHASE/f'call-0{i}-{suffix}.json' for i in (1,2) for suffix in ('request','result')],PHASE/'call-03-request.json']
    image=read(REPORT/'candidate-image.json');image_path=Path(image['candidate_path'])
    if sha(image_path.read_bytes())!=image['candidate_sha256']:raise ValueError('Current frozen r2 image differs.')
    package={str(path.relative_to(REPO)):sha(path.read_bytes()) for path in sorted((REPO/'src/evo_ma').rglob('*.py'))}
    pending=data['author_results'][1]['content']['payload']['arguments']
    predecessor=REPORT/'results/http_response_cache_directives/version-1/research.md'
    if pending.get('mode')!='update' or sha(predecessor.read_bytes())!=pending.get('expected_sha256'):
        raise ValueError('Pending write no longer binds its actual immutable predecessor.')
    plan={'status':'offline_ready_unapproved','paid_calls_authorized':0,'proposed_max_extra_http_attempts':4,
        'requires_explicit_user_quota_extension':True,'proposed_original_http_topic_cap_after_approval':14,
        'existing_topic_attempts_must_remain':10,'same_topic_no_reset':True,
        'draft_sha256':EXPECTED_DRAFT_SHA,'audit_input_sha256':data['audit']['input_sha256'],
        'frozen_sources':{str(path.relative_to(REPO)):sha(path.read_bytes()) for path in source_files},
        'helper_sha256':sha(Path(__file__).read_bytes()),
        'test_sha256':sha((REPO/'tests/evaluation/test_exact_draft_critic_recovery.py').read_bytes()),
        'current_source_package_sha256':package,'r2_image':image,
        'transaction':{'original_workspace_must_not_be_modified':True,'original_diagnostic_v2_lineage_must_not_be_relabelled':True,
            'new_staging_initialized_from':'immutable original HTTP version-1/research.md',
            'required_staging_predecessor_sha256':pending.get('expected_sha256'),
            'pending_write_mode':pending.get('mode'),'pending_write_path':pending.get('path'),
            'execute_only_after_validated_internal_audit_pass':True,
            'logical_report_id':'research-brief','logical_report_path':'research.md',
            'recovery_staging_lineage':'new isolated recovery branch initialized from verified version1; original workspace unchanged',
            'accepted_artifact_id':'research-brief','accepted_artifact_version':3,
            'parent_lineage':'original research-brief version1 plus this exact historical v2 proposal; new accepted-write version3, never relabel version2',
            'fresh_review_reads':'actual newly delivered accepted artifact bytes and fresh receipt; original draft review is not approval'},
        'proposed_inference':{'model':'deepseek-v4-pro','thinking':{'type':'enabled'},'reasoning_effort':'low',
            'critic_max_tokens':16384,'fresh_reviewer_max_tokens':8192,'timeout_s':180},
        'sequence':['Replay the exact two historical author responses locally through unchanged production Researcher guards; no new author API call.',
            'Require the regenerated critic messages, schema and bound report/source/task/policy envelope to match the actual failed audit exactly.',
            'After explicit authorization, rerun only the internal critic: one HTTP attempt, plus at most one existing production format repair of a completed JSON judgment failing validation. MODEL_ERROR/timeout and a valid semantic revise stop immediately; no retry-until-pass and no truncated-output guessing.',
            'Only a fully validated production audit pass may return an accepted files.write action. Initialize a separate verified staging research.md from immutable v1 so the original expected_sha256 compare-and-write remains valid. Do not overwrite or relabel the original diagnostic v2. Preserve logical report identity research-brief, recording a new accepted version3 with explicit recovery-branch parent lineage; this offline helper does not deliver anything.',
            'Run a fresh Reviewer on the newly accepted delivery: isolated quote audit plus full report/criteria review, two calls. The old Reviewer pass is never sufficient.',
            'Record all extra attempts in an explicit additive quota amendment preserving all original ten calls and binding history; never increase a limit silently or reset the ledger.'],
        'limits':'No real model client, credential access, ledger amendment or file-delivery path is implemented. Scripted offline pass is mechanics only, not renewed semantic approval.'}
    with (target/'proposal.json').open('x',encoding='utf-8') as handle:json.dump(plan,handle,ensure_ascii=False,indent=2)
    print(json.dumps({'prepared':True,'paid_calls':0,'authorized_extra_calls':0,'proposed_extension_max':4}))


if __name__=='__main__':prepare()
