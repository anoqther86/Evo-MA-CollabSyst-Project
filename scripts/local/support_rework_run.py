"""Frozen source-conditioned generated-report handoff, at most 10 HTTP/topic."""
from copy import deepcopy
from datetime import datetime,timezone
from html.parser import HTMLParser
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import support_rework_controller as controller
from evo_ma.contracts import AgentContext, ArtifactRef, Observation, TaskInput, ToolResult

REPO=Path(__file__).resolve().parents[2]
REPORT=REPO/'docs/reports/role_b_support_rework_20261119b'
DATA=REPO/'fixtures/dev_eval/role_b_support_rework_20261119b/public'
ROOT=Path('/home/aurora/evocollab-sandbox/reports/role-b-support-rework-20261119b')
INPUTS=REPORT/'inputs-r3'
ALLOCATION_POLICY={
    'name':'research_both_then_review_pool_v1', 'topic_http_cap':10,
    'per_arm_max':6, 'researcher_phase_cap':4, 'reviewer_phase_cap':2,
    'order':'Complete both Researcher phases in predeclared arm_order, then review in the same order.',
    'review_cap':'Before each Reviewer phase: min(2, 10 - actual topic reservations - count of later arms with report bytes).',
    'no_artifact':'Skip Reviewer for this arm, never replace with a control report or rerun Researcher.',
    'unused_review_quota':'May fund a later Reviewer up to 2; no earlier phase is resumed or resubmitted.',
    'interpretation':'Effective arm totals may differ. Publish caps/costs and separate budget-censored outcomes from quality errors.'}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def receipt(number,data):
    request,event=f'fetch-request-{number}',f'fetch-event-{number}'
    result=ToolResult(request_id=request,ok=True,data=data)
    return Observation(request_id=request,type='tool',status='ok',payload=result.model_dump(mode='json'),evidence_event_ids=[event])


def public_task(case,role,inputs=None):
    goal=case['goal']
    if role=='researcher':
        goal+='\n根据提供的完整官方来源快照，直接用 files.write 写 research.md。可使用至多六条原子声明，不要为了减少条数而合并独立事实；每条陈述使用最短但足以完整支持它的连续原文（最多600字符），并与正确来源页面对应。只交付研究说明，不声称实现或执行测试。'
    else:
        goal='独立审核当前研究简报及其证据附录是否满足下列任务。检查每条声明与它实际附带的引文、来源页面是否对应；原文在整页别处出现不能替代该声明附带的证据。总结和具体返工意见用中文，保留准确英文引文。\n'+goal
    return TaskInput(run_id='generated-source-review',task_id='task-1',scope_id='group:generated-source-review',
        assigned_agent=role,task_kind='work' if role=='researcher' else 'review',goal=goal,
        acceptance=case['acceptance'],inputs=inputs or [])


def source_context(case):
    observations=[]
    for number,source in enumerate(case['sources'],1):
        if source.get('partial') is not False:
            raise ValueError('Complete actual source snapshots required.')
        data={k:deepcopy(source[k]) for k in ('url','text','title','status','source_origin','retrieved_at',
            'published_at','updated_at','date_metadata_verified','partial') if k in source}
        data.update(tool_name='search.fetch',source_id=f'source-{number}')
        observations.append(receipt(number,data))
    return AgentContext(observations=observations)


def researcher_input(case,as_of):
    return {'task':public_task(case,'researcher').model_dump(mode='json'),
            'context':source_context(case).model_dump(mode='json'),'as_of':as_of}


def reviewer_input(case,as_of,researcher_final,directory):
    """Exact producer bytes become a fresh read artifact; no gold/control text."""
    selected=researcher_final.get('artifact') or researcher_final.get('diagnostic_draft')
    if selected is None:
        return None, {'review_available':False,'reason':'Researcher produced no inspectable report bytes.'}
    text=selected.get('text')
    if not isinstance(text,str) or not text.strip() or digest(text.encode()) != selected.get('sha256'):
        raise ValueError('Producer artifact bytes/hash mismatch.')
    directory.mkdir(parents=True,exist_ok=False)
    path=directory/'report.md'
    with path.open('x',encoding='utf-8') as handle:
        handle.write(text)
    raw=path.read_bytes()
    ref=ArtifactRef(artifact_id='brief',version=1,sha256=digest(raw),media_type='text/markdown')
    result=ToolResult(request_id='read-request-1',ok=True,data={'tool_name':'files.read','path':'report.md',
        'artifact_ref':ref.model_dump(mode='json'),'text':raw.decode('utf-8')})
    read=Observation(request_id=result.request_id,type='tool',status='ok',payload=result.model_dump(mode='json'),evidence_event_ids=['read-event-1'])
    context=source_context(case)
    context.observations.insert(0,read)
    packet={'task':public_task(case,'reviewer',[ref]).model_dump(mode='json'),
            'context':context.model_dump(mode='json'),'as_of':as_of}
    lineage={'review_available':True,'artifact_sha256':ref.sha256,'producer_stage':selected['stage'],
        'producer_accepted':researcher_final.get('artifact') is not None,'transformation':'none; exact UTF-8 bytes',
        'is_control_report':False,'read_receipt_sha256':digest(raw)}
    return packet,lineage


def reject_provider_configuration_failure(directory):
    """Authentication/model/rate configuration failures must not repeat blindly."""
    for path in directory.glob('call-*-result.json'):
        error=controller.load_object(path).get('result',{}).get('error') or {}
        if any(f'status {status}' in error.get('message','') for status in (400,401,403,404,429)):
            raise RuntimeError('Provider configuration/auth/rate error; stop before further calls.')


