"""Separate post-hoc diagnostic; original topic + new reservations never exceed 10.

No original campaign file, ledger, input, image configuration or rubric is edited.
The new ledger binds the exact original topic ledger, report, input and r3 image.
"""
from __future__ import annotations

import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import support_rework_controller as base
import support_rework_run as original
from evo_ma.providers.budgeted import BudgetLedger, CallLimits
from evo_ma.providers.profiles import bound_key

MODES={'java-audit':'java_synchronized_iteration','w3c-review-replay':'web_image_accessibility',
       'python-audit':'python_named_temporary_file','python-review':'python_named_temporary_file'}
ORIGINAL_COUNTS={'java_synchronized_iteration':8,'web_image_accessibility':8,'python_named_temporary_file':6}
ROOT=Path('/home/aurora/evocollab-sandbox/reports/role-b-support-rework-20261119b-r3-diagnostics')
REPORT=original.REPORT/'diagnostics-r3'
WORKER=Path(__file__).with_name('support_rework_supplement_worker.py')


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class SupplementLedger(BudgetLedger):
    """One supplemental topic ledger, with every phase capped at two attempts."""
    def __init__(self,path,binding,*,original_path,phase=None):
        maximum=binding.get('supplement_max_calls')
        if maximum not in (2,4):
            raise ValueError('Supplement cap must be two or four.')
        super().__init__(path,CallLimits(max_calls=maximum,
            max_reserved_tokens=maximum*(base.INPUT_LIMIT+base.OUTPUT_TOKENS+512),max_input_bytes=base.INPUT_LIMIT),binding)
        self.original_path=Path(original_path)
        self.arm='candidate'
        self.phase=phase or binding.get('mode')
        self.phase_caps=binding.get('phase_caps') or {self.phase:2}
        self.last_request_id=None
        expected=ORIGINAL_COUNTS.get(binding.get('case_id'))
        if (expected is None or binding.get('original_count')!=expected or expected+maximum!=10 or binding.get('combined_topic_max_calls')!=10
                or self.phase not in self.phase_caps or any(cap!=2 for cap in self.phase_caps.values())
                or sum(self.phase_caps.values())!=maximum
                or any(MODES.get(name)!=binding['case_id'] for name in self.phase_caps)):
            raise ValueError('Supplement must retain original count and fixed topic/phase caps.')
        self.verify_original()

    def verify_original(self):
        if self.original_path.is_symlink() or base.sha_file(self.original_path)!=self.binding['original_ledger_sha256']:
            raise ValueError('Original topic ledger changed; no supplemental call is allowed.')
        original_data=base.load_object(self.original_path)
        if (len(original_data.get('calls',[]))!=self.binding['original_count']
                or (original_data.get('binding') or {}).get('case_id')!=self.binding['case_id']):
            raise ValueError('Original topic count or identity differs from frozen diagnostic.')
        return original_data

    def reserve(self,reserved_tokens,provider,model,metadata=None):
        expected={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':base.parameters()}
        if (provider!='deepseek' or model!=base.MODEL or metadata!=expected
                or type(reserved_tokens) is not int or reserved_tokens<1):
            raise ValueError('Invalid supplemental request identity.')
        with self._locked():
            original_data=self.verify_original()
            data=self._read();calls=data['calls']
            for row in calls:
                meta=row.get('metadata') or {}
                if (row.get('provider')!=provider or row.get('model')!=model or meta.get('phase') not in self.phase_caps
                        or meta!={**expected,'phase':meta.get('phase')}):
                    raise ValueError('Retained supplemental request identity changed.')
            phase_used=sum(row['metadata']['phase']==self.phase for row in calls)
            if (len(calls)>=self.limits.max_calls or phase_used>=self.phase_caps[self.phase]
                    or len(original_data['calls'])+len(calls)>=10
                    or sum(self._charged_tokens(row) for row in calls)+reserved_tokens>self.limits.max_reserved_tokens):
                raise ValueError('Original plus supplemental topic budget exhausted.')
            request_id=uuid.uuid4().hex
            calls.append({'request_id':request_id,'provider':provider,'model':model,
                'reserved_tokens':reserved_tokens,'reserved_at_utc':datetime.now(timezone.utc).isoformat(),
                'status':'reserved','usage':None,'metadata':{**expected,'phase':self.phase}})
            self._write(data);self.last_request_id=request_id
            return request_id

    telemetry=base.TopicLedger.telemetry


def original_files(mode):
    case=MODES[mode]
    archive=original.REPORT/'results'/case
    host=original.ROOT/case
    pairs=[(archive/'control/topic-ledger.json',host/'control/topic-ledger.json')]
    if mode.endswith('-audit'):
        names=['candidate/researcher/final.json','candidate/researcher/manifest.json']
    else:
        names=['candidate/researcher/final.json','candidate/generated-handoff/reviewer.json',
               'candidate/review-generated/manifest.json']
        if mode=='w3c-review-replay':
            names.append('candidate/review-generated/call-01-result.json')
    pairs.extend((archive/name,host/name) for name in names)
    for left,right in pairs:
        if base.sha_file(left)!=base.sha_file(right):
            raise ValueError('Archived diagnostic input differs from original campaign bytes.')
    return archive,host,{str(left.relative_to(original.REPO)):base.sha_file(left) for left,_ in pairs}


def public_packet(mode):
    archive,host,original_hashes=original_files(mode)
    original_ledger=base.load_object(host/'control/topic-ledger.json')
    if len(original_ledger['calls'])!=ORIGINAL_COUNTS[MODES[mode]]:
        raise ValueError('Original topic count differs from declared remaining allowance.')
    research=base.load_object(archive/'candidate/researcher/final.json')
    report=research.get('artifact') or research.get('diagnostic_draft')
    if not report or digest(report['text'])!=report['sha256']:
        raise ValueError('Actual generated report/hash is unavailable.')
    if mode.endswith('-audit'):
        proposals=[(event.get('data') or {}).get('audit_input') or {} for event in research.get('events',[])
                   if event.get('event')=='researcher_proposal_audit']
        matching=[audit for audit in proposals if (audit.get('proposed_report') or {}).get('content')==report['text']]
        if not matching:
            raise ValueError('No exact observed draft/claims audit envelope.')
        audit=matching[-1];proposal=audit['proposed_report']
        task_path=original.INPUTS/MODES[mode]/'researcher.json'
        if base.sha_file(task_path)!=base.load_object(archive/'candidate/researcher/manifest.json')['input_sha256']:
            raise ValueError('Research task/context differs from actual original phase input.')
        original_hashes[str(task_path.relative_to(original.REPO))]=base.sha_file(task_path)
        packet=base.load_object(task_path)
        pending=audit['stage_contract']['pending_action']
        packet.update(proposal={'task_id':packet['task']['task_id'],'kind':'tool',
            'payload':{'tool_name':'files.write','arguments':{'path':pending['path'],'mode':pending['mode'],'content':report['text']}},
            'resume_state':{'claims':proposal['claims'],'handoff':proposal['handoff']}},
            evidence_policy=audit['evidence_policy'])
    else:
        task_path=archive/'candidate/generated-handoff/reviewer.json'
        if base.sha_file(task_path)!=base.load_object(archive/'candidate/review-generated/manifest.json')['input_sha256']:
            raise ValueError('Review task/context differs from actual original phase input.')
        packet=base.load_object(task_path)
        if mode=='w3c-review-replay':
            prior=archive/'candidate/review-generated/call-01-result.json'
            result=base.load_object(prior)['result']
            if result.get('ok') is not True:
                raise ValueError('Review replay needs the original actual successful model response.')
            packet.update(recorded_first_result=result,original_first_result_sha256=base.sha_file(prior))
    packet.update(mode=mode,report_sha256=report['sha256'])
    return packet,host,original_hashes


def prepare(mode,images):
    base.configure_images(images)
    image,image_sha=base.IMAGES['candidate']
    revision=re.fullmatch(r'role-b-support-rework-r(\d+)-python311\.sif',image.name)
    if revision is None or int(revision.group(1))<3 or base.sha_file(image)!=image_sha:
        raise ValueError('A separately frozen post-r2 diagnostic image is required.')
    modes=[name for name,topic in MODES.items() if topic==MODES[mode]]
    prepared={}
    for name in modes:
        packet,host,original_hashes=public_packet(name)
        target=REPORT/name;target.mkdir(parents=True,exist_ok=False)
        public=target/'public';public.mkdir()
        base.save(public/'input.json',packet)
        prepared[name]=(target,packet,host,original_hashes)
    if len({item[1]['report_sha256'] for item in prepared.values()})!=1:
        raise ValueError('Shared topic phases must use the identical actual report.')
    count=ORIGINAL_COUNTS[MODES[mode]]
    binding={'profile':'support-rework-r3-post-hoc-diagnostic','case_id':MODES[mode],
        'phase_caps':{name:2 for name in modes},
        'original_ledger_sha256':base.sha_file(host/'control/topic-ledger.json'),'original_count':count,
        'supplement_max_calls':10-count,'combined_topic_max_calls':10,'report_sha256':packet['report_sha256'],
        'input_sha256s':{name:base.sha_file(item[0]/'public/input.json') for name,item in prepared.items()},'image_sha256':image_sha,
        'model':base.MODEL,'generation_parameters':base.parameters()}
    for name,(target,packet,host,original_hashes) in prepared.items():
        manifest={'post_hoc_diagnostic':True,'not_main_comparison':True,'report_regenerated':False,
            'mode':name,'binding':binding,'original_ledger':str(host/'control/topic-ledger.json'),
            'image_path':str(image),'original_files':original_hashes,
            'controller_sha256':base.sha_file(__file__),'shared_transport_sha256':base.sha_file(base.__file__),
            'worker_sha256':base.sha_file(WORKER),'prepared_at_utc':datetime.now(timezone.utc).isoformat(),
            'replay':{'first_response_free_replay':name=='w3c-review-replay','fresh_first_response':name=='python-review'}}
        base.save(target/'manifest.json',manifest)
    print(json.dumps({'prepared':modes,'report_sha256':packet['report_sha256'],'original_calls':count,
                     'additional_topic_cap':10-count,'each_phase_cap':2,'paid_calls':0}))


def verify(mode):
    target=REPORT/mode
    manifest=base.load_object(target/'manifest.json')
    packet=base.load_object(target/'public/input.json')
    if (manifest['mode']!=mode or manifest['binding']['case_id']!=MODES[mode]
            or base.sha_file(target/'public/input.json')!=manifest['binding']['input_sha256s'][mode]
            or base.sha_file(__file__)!=manifest['controller_sha256']
            or base.sha_file(base.__file__)!=manifest['shared_transport_sha256']
            or base.sha_file(WORKER)!=manifest['worker_sha256']
            or base.sha_file(manifest['image_path'])!=manifest['binding']['image_sha256']):
        raise ValueError('Frozen diagnostic script, input or image changed.')
    for name,expected in manifest['original_files'].items():
        if base.sha_file(original.REPO/name)!=expected:
            raise ValueError('Original archived result changed.')
    return target,manifest,packet


def execute(mode,*,mock=False):
    target,manifest,packet=verify(mode)
    if mock:
        import tempfile
        import httpx
        temporary=tempfile.TemporaryDirectory(prefix='support-rework-diagnostic-smoke-')
        directory=Path(temporary.name)
        key='synthetic-offline-key'
        def respond(request):
            return httpx.Response(503,content=b'offline smoke only')
        transport=httpx.MockTransport(respond)
    else:
        directory=ROOT/mode;directory.mkdir(parents=True,exist_ok=False)
        key=bound_key(os.environ,'deepseek');transport=None
    ledger_path=(directory/'control/ledger.json' if mock else ROOT/MODES[mode]/'control/ledger.json')
    ledger=SupplementLedger(ledger_path,manifest['binding'],original_path=manifest['original_ledger'],phase=mode)
    client=base.FixedClient(key,ledger,transport=transport)
    base.IMAGES['candidate']=(Path(manifest['image_path']),manifest['binding']['image_sha256'])
    phase=directory/'audit';phase.mkdir()
    result=base.run_worker(base.worker_command(WORKER,target/'public','candidate'),packet,client,phase)
    ledger.verify_original()
    calls=ledger._read()['calls']
    phase_calls=sum(row['metadata']['phase']==mode for row in calls)
    summary={'mode':mode,'post_hoc_diagnostic':True,'original_calls':manifest['binding']['original_count'],
        'transport':'mock_http' if mock else 'official_provider_http',
        'new_http_reservations_for_phase':phase_calls,'new_http_reservations_for_topic':len(calls),
        'combined_topic_calls':manifest['binding']['original_count']+len(calls),'status':result['worker_final'].get('status'),
        'original_ledger_unchanged':True,'report_sha256':manifest['binding']['report_sha256'],
        'image_sha256':manifest['binding']['image_sha256'],'paid_calls':0 if mock else phase_calls,
        'not_main_comparison':True}
    if mock:
        base.save(target/'offline-smoke.json',summary)
        temporary.cleanup()
    else:
        base.save(directory/'manifest.json',manifest)
        base.save(directory/'summary.json',summary)
    print(json.dumps(summary))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=MODES,required=True)
    parser.add_argument('--images',type=Path)
    operation=parser.add_mutually_exclusive_group(required=True)
    operation.add_argument('--prepare',action='store_true')
    operation.add_argument('--run',action='store_true')
    operation.add_argument('--offline-smoke',action='store_true')
    args=parser.parse_args()
    if args.prepare:
        if args.images is None:
            parser.error('--prepare requires the separate r3 image config.')
        prepare(args.mode,args.images)
    else:
        execute(args.mode,mock=args.offline_smoke)


if __name__=='__main__':
    main()
