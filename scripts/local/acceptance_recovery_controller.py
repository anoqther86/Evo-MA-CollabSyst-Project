"""Explicitly authorized same-topic +4 amendment; exact-draft acceptance recovery."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import argparse
import hashlib
import json
import os
from pathlib import Path
import uuid

import closed_loop_timeout_recovery as prior
import prepare_exact_draft_critic_recovery as replay
from evo_ma.contracts import AgentReply

base=prior.base;REPO=prior.REPO
NAME='http-accepted-delivery-recovery-1'
REPORT=prior.original.REPORT/'acceptance-recovery'
INPUTS=REPORT/'inputs'
ROOT=Path('/home/aurora/evocollab-sandbox/reports/role-b-closed-loop-20261119d-acceptance-recovery')
WORKER=Path(__file__).with_name('acceptance_recovery_worker.py')
LEDGER=prior.LEDGER
ORIGINAL_TEN_ARCHIVE=prior.REPORT/'results/http-ledger-after.json'
PROPOSAL=prior.original.REPORT/'acceptance-recovery-proposal/proposal.json'
PROPOSAL_SHA='11b5393bb84847c5b18c34a14f605d9f8a02f10a62bd8e64f2e315591d049757'
EXTENSION_LIMITS=base.CallLimits(max_calls=14,
    max_reserved_tokens=prior.HTTP_LIMITS.max_reserved_tokens+4*(base.INPUT_LIMIT+16384+512),max_input_bytes=base.INPUT_LIMIT)
AUTH_QUESTION='HTTP 题已用满你设定的 10 次调用。恢复方案已通过离线验证：保留现有修订稿，仅重新做内部审查和正式写入，再交给 Reviewer 复审。是否允许这题额外使用最多 4 次 DeepSeek 官网调用（内部审查最多 2 次，Reviewer 2 次）？这会把该题上限增加至 14 次；若内部审查判定内容有问题或调用失败，就停止，不强行放行。'
AUTH_ANSWER='允许仅此题追加最多 4 次'


def parameters(phase):
    if phase not in {'critic','reviewer'}:raise ValueError('Unknown acceptance phase.')
    return {**prior.http_parameters(),'max_tokens':16384 if phase=='critic' else 8192}


def amendment(plan_sha,authorization_sha,image_sha):
    return {'id':NAME,'topic':'http_response_cache_directives','old_max_calls':10,'new_max_calls':14,
        'max_additional_calls':4,'critic_max_calls':2,'reviewer_max_calls':2,
        'authorization_sha256':authorization_sha,'plan_sha256':plan_sha,'execution_image_sha256':image_sha,
        'old_binding_meaning':'Original 10-call experiment binding remains unchanged; this explicit user amendment authorizes only these extra phases.',
        'generation_parameters':{phase:parameters(phase) for phase in ('critic','reviewer')},'timeout_s':180.0}


def verify_proposal_sources(proposal):
    checks=[(REPO/path,digest) for path,digest in proposal['frozen_sources'].items()]
    checks += [(Path(replay.__file__),proposal['helper_sha256']),
        (REPO/'tests/evaluation/test_exact_draft_critic_recovery.py',proposal['test_sha256'])]
    if any(base.sha_file(path)!=digest for path,digest in checks):raise ValueError('Approved historical inputs or replay validation changed.')
    data=replay.bundle()
    if data['audit']['input_sha256']!=proposal['audit_input_sha256']:raise ValueError('Approved audit envelope changed.')
    return data


def apply_amendment(path,predecessor,record):
    """One explicit append/amendment, never a budget reset or silent refund."""
    ledger=base.BudgetLedger(path,prior.HTTP_LIMITS,predecessor['binding'])
    with ledger._locked():
        current=ledger._read()
        if current!=predecessor or len(current['calls'])!=10 or current.get('quota_amendments'):
            raise ValueError('Expected the exact completed ten-call predecessor without amendments.')
        current['max_calls']=14;current['max_reserved_tokens']=EXTENSION_LIMITS.max_reserved_tokens
        current['quota_amendments']=[deepcopy(record)]
        ledger._write(current)


class RecoveryLedger(base.TopicLedger):
    def __init__(self,path,predecessor,record,phase):
        if phase not in {'critic','reviewer'}:raise ValueError('Unexpected recovery phase.')
        base.BudgetLedger.__init__(self,path,EXTENSION_LIMITS,predecessor['binding'])
        self.predecessor=predecessor;self.record=record;self.phase=phase;self.arm='candidate';self.phase_limit=2
        self.last_request_id=None

    def reserve(self,reserved_tokens,provider,model,metadata=None):
        expected={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':parameters(self.phase)}
        if type(reserved_tokens) is not int or reserved_tokens<1 or provider!='deepseek' or model!=base.MODEL or metadata!=expected:
            raise ValueError('Invalid accepted-recovery reservation identity.')
        with self._locked():
            data=self._read();calls=data['calls']
            if calls[:10]!=self.predecessor['calls'] or data.get('quota_amendments')!=[self.record]:
                raise ValueError('Original calls or explicit authorization amendment changed.')
            for call in calls[10:]:
                meta=call.get('metadata',{});phase=meta.get('recovery_phase')
                if phase not in {'critic','reviewer'}:raise ValueError('Unknown appended call.')
                wanted={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':parameters(phase),
                    'phase':'accepted-recovery-'+phase,'recovery_phase':phase,'amendment_id':NAME,
                    'authorization_sha256':self.record['authorization_sha256'],'recovery_plan_sha256':self.record['plan_sha256'],
                    'execution_image_sha256':self.record['execution_image_sha256'],'provider_timeout_s':180.0}
                if meta!=wanted:raise ValueError('Extra call is not bound to this authorization/configuration.')
            used=sum(row['metadata']['recovery_phase']==self.phase for row in calls[10:])
            reserve_final=2 if self.phase=='critic' else 0
            if len(calls)+1+reserve_final>14 or used>=2 or sum(self._charged_tokens(row) for row in calls)+reserved_tokens>self.limits.max_reserved_tokens:
                raise ValueError('Authorized topic/phase quota exhausted.')
            request_id=uuid.uuid4().hex
            calls.append({'request_id':request_id,'provider':provider,'model':model,'reserved_tokens':reserved_tokens,
                'reserved_at_utc':datetime.now(timezone.utc).isoformat(),'status':'reserved','usage':None,
                'metadata':{**metadata,'phase':'accepted-recovery-'+self.phase,'recovery_phase':self.phase,'amendment_id':NAME,
                    'authorization_sha256':self.record['authorization_sha256'],'recovery_plan_sha256':self.record['plan_sha256'],
                    'execution_image_sha256':self.record['execution_image_sha256'],'provider_timeout_s':180.0}})
            self._write(data);self.last_request_id=request_id;return request_id


class PhaseClient(prior.LongClient):
    def __init__(self,key,ledger,*,transport=None):
        self.recovery_phase=ledger.phase
        super().__init__(key,ledger,transport=transport)
        self.settings=replace(self.settings,max_output_tokens=parameters(ledger.phase)['max_tokens'])
        self.limits=EXTENSION_LIMITS

    def generation_parameters(self):return parameters(self.recovery_phase)


def stage_predecessor(root,source,expected_sha):
    raw=Path(source).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected_sha:raise ValueError('Recovery staging predecessor mismatch.')
    workspace=root/'workspace';workspace.mkdir()
    path=workspace/'research.md'
    with path.open('xb') as handle:handle.write(raw)
    return path


def deliver_accepted(root,final,bundle):
    """Execute the original guarded update only in the NEW verified v1 staging."""
    reply=AgentReply.model_validate(final['reply'])
    if not final.get('accepted_action') or reply.kind!='tool' or reply.payload.tool_name!='files.write':
        raise ValueError('No real Researcher-accepted write action.')
    args=reply.payload.arguments;stamp=reply.resume_state.get('proposal_audit',{})
    expected=bundle['author_results'][1]['content']['payload']['arguments']['expected_sha256']
    if (args.get('mode')!='update' or args.get('expected_sha256')!=expected or args.get('path')!='research.md'
            or args.get('content')!=bundle['draft']['text'] or stamp.get('verdict')!='pass'
            or stamp.get('report_sha256')!=replay.EXPECTED_DRAFT_SHA):
        raise ValueError('Accepted write differs from the exact audited proposal.')
    # Every identity hash must be re-established by the current production audit.
    original_binding=bundle['audit']['audit_input']['audit_binding']
    if any(stamp.get(key)!=value for key,value in original_binding.items()):raise ValueError('Audit binding differs from original source/task/policy.')
    target=root/'workspace/research.md'
    if target.is_symlink() or base.sha_file(target)!=expected:raise ValueError('Compare-and-write rejected stale recovery staging.')
    raw=args['content'].encode('utf-8');temporary=root/'workspace/research.accepted.tmp'
    with temporary.open('xb') as handle:handle.write(raw)
    if base.sha_file(target)!=expected:raise ValueError('Recovery staging changed before atomic replacement.')
    os.replace(temporary,target)
    if base.sha_file(target)!=replay.EXPECTED_DRAFT_SHA:raise ValueError('Actual write hash mismatch.')
    version=root/'version-3';version.mkdir();saved=version/'research.md';saved.write_bytes(target.read_bytes())
    ref={'artifact_id':'research-brief','version':3,'sha256':replay.EXPECTED_DRAFT_SHA,'media_type':'text/markdown'}
    receipt={'artifact_ref':ref,'path':str(saved),'logical_path':'research.md','accepted':True,
        'stage':'accepted_write_after_fresh_internal_critic','branch':'new-acceptance-recovery-staging',
        'parent_version1_sha256':expected,'historical_diagnostic_version2_sha256':replay.EXPECTED_DRAFT_SHA,
        'historical_version2_relabelled':False,'validated_proposal_audit':stamp,
        'write_receipt':{'ok':True,'mode':'update','expected_sha256':expected,'sha256':replay.EXPECTED_DRAFT_SHA,'bytes':len(raw)},
        'exported':False,'submitted':False}
    base.save(version/'lineage.json',receipt);return receipt


def prepare(images):
    base.configure_images(images);image,image_sha=base.IMAGES['candidate']
    if base.sha_file(PROPOSAL)!=PROPOSAL_SHA:raise ValueError('Approved proposal content changed.')
    proposal=base.load_object(PROPOSAL);bundle=verify_proposal_sources(proposal)
    if image_sha!=proposal['r2_image']['candidate_sha256'] or base.sha_file(image)!=image_sha:raise ValueError('r2 image differs from approved proposal.')
    for relative,digest in proposal['current_source_package_sha256'].items():
        if base.sha_file(REPO/relative)!=digest:raise ValueError('Production package differs from reviewed proposal.')
    predecessor=base.load_object(LEDGER)
    if len(predecessor['calls'])!=10 or predecessor['max_calls']!=10 or predecessor.get('quota_amendments'):
        raise ValueError('HTTP topic not at the approved original ten-call state.')
    if predecessor!=base.load_object(ORIGINAL_TEN_ARCHIVE):raise ValueError('Original ten-call ledger differs from its immutable completion archive.')
    INPUTS.mkdir(parents=True,exist_ok=False)
    authorization={'source':'current chat async question answer, relayed by root agent','stable_message_id':None,
        'question':AUTH_QUESTION,'user_answer':AUTH_ANSWER,'scope':'only http_response_cache_directives',
        'approved_additional_max':4,'new_topic_cap':14,'critic_max':2,'reviewer_max':2,'recorded_at':datetime.now(timezone.utc).isoformat()}
    base.save(INPUTS/'authorization.json',authorization)
    (INPUTS/'predecessor-ledger.json').write_bytes(LEDGER.read_bytes())
    base.save(INPUTS/'critic.json',{'phase':'critic','bundle':bundle})
    v1=prior.original.REPORT/'results/http_response_cache_directives/version-1/research.md'
    (INPUTS/'version-1-research.md').write_bytes(v1.read_bytes())
    helpers=[Path(__file__),WORKER,Path(replay.__file__),Path(prior.__file__),Path(base.__file__),
        REPO/'scripts/local/closed_loop_supplement_ledger.py',REPO/'tests/evaluation/test_acceptance_recovery_controller.py',
        REPO/'scripts/local/closed_loop_supplement_run.py',REPO/'scripts/local/closed_loop_run.py',
        REPO/'scripts/local/closed_loop_controller.py']
    plan={'name':NAME,'proposal_sha256':PROPOSAL_SHA,'authorization_sha256':base.sha_file(INPUTS/'authorization.json'),
        'original_ledger_sha256':base.sha_file(LEDGER),'critic_input_sha256':base.sha_file(INPUTS/'critic.json'),
        'original_ten_archive_sha256':base.sha_file(ORIGINAL_TEN_ARCHIVE),
        'predecessor_file_sha256':base.sha_file(INPUTS/'version-1-research.md'),
        'image_path':str(image),'image_sha256':image_sha,'source_case_sha256':base.sha_file(prior.original.CASES),
        'helpers':{str(path.relative_to(REPO)):base.sha_file(path) for path in helpers},
        'phase_parameters':{phase:parameters(phase) for phase in ('critic','reviewer')},
        'timeout_s':180,'worker_deadline_s':650,'authorized_extra_max':4,'original_calls':10,'new_total_cap':14,
        'sequence':'Historical author replay0paid -> fresh critic1-2 -> real stagedv1CAS write as acceptedv3 -> fresh Reviewer2. Stop if internal acceptance fails.',
        'created_at':datetime.now(timezone.utc).isoformat(),'new_api_calls':0}
    base.save(INPUTS/'manifest.json',plan);print(json.dumps({'prepared':True,'authorized_extra_max':4,'new_api_calls':0}))


def execute(phase,packet,record,predecessor):
    directory=ROOT/phase;directory.mkdir();public=directory/'public';public.mkdir()
    base.save(public/'input.json',packet)
    ledger=RecoveryLedger(LEDGER,predecessor,record,phase)
    base.save(directory/'manifest.json',{'phase':phase,'max_new_calls':2,'amendment':record,
        'input_sha256':base.sha_file(public/'input.json'),'worker_sha256':base.sha_file(WORKER)})
    client=PhaseClient(base.bound_key(os.environ,'deepseek'),ledger)
    print('START accepted recovery '+phase,flush=True)
    result=prior.long_bridge(base.worker_command(WORKER,public,'candidate'),packet,client,directory,timeout=650)
    base.save(directory/'summary.json',result);return result['worker_final']


def run(images):
    base.configure_images(images);plan=base.load_object(INPUTS/'manifest.json');plan_sha=base.sha_file(INPUTS/'manifest.json')
    checks=[(REPO/path,digest) for path,digest in plan['helpers'].items()]
    checks += [(PROPOSAL,plan['proposal_sha256']),(INPUTS/'authorization.json',plan['authorization_sha256']),
        (LEDGER,plan['original_ledger_sha256']),(INPUTS/'predecessor-ledger.json',plan['original_ledger_sha256']),
        (ORIGINAL_TEN_ARCHIVE,plan['original_ten_archive_sha256']),
        (INPUTS/'critic.json',plan['critic_input_sha256']),(INPUTS/'version-1-research.md',plan['predecessor_file_sha256']),
        (Path(plan['image_path']),plan['image_sha256']),(prior.original.CASES,plan['source_case_sha256'])]
    if base.IMAGES['candidate']!=(Path(plan['image_path']),plan['image_sha256']) or any(base.sha_file(path)!=digest for path,digest in checks):
        raise ValueError('Recovery freeze changed.')
    proposal=base.load_object(PROPOSAL);verify_proposal_sources(proposal)
    for relative,digest in proposal['current_source_package_sha256'].items():
        if base.sha_file(REPO/relative)!=digest:raise ValueError('Production package drift.')
    if any(path.is_symlink() for path in (ROOT,*ROOT.parents)):raise ValueError('Recovery root alias rejected.')
    ROOT.mkdir(parents=True,exist_ok=False)
    predecessor=base.load_object(INPUTS/'predecessor-ledger.json');packet=base.load_object(INPUTS/'critic.json')
    pending=packet['bundle']['author_results'][1]['content']['payload']['arguments']
    stage_predecessor(ROOT,INPUTS/'version-1-research.md',pending['expected_sha256'])
    record=amendment(plan_sha,plan['authorization_sha256'],plan['image_sha256'])
    base.save(ROOT/'start.json',{'plan':plan,'plan_sha256':plan_sha,'explicit_authorized_amendment':record})
    apply_amendment(LEDGER,predecessor,record)
    critic=execute('critic',packet,record,predecessor)
    outcome={'accepted_delivery':False,'fresh_review_pass':False,'outcome':'internal_acceptance_failed_stop','old_diagnostic_v2_preserved':True}
    if critic.get('accepted_action'):
        delivery=deliver_accepted(ROOT,critic,packet['bundle'])
        case=base.load_object(prior.original.CASES)['cases'][0]
        review=prior.original.packet_for(case,'reviewer',packet['bundle']['packet']['as_of'],amended=True,artifact=delivery)
        review['context']['remaining_budget']['remaining_seconds']=600
        final=execute('reviewer',{**review,'phase':'reviewer'},record,predecessor)
        verdict=prior.original.previous.verdict(final)
        outcome.update(accepted_delivery=True,fresh_review_verdict=verdict,fresh_review_pass=verdict=='pass',
            artifact_ref=delivery['artifact_ref'],independent_grade_required=True,
            outcome='accepted_delivery_and_fresh_pass_pending_independent_grade' if verdict=='pass' else 'accepted_delivery_review_requires_followup')
    current=base.load_object(LEDGER);base.save(ROOT/'ledger-after.json',current)
    outcome.update(original_calls_preserved=current['calls'][:10]==predecessor['calls'],
        original_binding_preserved=current['binding']==predecessor['binding'],new_attempts=len(current['calls'])-10,
        http_topic_attempts=len(current['calls']),current_request_attempts=28+len(current['calls']))
    base.save(ROOT/'outcome.json',outcome);print(json.dumps(outcome,ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prepare',action='store_true');parser.add_argument('--images',type=Path,required=True)
    args=parser.parse_args()
    if args.prepare:prepare(args.images)
    else:run(args.images)


if __name__=='__main__':main()
