"""Use the last TWO already authorized attempts for a complete fresh v3 review.

Allocation changes are a root implementation decision under the existing +4
user authorization, not a new approval. Original 12 entries/binding/amendment
remain unchanged; original phase plans and failed outputs are retained.
"""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import argparse
from pathlib import Path
from types import FunctionType
import json
import os
import uuid

import acceptance_recovery_controller as accepted

base=accepted.base;REPO=accepted.REPO;LEDGER=accepted.LEDGER
NAME='accepted-v3-review-followup-1'
REPORT=accepted.REPORT/'review-followup';INPUTS=REPORT/'inputs'
ROOT=Path('/home/aurora/evocollab-sandbox/reports/role-b-closed-loop-20261119d-accepted-review-followup')
TIMEOUT=300.0


def parameters():return {**accepted.parameters('reviewer'),'max_tokens':16384}


def validate_request(packet):
    messages,schema,_=base.validate_request(packet)
    budget=base.Budget.model_validate(packet['budget'])
    return messages,schema,budget.model_copy(update={'remaining_seconds':min(TIMEOUT,budget.remaining_seconds)})


bridge=FunctionType(base.run_worker.__code__,{**base.run_worker.__globals__,'validate_request':validate_request},
                    name='accepted_followup_bridge',argdefs=base.run_worker.__defaults__)
bridge.__kwdefaults__=dict(base.run_worker.__kwdefaults__ or {})


class FollowupClient(accepted.PhaseClient):
    def __init__(self,key,ledger,*,transport=None):
        super().__init__(key,ledger,transport=transport)
        self.settings=replace(self.settings,max_output_tokens=16384,timeout_s=TIMEOUT)
    def generation_parameters(self):return parameters()


def apply_allocation(path,predecessor,allocation):
    ledger=base.BudgetLedger(path,accepted.EXTENSION_LIMITS,predecessor['binding'])
    with ledger._locked():
        data=ledger._read()
        if data!=predecessor or len(data['calls'])!=12 or data['max_calls']!=14 or data.get('quota_allocation_changes'):
            raise ValueError('Expected exact completed 12/14 predecessor.')
        data['quota_allocation_changes']=[allocation];ledger._write(data)


