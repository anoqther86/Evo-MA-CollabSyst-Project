"""Actual frozen worker, fake HTTP only; exclusive new result file, no credential."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

REPO=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(REPO/'scripts/local'))
import httpx
import support_rework_controller as controller
import support_rework_run as flow

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--images',type=Path)
parser.add_argument('--arm',choices=('baseline','candidate'),default='baseline')
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
if args.output.exists():
    parser.error('Output already exists; preserve the previous smoke result.')
if args.images:
    controller.configure_images(args.images)
if args.arm not in controller.IMAGES:
    parser.error('Candidate smoke requires --images with its frozen image/hash.')
image,sha256=controller.IMAGES[args.arm]
if controller.sha_file(image)!=sha256:
    raise ValueError('Smoke image hash does not match frozen config.')
records=[]
for case in json.loads((flow.DATA/'cases.json').read_text())['cases']:
    for phase in ('researcher','review-generated'):
        with tempfile.TemporaryDirectory(prefix='support-rework-smoke-') as temp:
            directory=Path(temp)
            if phase=='researcher':
                packet=flow.researcher_input(case,'2026-11-19')
            else:
                text='Synthetic report for transport verification only.\n'
                packet,_=flow.reviewer_input(case,'2026-11-19',{'artifact':{'text':text,'sha256':flow.digest(text.encode()),'stage':'accepted_write_only'}},directory/'handoff')
            packet.update(arm=args.arm,phase=phase,case_id=case['id'])
            public=directory/'public';public.mkdir();controller.save(public/'input.json',packet)
            ledger=controller.TopicLedger(directory/'control/ledger.json',controller.campaign_binding(case['id'],'a'*64),args.arm,phase,4 if phase=='researcher' else 2)
            def mock(request):
                return httpx.Response(200,json={'model':controller.MODEL,'choices':[{'finish_reason':'stop','message':{'content':json.dumps({'task_id':'task-1','kind':'fail','payload':{'error_code':'MODEL_ERROR','message':'Offline transport smoke.','recoverable':True}})}}],
                    'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2,'prompt_cache_hit_tokens':0,'prompt_cache_miss_tokens':1}})
            client=controller.FixedClient('synthetic-offline-key',ledger,transport=httpx.MockTransport(mock))
            result=controller.run_worker(controller.worker_command(REPO/'scripts/local/support_rework_worker.py',public,args.arm),packet,client,directory)
            assert result['ok'] and result['worker_final']['reply']['kind']=='fail'
            records.append({'case_id':case['id'],'arm':args.arm,'phase':phase,'mock_http_calls':len(ledger._read()['calls']),'paid_calls':0,'valid_worker_final':True,'image_sha256':sha256})
with args.output.open('x',encoding='utf-8') as handle:
    handle.write(json.dumps(records,indent=2)+'\n')
print(json.dumps({'smokes':len(records),'paid_calls':0}))
