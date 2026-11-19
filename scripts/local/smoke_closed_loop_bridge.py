"""Real isolated image and bridge with a strictly local scripted HTTP transport.

This validates mechanics only. Scripted semantic judgments are not live quality
results and are excluded from the paid campaign's ledger and success measures.
"""
from copy import deepcopy
import argparse
import json
from pathlib import Path

import httpx

import closed_loop_run as runner
import closed_loop_controller as ctl


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--images',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    ctl.base.configure_images(args.images)
    image,image_sha=ctl.base.IMAGES['candidate']
    if ctl.base.sha_file(image)!=image_sha:raise ValueError('Image hash mismatch.')
    directory=args.output; directory.mkdir(parents=True,exist_ok=False)
    package=ctl.base.load_object(runner.DATA/'cases.json')
    case=deepcopy(next(row for row in package['cases'] if row['id']=='java_synchronized_iteration'))
    quote='Returns a synchronized (thread-safe) list backed by the specified list.'
    assert quote in case['sources'][0]['text']
    case['goal']='Explain the documented returned list wrapper property using the attached quotation.'
    case['acceptance']=['State the documented list wrapper property.','Support the full statement with its own attached source quote.']
    url=case['sources'][0]['url']
    report=(f'## Research findings\n\n{quote}\nSource: {url}\n\n## Evidence\n\n'
        f'- **C1** (line 3) → S1\n  - Quote: {quote}\n  - Conditions: documented list wrapper\n\n'
        f'- S1: <{url}>; event: `fetch-event-1`; origin: `snapshot`\n')
    artifact=runner.materialize({'artifact':{'text':report,'sha256':runner.digest(report.encode()),'stage':'scripted_bridge_fixture'},'diagnostic_draft':None},directory,1)
    packet={**runner.task_context(case,'reviewer',package['as_of'],artifact=artifact),'phase':'review-initial'}
    public=directory/'public';public.mkdir();ctl.base.save(public/'input.json',packet)
    stages=[]
    def mock(request):
        body=json.loads(request.content)
        data=json.loads(body['messages'][-1]['content'])
        if set(data)=={'pairs','fragment_catalog'}:
            stages.append('isolated_quote_audit')
            assert 'https://' not in body['messages'][-1]['content']
            pairs={row['claim_id']:row for row in data['pairs']}
            response={'checks':[{'fragment_id':row['fragment_id'],'assessment':'supported',
                'quote_excerpt':pairs[row['claim_id']]['attached_quote'][:200],
                'reason':'Scripted smoke: identical literal fact and quote.'} for row in data['fragment_catalog']]}
        else:
            stages.append('full_current_report_judgment')
            assert data['context']['observations'][0]['payload']['data']['text']==report
            response={'summary':'Scripted transport smoke only.','criteria':[
                {'criterion_index':index,'assessment':'supported','rationale':'Scripted complete literal smoke fixture.',
                 'counterevidence':'Scripted fixture contains only the quoted wrapper fact.'} for index in range(2)],
                'issues':[],'human_decisions':[],'clarification_question':None}
        return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps(response)},'finish_reason':'stop'}],
            'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15,'prompt_cache_hit_tokens':0,'prompt_cache_miss_tokens':10}})
    ledger=ctl.TopicLedger(directory/'mock-only-ledger.json',ctl.binding('bridge-smoke','a'*64,image_sha),'review-initial',2)
    client=ctl.base.FixedClient('not-a-real-credential-offline-smoke',ledger,transport=httpx.MockTransport(mock))
    result=ctl.base.run_worker(ctl.base.worker_command(runner.WORKER,public,'candidate'),packet,client,directory)
    final=result['worker_final']
    assert stages==['isolated_quote_audit','full_current_report_judgment']
    assert final['reply']['payload']['verdict']=='pass'
    assert len(ledger._read()['calls'])==2
    ctl.base.save(directory/'smoke-summary.json',{'ok':True,'paid_calls':0,'mock_http_attempts':2,
        'stages':stages,'candidate_sha256':image_sha,'worker_sha256':ctl.base.sha_file(runner.WORKER),
        'scope':'Real isolated image/process bridge with local scripted transport; mechanics only, no accuracy grade.'})
    print(json.dumps({'ok':True,'paid_calls':0,'mock_http_attempts':2,'stages':stages}))


if __name__=='__main__':main()
