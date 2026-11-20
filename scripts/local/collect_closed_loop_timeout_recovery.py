"""Archive and audit timeout continuation once; preserve both earlier reports."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil

import closed_loop_timeout_recovery as run


def digest_text(value):return hashlib.sha256(value.encode('utf-8')).hexdigest()


def main():
    base=run.base;root=run.ROOT;report=run.REPORT;plan=base.load_object(run.INPUTS/'manifest.json')
    outcome=base.load_object(root/'outcome.json');start=base.load_object(root/'start.json')
    errors=[]
    def check(value,label):
        if not value:errors.append(label)
        return bool(value)
    check(base.sha_file(run.INPUTS/'manifest.json')==start['plan_sha256'],'continuation plan drift')
    predecessor=base.load_object(run.ARCHIVE);current=base.load_object(run.LEDGER)
    snapshot=base.load_object(root/'http-ledger-after.json')
    check(current==snapshot,'HTTP ledger changed after completion')
    check(current['binding']==predecessor['binding'] and current['calls'][:5]==predecessor['calls'],'original five calls/binding changed')
    extra=current['calls'][5:]
    check(len(current['calls'])<=10 and len(extra)<=5,'HTTP call cap exceeded')
    check(len(current['calls'])==outcome['http_topic_attempts'],'outcome count mismatch')
    check(base.sha_file(run.ARCHIVE)==plan['original_ledger_sha256'],'failed-run archive ledger changed')
    check(base.sha_file(Path(plan['r2_image_path']))==plan['r2_image_sha256'],'r2 image drift')
    freeze=[]
    for relative,expected in plan['frozen_helpers'].items():
        actual=base.sha_file(run.REPO/relative);freeze.append({'path':relative,'sha256':actual,'matches':check(actual==expected,'frozen helper drift '+relative)})
    check(base.sha_file(run.original.CASES)==plan['source_case_sha256'],'source case changed')
    old_packet=base.load_object(run.INPUTS/'original-failed-revise-input.json')
    new_packet=base.load_object(root/'revise/public/input.json')
    check(new_packet==run.extend_budget(old_packet),'revision input changed beyond time allowance')
    check(base.sha_file(run.INPUTS/'original-failed-revise-input.json')==plan['original_failed_input_sha256'],'frozen failed input changed')
    unknown_usage=unknown_cache=0;tokens=Counter();statuses=Counter();phases=Counter();reasoning_known=0
    for call in extra:
        metadata=call['metadata'];phase=metadata['phase'];phases[phase]+=1;statuses[call['status']]+=1
        check(metadata['generation_parameters']==plan['generation_parameters_unchanged'],'model generation parameters changed')
        check(metadata['execution_image_sha256']==plan['r2_image_sha256'],'call image mismatch')
        check(metadata['continuation_plan_sha256']==start['plan_sha256'],'call plan mismatch')
        for key,value in run.TIMEOUTS.items():check(metadata[key]==value,'call time allowance mismatch')
        usage=call.get('provider_usage') or {};cache=call.get('cache_usage') or {}
        if not usage:unknown_usage+=1
        if cache.get('status')!='known':unknown_cache+=1
        for key in ('prompt_tokens','completion_tokens','total_tokens'):tokens[key]+=usage.get(key,0)
        for key in ('hit_tokens','miss_tokens'):tokens['cache_'+key]+=cache.get(key) or 0
        if type(call.get('reasoning_tokens')) is int:
            reasoning_known+=1;tokens['reported_reasoning_tokens']+=call['reasoning_tokens']
    check(phases['revise']<=3 and phases['review-final']<=2,'continuation phase cap exceeded')
    check(sum(row['metadata']['phase']=='revise' for row in current['calls'])<=4,'logical revision cap exceeded')
    private_exposure=[];packet_rows=[]
    for phase in ('revise','review-final'):
        directory=root/phase
        if not directory.exists():continue
        manifest=base.load_object(directory/'manifest.json');packet=base.load_object(directory/'public/input.json')
        check(base.sha_file(directory/'public/input.json')==manifest['input_sha256'],'phase input hash changed')
        source=base.load_object(run.original.CASES)['cases'][0]['sources']
        actual=[row['payload']['data'] for row in packet['context']['observations'] if row['payload'].get('data',{}).get('tool_name')=='search.fetch']
        check([(row['url'],row['text']) for row in actual]==[(row['url'],row['text']) for row in source],'source receipt changed')
        ids=[base.load_object(path).get('request_id') for path in directory.glob('call-*-result.json')]
        ids=[value for value in ids if value is not None]
        check(len(ids)==len(set(ids)) and set(ids)=={row['request_id'] for row in extra if row['metadata']['phase']==phase},'result/reservation mismatch')
        for path in [directory/'public/input.json',*directory.glob('call-*-request.json')]:
            text=path.read_text(encoding='utf-8')
            if any(marker in text for marker in ('private_evaluator_only','frozen_before_provider_calls','private_eval/')):private_exposure.append(str(path.relative_to(root)))
        packet_rows.append({'phase':phase,'http_attempts':phases[phase],'input_sha256':manifest['input_sha256']})
    check(not private_exposure,'private evaluator marker exposed')
    v1=base.load_object(run.HTTP_ROOT/'version-1/lineage.json');feedback=base.load_object(run.HTTP_ROOT/'actual-feedback.json')
    original_review=base.load_object(run.HTTP_ROOT/'review-initial/final.json')['reply']
    check(feedback['reply']==original_review and feedback['reviewed_sha256']==v1['artifact_ref']['sha256'],'original feedback mismatch')
    messages=[row for row in new_packet['context']['messages'] if row['sender']=='reviewer']
    check(len(messages)==1 and json.loads(messages[0]['content'])==original_review,'actual feedback not replayed exactly')
    lineage=None
    if (root/'version-2-lineage.json').exists():
        lineage=base.load_object(root/'version-2-lineage.json');ref=lineage['artifact_ref'];text=(root/'version-2-research.md').read_text(encoding='utf-8')
        produced=base.load_object(root/'revise/final.json');selected=produced.get('artifact') or produced.get('diagnostic_draft')
        check(text==selected['text'] and digest_text(text)==ref['sha256']==selected['sha256'],'actual revised bytes mismatch')
        check(lineage['previous_sha256']==v1['artifact_ref']['sha256'] and ref['version']==2,'version predecessor mismatch')
        check(Path(lineage['path']).read_bytes()==(root/'version-2-research.md').read_bytes(),'version2 snapshot differs')
        check((run.HTTP_ROOT/'workspace/research.md').read_bytes()==(root/'version-2-research.md').read_bytes(),'same logical current file differs')
        packet=base.load_object(root/'review-final/public/input.json')
        read=next(row['payload']['data'] for row in packet['context']['observations'] if row['payload'].get('data',{}).get('tool_name')=='files.read')
        check(read['artifact_ref']==ref and read['text']==text,'fresh final Reviewer read wrong bytes')
        check(packet['context']['resume_state']=={},'old reviewer state reused')
    protected=[]
    for case in ('python_named_temporary_file','javascript_allsettled'):
        actual=run.original.previous.ROOT/case/'control/topic-ledger.json';archive=run.original.previous.REPORT/'results'/case/'control/topic-ledger.json'
        protected.append({'case_id':case,'unchanged':check(base.sha_file(actual)==base.sha_file(archive),'excluded topic changed '+case),'attempts':len(base.load_object(actual)['calls'])})
    java=base.load_object(run.original.JAVA_LEDGER);java_after=base.load_object(run.original.ROOT/'java-ledger-after.json')
    check(java==java_after and len(java['calls'])==9,'Java changed during HTTP continuation')
    previous=base.load_object(run.original.REPORT/'verification/final-accounting.json')
    combined={key:previous['combined_usage'].get(key,0)+tokens.get(key,0) for key in
        ('prompt_tokens','completion_tokens','total_tokens','cache_hit_tokens','cache_miss_tokens')}
    total=33+len(extra);check(total==outcome['combined_current_request_attempts']<=38,'combined current request cap/count mismatch')
    # Copy only the new continuation once. Both earlier archives stay unchanged.
    target=report/'results';shutil.copytree(root,target,symlinks=False)
    files=[{'path':str(path.relative_to(report)).replace('\\','/'),'sha256':base.sha_file(path),'bytes':path.stat().st_size}
           for path in sorted(target.rglob('*')) if path.is_file()]
    result={'checked_at':datetime.now(timezone.utc).isoformat(),'continuation_attempts':len(extra),'current_request_attempts':total,
        'topic_totals':{'python':10,'java':9,'javascript':9,'http':len(current['calls'])},
        'continuation_statuses':dict(statuses),'continuation_known_usage':dict(tokens),
        'continuation_unknown_usage_calls':unknown_usage,'continuation_unknown_cache_calls':unknown_cache,
        'continuation_reasoning_usage_known_calls':reasoning_known,
        'combined_known_usage':combined,'combined_unknown_charge_timeout_attempts':sum(row['status']=='timeout_unknown_charge' for row in current['calls']),
        'usage_limitation':'Known reported token totals exclude unknown-charge timeout usage; timed-out attempts are counted, never free or refunded.',
        'currency_cost':None,'original_five_entries_and_binding_preserved':current['calls'][:5]==predecessor['calls'] and current['binding']==predecessor['binding'],
        'protected_topics':protected,'java_unchanged_since_r2':java==java_after,'frozen_helper_checks':freeze,
        'phase_checks':packet_rows,'version2_lineage':lineage,'private_marker_exposure':private_exposure,
        'errors':errors,'mock_calls_counted':0,'archived_files':len(files),'quality_grade_inferred':False,
        'collector_sha256':base.sha_file(__file__)}
    base.save(report/'final-accounting.json',result)
    base.save(report/'collected-evidence-manifest.json',{'files':files,'new_actual_http_attempts':len(extra),'combined_actual_http_attempts':total})
    lines=['# Actual timeout continuation of the same HTTP report','',
        'The earlier two unknown-charge timeouts remain counted. Only time allowances changed; this is not a new topic or a reset.',
        '', '## Original report version1','',(run.HTTP_ROOT/'version-1/research.md').read_text(encoding='utf-8'),
        '', '## Actual initial Reviewer feedback','','```json',json.dumps(original_review,ensure_ascii=False,indent=2),'```','']
    if lineage:
        lines += ['## Actual revised report version2','',f"Producer stage: {lineage['stage']}; accepted={lineage['accepted']}; SHA `{lineage['artifact_ref']['sha256']}`.",
            '',(root/'version-2-research.md').read_text(encoding='utf-8'),'','## Actual fresh final Reviewer','','```json',
            json.dumps(base.load_object(root/'review-final/final.json')['reply'],ensure_ascii=False,indent=2),'```','']
    lines += ['## Recorded outcome','','```json',json.dumps(outcome,ensure_ascii=False,indent=2),'```','']
    with (report/'ACTUAL_OUTPUTS.md').open('x',encoding='utf-8') as handle:handle.write('\n'.join(lines))
    print(json.dumps({'attempts':total,'topics':result['topic_totals'],'known_tokens':combined,
        'unknown_charge_timeouts':result['combined_unknown_charge_timeout_attempts'],'errors':errors,'archived_files':len(files)}))
    if errors:raise SystemExit(1)


if __name__=='__main__':main()
