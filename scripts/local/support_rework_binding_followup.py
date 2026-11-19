"""Last remaining topic allowance, bound to both immutable predecessor ledgers."""
from datetime import datetime,timezone
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

import support_rework_controller as base
import support_rework_run as main_run
import support_rework_supplement as previous
from evo_ma.providers.budgeted import BudgetLedger, CallLimits
from evo_ma.providers.profiles import bound_key

MODES={'w3c':{'case':'web_image_accessibility','previous_phase':'w3c-review-replay','counts':[8,1]},
       'python':{'case':'python_named_temporary_file','previous_phase':'python-review','counts':[6,2]}}
ROOT=Path('/home/aurora/evocollab-sandbox/reports/role-b-support-rework-20261119b-binding-final')
REPORT=main_run.REPORT/'binding-final'
WORKER=Path(__file__).with_name('support_rework_binding_worker.py')


class FinalLedger(BudgetLedger):
    def __init__(self,path,binding):
        self.arm='candidate';self.last_request_id=None
        mode=binding.get('mode');rule=MODES.get(mode)
        if (rule is None or binding.get('case_id')!=rule['case']
                or [row.get('count') for row in binding.get('predecessors',[])]!=rule['counts']
                or binding.get('new_max_calls')!=10-sum(rule['counts'])):
            raise ValueError('Invalid fixed final topic allowance.')
        maximum=binding['new_max_calls']
        super().__init__(path,CallLimits(max_calls=maximum,
            max_reserved_tokens=maximum*(base.INPUT_LIMIT+base.OUTPUT_TOKENS+512),max_input_bytes=base.INPUT_LIMIT),binding)
        self.verify_predecessors()

    def verify_predecessors(self):
        count=0
        for record in self.binding['predecessors']:
            path=Path(record['path'])
            if path.is_symlink() or base.sha_file(path)!=record['sha256']:
                raise ValueError('A predecessor ledger changed; final request forbidden.')
            data=base.load_object(path)
            if len(data.get('calls',[]))!=record['count'] or (data.get('binding') or {}).get('case_id')!=self.binding['case_id']:
                raise ValueError('Predecessor ledger count or topic mismatch.')
            count+=len(data['calls'])
        return count

    def reserve(self,reserved_tokens,provider,model,metadata=None):
        expected={'agent_version':'candidate','provider_route':'deepseek','generation_parameters':base.parameters()}
        if (provider!='deepseek' or model!=base.MODEL or metadata!=expected
                or type(reserved_tokens) is not int or reserved_tokens<1):
            raise ValueError('Invalid final-round request identity.')
        with self._locked():
            prior=self.verify_predecessors();data=self._read();calls=data['calls']
            if any(row.get('provider')!=provider or row.get('model')!=model
                   or row.get('metadata')!={**expected,'phase':'binding-final-replay'} for row in calls):
                raise ValueError('Retained final-round reservation identity changed.')
            if (prior+len(calls)>=10 or len(calls)>=self.limits.max_calls
                    or sum(self._charged_tokens(row) for row in calls)+reserved_tokens>self.limits.max_reserved_tokens):
                raise ValueError('All rounds combined have exhausted this topic allowance.')
            identity=uuid.uuid4().hex
            calls.append({'request_id':identity,'provider':provider,'model':model,'reserved_tokens':reserved_tokens,
                'reserved_at_utc':datetime.now(timezone.utc).isoformat(),'status':'reserved','usage':None,
                'metadata':{**expected,'phase':'binding-final-replay'}})
            self._write(data);self.last_request_id=identity
            return identity

    telemetry=base.TopicLedger.telemetry