def review_phase_cap(total_used,later_available):
    if (type(total_used) is not int or not 0<=total_used<=10
            or type(later_available) is not int or not 0<=later_available<=1):
        raise ValueError('Invalid pooled review allocation counts.')
    cap=min(2,10-total_used-later_available)
    if cap<1:
        raise ValueError('Reserved Reviewer capacity is unavailable.')
    return cap


def prepare():
    cases=controller.load_object(DATA/'cases.json')
    root=INPUTS
    root.mkdir(parents=True,exist_ok=False)
    manifest={'campaign':controller.CAMPAIGN,'as_of':cases['as_of'],'cases_sha256':controller.sha_file(DATA/'cases.json'),
        'max_calls_per_topic':10,'max_calls_per_arm':6,'researcher_cap':4,'reviewer_cap':2,
        'allocation_policy':ALLOCATION_POLICY,
        'draft_handoff':'Rejected diagnostic draft is reviewed if no accepted artifact; never label it delivered.',
        'cases':[]}
    for index,case in enumerate(cases['cases']):
        target=root/case['id'];target.mkdir()
        packet=researcher_input(case,cases['as_of'])
        controller.save(target/'researcher.json',packet)
        topic={'case_id':case['id'],'public_case_sha256':digest(json.dumps(case,ensure_ascii=False,sort_keys=True).encode()),
               'researcher_input_sha256':controller.sha_file(target/'researcher.json')}
        controller.save(target/'topic.json',topic)
        manifest['cases'].append({'case_id':case['id'],'arm_order':['baseline','candidate'] if index%2==0 else ['candidate','baseline'],
                                 'topic_sha256':controller.sha_file(target/'topic.json')})
    controller.save(root/'manifest.json',manifest)
    print(json.dumps({'prepared':len(cases['cases']),'paid_calls':0}))


def run(images):
    controller.configure_images(images)
    plan=controller.load_object(INPUTS/'manifest.json')
    cases=controller.load_object(DATA/'cases.json')
    if controller.sha_file(DATA/'cases.json') != plan['cases_sha256']:
        raise ValueError('Frozen source/topic inputs changed.')
    case_map={case['id']:case for case in cases['cases']}
    ROOT.mkdir(parents=True,exist_ok=False)
    controller.save(ROOT/'campaign-start.json',{'started_at':datetime.now(timezone.utc).isoformat(),
        'plan':plan,'images':{arm:sha for arm,(_,sha) in controller.IMAGES.items()},
        'runner_sha256':controller.sha_file(__file__),'controller_sha256':controller.sha_file(controller.__file__),
        'worker_sha256':controller.sha_file(Path(__file__).with_name('support_rework_worker.py'))})
    for item in plan['cases']:
        case_id=item['case_id'];topic=INPUTS/case_id/'topic.json'
        if controller.sha_file(topic) != item['topic_sha256']:
            raise ValueError('Frozen topic changed.')
        available={}
        for arm in item['arm_order']:
            common=['--topic',str(topic),'--images',str(images),'--arm',arm,'--run-root',str(ROOT)]
            print(f'START {case_id} {arm} researcher cap=4',flush=True)
            if controller.main([*common,'--input',str(topic.parent/'researcher.json'),'--phase','researcher','--phase-limit','4']):
                raise RuntimeError('Researcher transport/controller failure; no blind retry.')
            directory=ROOT/case_id/arm
            reject_provider_configuration_failure(directory/'researcher')
            final=controller.load_object(directory/'researcher/final.json')
            packet,lineage=reviewer_input(case_map[case_id],cases['as_of'],final,directory/'generated-handoff')
            controller.save(directory/'lineage.json',lineage)
            if packet is None:
                continue
            controller.save(directory/'generated-handoff/reviewer.json',packet)
            available[arm]=directory
        # Complete both authors first. Allocate by actual charged reservations,
        # never by expected quality, critic verdict or preferred agent version.
        review_order=[arm for arm in item['arm_order'] if arm in available]
        for index,arm in enumerate(review_order):
            directory=available[arm]
            calls=controller.load_object(ROOT/case_id/'control/topic-ledger.json')['calls']
            later=len(review_order)-index-1
            cap=review_phase_cap(len(calls),later)
            controller.save(directory/'review-allocation.json',{
                'policy':ALLOCATION_POLICY['name'],'actual_topic_reservations_before':len(calls),
                'later_arms_with_report':review_order[index+1:],'reserved_for_later_reviewers':later,
                'allocated_review_phase_cap':cap,'no_prior_phase_rerun':True})
            common=['--topic',str(topic),'--images',str(images),'--arm',arm,'--run-root',str(ROOT)]
            print(f'START {case_id} {arm} review-generated cap={cap}',flush=True)
            if controller.main([*common,'--input',str(directory/'generated-handoff/reviewer.json'),
                                '--phase','review-generated','--phase-limit',str(cap)]):
                raise RuntimeError('Reviewer transport/controller failure; no blind retry.')
            reject_provider_configuration_failure(directory/'review-generated')
    rows=[]
    for item in plan['cases']:
        calls=controller.load_object(ROOT/item['case_id']/'control/topic-ledger.json')['calls']
        rows.append({'case_id':item['case_id'],'http_attempts':len(calls),
                     'by_arm':{arm:sum(row['metadata']['agent_version']==arm for row in calls) for arm in controller.ARMS}})
    controller.save(ROOT/'campaign-summary.json',{'cases':rows,'http_attempts_total':sum(row['http_attempts'] for row in rows)})
    print(json.dumps(rows),flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--prepare',action='store_true');parser.add_argument('--images',type=Path)
    args=parser.parse_args()
    if args.prepare:
        prepare()
    elif args.images is not None:
        run(args.images)
    else:
        parser.error('--images is required for a live run')


if __name__=='__main__':
    main()