class FollowupLedger(base.TopicLedger):
    def __init__(self,path,predecessor,allocation):
        base.BudgetLedger.__init__(self,path,accepted.EXTENSION_LIMITS,predecessor['binding'])
        self.predecessor=predecessor;self.allocation=allocation;self.phase='reviewer';self.arm='candidate';self.phase_limit=2
        self.last_request_id=None
    def reserve(self,reserved_tokens,provider,model,metadata=None):
        expected={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':parameters()}
        if type(reserved_tokens) is not int or reserved_tokens<1 or provider!='deepseek' or model!=base.MODEL or metadata!=expected:
            raise ValueError('Invalid follow-up request identity.')
        with self._locked():
            data=self._read();calls=data['calls']
            if (calls[:12]!=self.predecessor['calls'] or data['quota_amendments']!=self.predecessor['quota_amendments']
                    or data.get('quota_allocation_changes')!=[self.allocation]):raise ValueError('Original entries/amendment/allocation changed.')
            extra_metadata={**expected,'phase':NAME,'allocation_plan_sha256':self.allocation['plan_sha256'],
                'execution_image_sha256':self.allocation['image_sha256'],'provider_timeout_s':TIMEOUT}
            if any(row.get('metadata')!=extra_metadata for row in calls[12:]):raise ValueError('Unknown extra request.')
            if len(calls)>=14 or sum(self._charged_tokens(row) for row in calls)+reserved_tokens>self.limits.max_reserved_tokens:
                raise ValueError('Authorized total14/remaining2 exhausted.')
            request_id=uuid.uuid4().hex
            calls.append({'request_id':request_id,'provider':provider,'model':model,'reserved_tokens':reserved_tokens,
                'reserved_at_utc':datetime.now(timezone.utc).isoformat(),'status':'reserved','usage':None,'metadata':extra_metadata})
            self._write(data);self.last_request_id=request_id;return request_id


def fresh_input(delivery):
    case=base.load_object(accepted.prior.original.CASES)['cases'][0]
    packet=accepted.prior.original.packet_for(case,'reviewer','2026-11-19',amended=True,artifact=delivery)
    packet['phase']='reviewer';packet['context']['remaining_budget']['remaining_seconds']=700
    for row in packet['context']['observations']:
        if row['payload'].get('data',{}).get('tool_name')=='files.read':
            row['request_id']='accepted-v3-followup-read';row['payload']['request_id']='accepted-v3-followup-read'
            row['evidence_event_ids']=['accepted-v3-followup-read-event']
    return packet


def prepare(images):
    base.configure_images(images);image,image_sha=base.IMAGES['candidate']
    previous=base.load_object(accepted.INPUTS/'manifest.json')
    if image_sha!=previous['image_sha256'] or base.sha_file(image)!=image_sha:raise ValueError('Frozen r2 image changed.')
    for relative,digest in previous['helpers'].items():
        if base.sha_file(REPO/relative)!=digest:raise ValueError('Prior recovery helper changed.')
    if base.sha_file(accepted.prior.original.CASES)!=previous['source_case_sha256']:
        raise ValueError('Original task/source case changed.')
    current=base.load_object(LEDGER)
    if len(current['calls'])!=12 or current!=base.load_object(accepted.ROOT/'ledger-after.json'):
        raise ValueError('Not the completed 12-call predecessor.')
    delivery=base.load_object(accepted.ROOT/'version-3/lineage.json')
    if not delivery['accepted'] or delivery['artifact_ref']['version']!=3 or base.sha_file(Path(delivery['path']))!=delivery['artifact_ref']['sha256']:
        raise ValueError('Actual accepted v3 delivery missing/changed.')
    INPUTS.mkdir(parents=True,exist_ok=False)
    (INPUTS/'predecessor-ledger.json').write_bytes(LEDGER.read_bytes())
    base.save(INPUTS/'reviewer.json',fresh_input(delivery))
    plan={'name':NAME,'created_at':datetime.now(timezone.utc).isoformat(),'new_user_approval':False,
        'allocation_authority':'Root implementation decision under existing user answer: 允许仅此题追加最多 4 次. No new authorization is fabricated.',
        'allocation_change':'Reuse the unused critic slot plus unused Reviewer slot for two complete fresh Reviewer calls; earlier phase plan is retained. Total authorized extra4 and topic14 unchanged.',
        'original_authorization_sha256':base.sha_file(accepted.INPUTS/'authorization.json'),
        'original_recovery_plan_sha256':base.sha_file(accepted.INPUTS/'manifest.json'),
        'source_case_sha256':previous['source_case_sha256'],
        'predecessor_ledger_sha256':base.sha_file(LEDGER),'input_sha256':base.sha_file(INPUTS/'reviewer.json'),
        'accepted_lineage_sha256':base.sha_file(accepted.ROOT/'version-3/lineage.json'),
        'accepted_artifact_sha256':delivery['artifact_ref']['sha256'],'image_path':str(image),'image_sha256':image_sha,
        'generation_parameters':parameters(),'provider_timeout_s':TIMEOUT,'role_budget_s':700,'worker_deadline_s':700,
        'remaining_calls':2,'total_cap':14,'helpers':{str(path.relative_to(REPO)):base.sha_file(path) for path in
            (Path(__file__),accepted.WORKER,Path(accepted.__file__),Path(base.__file__),REPO/'tests/evaluation/test_accepted_review_followup.py')}}
    base.save(INPUTS/'manifest.json',plan);print(json.dumps({'prepared':True,'new_calls':0,'remaining_authorized_calls':2}))


def run(images):
    base.configure_images(images);plan=base.load_object(INPUTS/'manifest.json');plan_sha=base.sha_file(INPUTS/'manifest.json')
    checks=[(REPO/path,digest) for path,digest in plan['helpers'].items()]
    checks += [(LEDGER,plan['predecessor_ledger_sha256']),(INPUTS/'reviewer.json',plan['input_sha256']),
        (INPUTS/'predecessor-ledger.json',plan['predecessor_ledger_sha256']),
        (accepted.prior.original.CASES,plan['source_case_sha256']),
        (accepted.INPUTS/'authorization.json',plan['original_authorization_sha256']),
        (accepted.INPUTS/'manifest.json',plan['original_recovery_plan_sha256']),
        (accepted.ROOT/'version-3/lineage.json',plan['accepted_lineage_sha256']),(Path(plan['image_path']),plan['image_sha256'])]
    if base.IMAGES['candidate']!=(Path(plan['image_path']),plan['image_sha256']) or any(base.sha_file(path)!=digest for path,digest in checks):
        raise ValueError('Follow-up freeze changed.')
    previous=base.load_object(accepted.INPUTS/'manifest.json')
    if any(base.sha_file(REPO/path)!=digest for path,digest in previous['helpers'].items()):
        raise ValueError('Prior recovery helper changed.')
    delivery=base.load_object(accepted.ROOT/'version-3/lineage.json')
    if base.sha_file(Path(delivery['path']))!=plan['accepted_artifact_sha256']:raise ValueError('Accepted report bytes changed.')
    ROOT.mkdir(parents=True,exist_ok=False);public=ROOT/'public';public.mkdir()
    packet=base.load_object(INPUTS/'reviewer.json');base.save(public/'input.json',packet)
    allocation={'id':NAME,'source':'root implementation decision; not new user approval',
        'plan_sha256':plan_sha,'image_sha256':plan['image_sha256'],'topic_cap_unchanged':14,
        'remaining_fresh_reviewer_calls':2,'prior_authorization_sha256':plan['original_authorization_sha256']}
    predecessor=base.load_object(INPUTS/'predecessor-ledger.json')
    base.save(ROOT/'start.json',{'plan':plan,'plan_sha256':plan_sha,'allocation_change':allocation})
    apply_allocation(LEDGER,predecessor,allocation)
    ledger=FollowupLedger(LEDGER,predecessor,allocation)
    client=FollowupClient(base.bound_key(os.environ,'deepseek'),ledger)
    result=bridge(base.worker_command(accepted.WORKER,public,'candidate'),packet,client,ROOT,timeout=700)
    base.save(ROOT/'summary.json',result);current=base.load_object(LEDGER);base.save(ROOT/'ledger-after.json',current)
    verdict=accepted.prior.original.previous.verdict(result['worker_final'])
    outcome={'accepted_delivery':True,'artifact_ref':delivery['artifact_ref'],'fresh_review_verdict':verdict,
        'fresh_review_pass':verdict=='pass','new_calls':len(current['calls'])-12,'http_topic_attempts':len(current['calls']),
        'current_request_attempts':28+len(current['calls']),'original12_entries_preserved':current['calls'][:12]==predecessor['calls'],
        'independent_grade_required':True}
    base.save(ROOT/'outcome.json',outcome);print(json.dumps(outcome,ensure_ascii=False))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prepare',action='store_true');parser.add_argument('--images',type=Path,required=True)
    args=parser.parse_args()
    if args.prepare:prepare(args.images)
    else:run(args.images)


if __name__=='__main__':main()