def prepare(mode,images):
    base.configure_images(images);image,image_sha=base.IMAGES['candidate']
    revision=re.fullmatch(r'role-b-support-rework-r(\d+)-python311\.sif',image.name)
    if revision is None or int(revision.group(1))<5 or base.sha_file(image)!=image_sha:
        raise ValueError('A separate frozen final binding-repair image is required.')
    rule=MODES[mode];case=rule['case']
    originals=[main_run.ROOT/case/'control/topic-ledger.json',previous.ROOT/case/'control/ledger.json']
    archives=[main_run.REPORT/'results'/case/'control/topic-ledger.json',
              previous.REPORT/'results'/case/'control/ledger.json']
    predecessors=[]
    for path,archive,count in zip(originals,archives,rule['counts']):
        if base.sha_file(path)!=base.sha_file(archive):raise ValueError('Predecessor archive mismatch.')
        data=base.load_object(path)
        if len(data['calls'])!=count:raise ValueError('Unexpected predecessor count; do not reset allowance.')
        predecessors.append({'path':str(path),'sha256':base.sha_file(path),'count':count})
    task_path=main_run.REPORT/'results'/case/'candidate/generated-handoff/reviewer.json'
    phase_manifest=base.load_object(main_run.REPORT/'results'/case/'candidate/review-generated/manifest.json')
    if base.sha_file(task_path)!=phase_manifest['input_sha256']:
        raise ValueError('Original report review task/context changed.')
    packet=base.load_object(task_path)
    prior_result=previous.ROOT/rule['previous_phase']/'audit/call-01-result.json'
    prior_archive=previous.REPORT/'results'/rule['previous_phase']/'audit/call-01-result.json'
    if base.sha_file(prior_result)!=base.sha_file(prior_archive):raise ValueError('Prior actual review result changed.')
    recorded=base.load_object(prior_result)['result']
    if recorded.get('ok') is not True:raise ValueError('Only an actual completed model result can be replayed.')
    report_path=main_run.REPORT/'results'/case/'candidate/generated-handoff/report.md'
    report_sha=base.sha_file(report_path)
    if packet['task']['inputs'][0]['sha256']!=report_sha:
        raise ValueError('Generated report hash does not match original Reviewer artifact.')
    packet.update(mode=mode,report_sha256=report_sha,recorded_first_result=recorded,
                  prior_result_sha256=base.sha_file(prior_result))
    target=REPORT/mode;target.mkdir(parents=True,exist_ok=False);public=target/'public';public.mkdir()
    base.save(public/'input.json',packet)
    binding={'profile':'support-rework-final-binding-replay','case_id':case,'mode':mode,
        'predecessors':predecessors,'new_max_calls':10-sum(rule['counts']),
        'report_sha256':report_sha,'input_sha256':base.sha_file(public/'input.json'),
        'prior_result_sha256':base.sha_file(prior_result),'image_sha256':image_sha,
        'generation_parameters':base.parameters()}
    manifest={'post_hoc_diagnostic':True,'report_regenerated':False,'main_comparison_replaced':False,
        'binding':binding,'image_path':str(image),'controller_sha256':base.sha_file(__file__),
        'shared_transport_sha256':base.sha_file(base.__file__),'worker_sha256':base.sha_file(WORKER),
        'source_files':{str(path):base.sha_file(path) for path in [task_path,prior_result,prior_archive,report_path]},
        'prepared_at_utc':datetime.now(timezone.utc).isoformat()}
    base.save(target/'manifest.json',manifest)
    print(json.dumps({'mode':mode,'prepared':True,'prior_calls':sum(rule['counts']),
                     'new_cap':binding['new_max_calls'],'paid_calls':0}))


def verify(mode):
    target=REPORT/mode;manifest=base.load_object(target/'manifest.json');binding=manifest['binding']
    if (binding['mode']!=mode or base.sha_file(__file__)!=manifest['controller_sha256']
            or base.sha_file(base.__file__)!=manifest['shared_transport_sha256']
            or base.sha_file(WORKER)!=manifest['worker_sha256']
            or base.sha_file(target/'public/input.json')!=binding['input_sha256']
            or base.sha_file(manifest['image_path'])!=binding['image_sha256']):
        raise ValueError('Final binding diagnostic freeze changed.')
    for name,sha in manifest['source_files'].items():
        if base.sha_file(name)!=sha:raise ValueError('Preserved original report/result changed.')
    return target,manifest,base.load_object(target/'public/input.json')


def execute(mode,mock=False):
    target,manifest,packet=verify(mode)
    if mock:
        import tempfile
        import httpx
        temporary=tempfile.TemporaryDirectory(prefix='binding-final-smoke-');directory=Path(temporary.name)
        key='synthetic-offline-key';transport=httpx.MockTransport(lambda request:httpx.Response(503,content=b'offline'))
    else:
        directory=ROOT/mode;directory.mkdir(parents=True,exist_ok=False)
        key=bound_key(os.environ,'deepseek');transport=None
    ledger=FinalLedger(directory/'control/ledger.json',manifest['binding'])
    client=base.FixedClient(key,ledger,transport=transport)
    base.IMAGES['candidate']=(Path(manifest['image_path']),manifest['binding']['image_sha256'])
    phase=directory/'review';phase.mkdir()
    result=base.run_worker(base.worker_command(WORKER,target/'public','candidate'),packet,client,phase)
    prior=ledger.verify_predecessors();calls=ledger._read()['calls']
    replayed=result['worker_final']['original_model_results_replayed_without_http']
    if mock and (len(calls)!=1 or replayed!=1):
        raise ValueError('Mock smoke did not exercise exactly one new repair after the replay.')
    summary={'mode':mode,'post_hoc_diagnostic':True,'prior_actual_calls':prior,
        'new_http_reservations':len(calls),'combined_topic_calls':prior+len(calls),
        'paid_calls':0 if mock else len(calls),'transport':'mock_http' if mock else 'official_provider_http',
        'prior_model_results_replayed_without_http':replayed,'predecessor_ledgers_unchanged':True,
        'report_sha256':manifest['binding']['report_sha256'],'image_sha256':manifest['binding']['image_sha256'],
        'final_verdict':(result['worker_final'].get('reply') or {}).get('payload',{}).get('verdict')}
    if mock:
        base.save(target/'offline-smoke.json',summary);temporary.cleanup()
    else:
        base.save(directory/'manifest.json',manifest);base.save(directory/'summary.json',summary)
    print(json.dumps(summary))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--mode',choices=MODES,required=True)
    parser.add_argument('--images',type=Path);action=parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--prepare',action='store_true');action.add_argument('--run',action='store_true')
    action.add_argument('--offline-smoke',action='store_true');args=parser.parse_args()
    if args.prepare:
        if args.images is None:parser.error('--prepare requires separate final image config.')
        prepare(args.mode,args.images)
    else:execute(args.mode,args.offline_smoke)


if __name__=='__main__':main()
