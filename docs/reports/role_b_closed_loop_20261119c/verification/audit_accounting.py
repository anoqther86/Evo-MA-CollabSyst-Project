"""Read retained real-run evidence; write one new final-accounting record only."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

REPO=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(REPO/'scripts/local'))
import closed_loop_run as campaign
import closed_loop_controller as ctl


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_sha(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def main():
    root=campaign.ROOT; report=campaign.REPORT; target=report/'verification/final-accounting.json'
    if not (root/'campaign-summary.json').exists() or not (report/'results/campaign-summary.json').exists():
        raise ValueError('Wait for campaign completion and the one-time collection.')
    issues=[]
    def check(condition,message):
        if not condition:issues.append(message)
        return bool(condition)
    plan=load(campaign.INPUTS/'manifest.json'); summary=load(root/'campaign-summary.json')
    start=load(root/'campaign-start.json'); image=load(report/'candidate-image.json')
    check(sha(campaign.INPUTS/'manifest.json')==start['plan_sha256'],'plan drift')
    check(sha(image['candidate_path'])==image['candidate_sha256']==start['image_sha256'],'candidate image drift')
    frozen=[(campaign.DATA/'cases.json',plan['cases_sha256']),
        (report/'private_eval/rubric.json',plan['rubric_sha256']),
        (report/'private_eval/regression_rubric.json',plan['regression_rubric_sha256']),
        (Path(campaign.__file__),plan['runner_sha256']),(Path(ctl.__file__),plan['controller_sha256']),
        (campaign.WORKER,plan['worker_sha256']),(Path(ctl.base.__file__),plan['transport_sha256'])]
    frozen.extend((REPO/path,expected) for path,expected in plan['shared_and_integrity_sha256'].items())
    freeze_checks=[{'path':str(path.relative_to(REPO)),'sha256':sha(path),'matches':check(sha(path)==expected,'frozen drift: '+str(path))}
                   for path,expected in frozen]
    source_cases={case['id']:case for case in load(campaign.DATA/'cases.json')['cases']}
    case_rows=[]; total=Counter(); total_status=Counter(); total_models=Counter(); lineage=[]
    seen_ids=set(); private_exposure=[]; isolated_audit_inputs=[]; phase_allocations=[]
    for entry in plan['cases']:
        case_id=entry['case_id']; directory=root/case_id; ledger=load(directory/'control/topic-ledger.json')
        calls=ledger['calls']; case=source_cases[case_id]
        check(len(calls)<=10,case_id+': topic cap exceeded')
        check(len(calls)==next(row['http_attempts'] for row in summary['cases'] if row['case_id']==case_id),case_id+': summary mismatch')
        check(sha(directory/'control/topic-ledger.json')==sha(report/'results'/case_id/'control/topic-ledger.json'),case_id+': ledger archive differs')
        phases=[]; public=[]
        for phase in ctl.PHASES:
            phase_dir=directory/phase
            if not phase_dir.exists():continue
            manifest=load(phase_dir/'manifest.json'); packet=load(phase_dir/'public/input.json')
            check(sha(phase_dir/'public/input.json')==manifest['input_sha256'],case_id+'/'+phase+': public input changed')
            phase_calls=[row for row in calls if row['metadata']['phase']==phase]
            check(len(phase_calls)<=manifest['phase_cap'],case_id+'/'+phase+': phase cap exceeded')
            phase_allocations.append({'case_id':case_id,'phase':phase,'before':manifest['actual_topic_attempts_before'],
                'cap':manifest['phase_cap'],'actual_attempts':len(phase_calls)})
            events=packet['context']['observations']
            actual_sources=[row['payload']['data'] for row in events if row['payload'].get('data',{}).get('tool_name')=='search.fetch']
            check([(row['url'],row['text']) for row in actual_sources]==[(row['url'],row['text']) for row in case['sources']],case_id+'/'+phase+': supplied source changed')
            # Specific private evaluator markers, not overlapping public task facts.
            for path in [phase_dir/'public/input.json',*sorted(phase_dir.glob('call-*-request.json'))]:
                text=path.read_text(encoding='utf-8')
                if any(marker in text for marker in ('private_evaluator_only','frozen_before_provider_calls','regression_rubric','private_eval/')):
                    private_exposure.append(str(path.relative_to(root)))
                if path.name.startswith('call-'):
                    request=load(path)
                    try:envelope=json.loads(request['messages'][-1]['content'])
                    except (ValueError,KeyError,TypeError):continue
                    if isinstance(envelope,dict) and set(envelope)=={'pairs','fragment_catalog'}:
                        isolated_audit_inputs.append({'case_id':case_id,'phase':phase,'request':path.name,
                            'no_source_urls':'https://' not in request['messages'][-1]['content']})
                        check('https://' not in request['messages'][-1]['content'],case_id+'/'+phase+': quote-only audit has URL')
            by_id={row['request_id']:row for row in phase_calls}
            archived=[]
            for path in sorted(phase_dir.glob('call-*-result.json')):
                result=load(path); request_id=result.get('request_id')
                if request_id is None:continue  # Local rejected request is not an HTTP attempt.
                check(request_id in by_id,case_id+'/'+phase+': result has unknown reservation')
                archived.append(request_id)
            check(len(archived)==len(set(archived)) and set(archived)==set(by_id),case_id+'/'+phase+': result/reservation mismatch')
            tokens=Counter(); statuses=Counter(); models=Counter(); unknown_usage=unknown_cache=0
            for call in phase_calls:
                check(call['request_id'] not in seen_ids,'duplicate request id');seen_ids.add(call['request_id'])
                check(call['provider']=='deepseek' and call['model']==ctl.base.MODEL,case_id+': provider/model mismatch')
                check(call['metadata']['generation_parameters']==ctl.base.parameters(),case_id+': generation parameters drift')
                statuses[call['status']]+=1;models[call.get('reported_model') or 'unknown']+=1
                usage=call.get('provider_usage') or {};cache=call.get('cache_usage') or {}
                if not all(type(usage.get(key)) is int for key in ('prompt_tokens','completion_tokens','total_tokens')):unknown_usage+=1
                else:
                    for key in ('prompt_tokens','completion_tokens','total_tokens'):tokens[key]+=usage[key]
                    check(usage['prompt_tokens']+usage['completion_tokens']==usage['total_tokens'],case_id+': invalid usage sum')
                if cache.get('status')!='known':unknown_cache+=1
                for key in ('hit_tokens','miss_tokens'):
                    if type(cache.get(key)) is int:tokens['cache_'+key]+=cache[key]
            phases.append({'phase':phase,'http_attempts':len(phase_calls),'statuses':dict(statuses),'reported_models':dict(models),
                'known_tokens':dict(tokens),'unknown_usage_calls':unknown_usage,'unknown_cache_calls':unknown_cache})
            total.update(tokens);total_status.update(statuses);total_models.update(models)
            total['http_attempts']+=len(phase_calls);total['unknown_usage_calls']+=unknown_usage;total['unknown_cache_calls']+=unknown_cache
            public.append(phase)
        prior=None
        for version,producer,review in [(1,'generate','review-initial'),(2,'revise','review-final')]:
            location=directory/f'version-{version}'
            if not location.exists():continue
            item=load(location/'lineage.json'); ref=item['artifact_ref']; raw=(location/'research.md').read_bytes()
            final=load(directory/producer/'final.json');selected=final.get('artifact') or final.get('diagnostic_draft')
            check(hashlib.sha256(raw).hexdigest()==ref['sha256']==selected['sha256'],case_id+': report hash mismatch')
            check(raw==selected['text'].encode('utf-8'),case_id+': producer bytes changed')
            check(ref['version']==version and ref['artifact_id']=='research-brief',case_id+': artifact identity mismatch')
            packet=load(directory/review/'public/input.json')
            read=next(row['payload']['data'] for row in packet['context']['observations'] if row['payload'].get('data',{}).get('tool_name')=='files.read')
            check(read['artifact_ref']==ref and read['text'].encode()==raw,case_id+': review not exact current report')
            if version==2:
                check(item['previous_sha256']==prior['artifact_ref']['sha256'],case_id+': revision predecessor mismatch')
                check((directory/'workspace/research.md').read_bytes()==raw,case_id+': logical current file mismatch')
                check(packet['context']['resume_state']=={},case_id+': old review state reused')
                feedback=load(directory/'actual-feedback.json'); actual_reply=load(directory/'review-initial/final.json')['reply']
                revision_packet=load(directory/'revise/public/input.json')
                messages=[row for row in revision_packet['context']['messages'] if row['sender']=='reviewer']
                check(feedback['reply']==actual_reply and feedback['reply_sha256']==canonical_sha(actual_reply),case_id+': feedback changed')
                check(len(messages)==1 and json.loads(messages[0]['content'])==actual_reply,case_id+': actual feedback not delivered')
                check(feedback['reviewed_sha256']==prior['artifact_ref']['sha256'],case_id+': feedback bound to wrong version')
            lineage.append({'case_id':case_id,'version':version,'sha256':ref['sha256'],'producer_stage':item['stage'],
                'accepted':item['accepted'],'changed_bytes':item['bytes_changed'],'exact_producer_and_fresh_review_read':True})
            prior=item
        if entry.get('historical_regression'):
            historical=entry['historical_regression']
            check(sha(REPO/historical['origin'])==historical['sha256'],case_id+': historical report drift')
        case_rows.append({'case_id':case_id,'http_attempts':len(calls),'phases':phases,'outcome':load(directory/'outcome.json')})
    check(not private_exposure,'private evaluator marker exposed')
    check(total['http_attempts']==summary['http_attempts_total'],'total attempts differs from summary')
    old=load(REPO/'docs/reports/role_b_support_rework_20261119b/verification/final-all-rounds-accounting.json')
    historical_checks=[]
    for item in old['main_and_diagnostic_predecessor_ledgers']:
        current=sha(item['actual_path']); archived=sha(REPO/item['prior_archive'])
        unchanged=check(current==archived==item['sha256'],'old retained ledger changed: '+item['actual_path'])
        historical_checks.append({**item,'current_sha256':current,'unchanged':unchanged})
    result={'observed_at_utc':datetime.now(timezone.utc).isoformat(),'campaign':ctl.CAMPAIGN,
        'actual_http_attempts':total['http_attempts'],'combined_usage':dict(total),'statuses':dict(total_status),
        'reported_models':dict(total_models),'topics':case_rows,'phase_allocations':phase_allocations,
        'artifact_lineage':lineage,'private_evaluator_exposure':private_exposure,
        'isolated_audit_inputs':isolated_audit_inputs,'frozen_file_checks':freeze_checks,
        'known_prior_ledgers':historical_checks,'budget_or_provenance_errors':issues,
        'mock_bridge_calls_in_paid_total':0,'scripted_smoke_accuracy_claim':False,
        'currency_cost':None,'currency_cost_status':'No billed amount reported by provider; numeric token/cache telemetry only.',
        'audit_script_sha256':sha(__file__),'quality_grade_inferred_from_model_verdict':False}
    with target.open('x',encoding='utf-8') as handle:json.dump(result,handle,ensure_ascii=False,indent=2)
    print(json.dumps({'http_attempts':total['http_attempts'],'known_tokens':dict(total),'errors':issues,
        'topics':[{key:row[key] for key in ('case_id','http_attempts')} for row in case_rows]}))
    if issues:raise SystemExit(1)


if __name__=='__main__':main()
