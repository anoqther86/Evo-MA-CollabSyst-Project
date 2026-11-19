"""Independent retained-evidence audit; no provider access or frozen-file edits."""
import hashlib
import json
from pathlib import Path
import sys

REPO=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(REPO/'scripts/local'))
import closed_loop_supplement_run as run


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def content_sha(text):return hashlib.sha256(text.encode('utf-8')).hexdigest()


def main():
    root,report=run.ROOT,run.REPORT;plan=load(run.INPUTS/'manifest.json')
    summary=load(root/'campaign-summary.json');archive=load(report/'collected-evidence-manifest.json')
    start=load(root/'campaign-start.json');image=load(report/'candidate-image.json');issues=[]
    def check(condition,label):
        if not condition:issues.append(label)
        return bool(condition)
    checks=[{'path':path,'sha256':sha(REPO/path),'matches':check(sha(REPO/path)==expected,'frozen drift '+path)}
            for path,expected in plan['bounded_files'].items()]
    for path,expected in [(run.CASES,plan['cases_sha256']),
        (report/'private_eval/rubric.json',plan['rubric_sha256']),
        (report/'private_eval/freeze.neutral.json',plan['neutral_question_amendment_sha256']),
        (run.DATA/'raw/mdn_cache_control.html',plan['source_raw_sha256'])]:
        checks.append({'path':str(path.relative_to(REPO)),'sha256':sha(path),'matches':check(sha(path)==expected,'frozen source/rubric drift')})
    check(sha(run.INPUTS/'manifest.json')==start['plan_sha256'],'plan drift')
    check(sha(image['candidate_path'])==image['candidate_sha256']==start['execution_image_sha256'],'image drift')
    for row in archive['files']:check(sha(report/row['path'])==row['sha256'],'archived file drift '+row['path'])
    original=load(run.JAVA_ARCHIVE);current=load(run.JAVA_LEDGER)
    check(current['binding']==original['binding'] and current['calls'][:7]==original['calls'],'original Java prefix/binding drift')
    check(sha(run.JAVA_ARCHIVE)==plan['java_original_ledger_sha256'],'original Java archive drift')
    check(load(run.JAVA_LEDGER)==load(root/'java-ledger-after.json'),'Java posthoc snapshot JSON drift')
    java_packet=load(root/'java-posthoc-r2/public/input.json');java_frozen=load(run.INPUTS/'java-review.json')
    check({key:value for key,value in java_packet.items() if key!='phase'}==java_frozen,'Java task/source/report not identical')
    extra=current['calls'][7:]
    check(len(current['calls'])<=10 and len(extra)<=2,'Java cap exceeded')
    for call in extra:
        check(call['metadata']['generation_parameters']==plan['java_generation_parameters'],'Java parameters changed')
        check(call['metadata']['execution_image_sha256']==image['candidate_sha256'],'Java executed image unbound')
        check(call['metadata']['supplement_plan_sha256']==start['plan_sha256'],'Java supplement unbound')
    http_dir=root/'http_response_cache_directives';http=load(http_dir/'control/topic-ledger.json')
    check(len(http['calls'])<=10,'HTTP cap exceeded')
    check(http['binding']['candidate_sha256']==image['candidate_sha256'],'HTTP image unbound')
    for call in http['calls']:check(call['metadata']['generation_parameters']==plan['http_generation_parameters'],'HTTP parameters changed')
    public_issues=[];packets=[];case=load(run.CASES)['cases'][0]
    for directory in [root/'java-posthoc-r2',*[http_dir/phase for phase in run.ctl.PHASES[:4] if (http_dir/phase).exists()]]:
        manifest=load(directory/'manifest.json');packet=load(directory/'public/input.json')
        check(sha(directory/'public/input.json')==manifest['input_sha256'],'phase input drift '+directory.name)
        check(manifest['execution_image_sha256']==image['candidate_sha256'],'phase image drift '+directory.name)
        phase_calls=extra if directory.name=='java-posthoc-r2' else [row for row in http['calls'] if row['metadata']['phase']==directory.name]
        check(len(phase_calls)<=manifest['phase_cap'],'phase cap exceeded '+directory.name)
        result_ids=[load(path).get('request_id') for path in directory.glob('call-*-result.json')]
        result_ids=[value for value in result_ids if value is not None]
        check(len(result_ids)==len(set(result_ids)) and set(result_ids)=={row['request_id'] for row in phase_calls},'result/ledger mismatch '+directory.name)
        for path in [directory/'public/input.json',*directory.glob('call-*-request.json')]:
            text=path.read_text(encoding='utf-8')
            if any(marker in text for marker in ['private_evaluator_only','frozen_before_provider_calls','private_eval/']):public_issues.append(str(path.relative_to(root)))
        if directory.name!='java-posthoc-r2':
            sources=[row['payload']['data'] for row in packet['context']['observations'] if row['payload'].get('data',{}).get('tool_name')=='search.fetch']
            check([(row['url'],row['text']) for row in sources]==[(row['url'],row['text']) for row in case['sources']],'HTTP source changed '+directory.name)
        packets.append({'phase':directory.name,'actual_http':len(phase_calls),'public_input_sha256':manifest['input_sha256']})
    lineage=[];old_ref=None
    for version,producer,review in [(1,'generate','review-initial'),(2,'revise','review-final')]:
        path=http_dir/f'version-{version}/research.md'
        if not path.exists():continue
        info=load(path.parent/'lineage.json');ref=info['artifact_ref'];text=path.read_text(encoding='utf-8')
        final=load(http_dir/producer/'final.json');selected=final.get('artifact') or final.get('diagnostic_draft')
        check(content_sha(text)==ref['sha256']==selected['sha256'] and text==selected['text'],'actual HTTP producer bytes changed')
        packet=load(http_dir/review/'public/input.json')
        read=next(row['payload']['data'] for row in packet['context']['observations'] if row['payload'].get('data',{}).get('tool_name')=='files.read')
        check(read['artifact_ref']==ref and read['text']==text,'HTTP fresh review reads wrong bytes/version')
        humans=[row for row in packet['context']['messages'] if row['sender']=='human']
        check(len(humans)==1 and humans[0]['content']==case['simulated_human_amendment']['content'],'HTTP simulated amendment absent/different')
        if version==2:
            feedback=load(http_dir/'actual-feedback.json');first=load(http_dir/'review-initial/final.json')['reply']
            revision=load(http_dir/'revise/public/input.json');messages=[row for row in revision['context']['messages'] if row['sender']=='reviewer']
            check(feedback['reply']==first and feedback['reply_sha256']==run.previous.feedback_record({'reply':first},{'artifact_ref':old_ref})['reply_sha256'],'HTTP feedback altered')
            check(len(messages)==1 and json.loads(messages[0]['content'])==first,'HTTP actual feedback not delivered')
            check(info['previous_sha256']==old_ref['sha256'] and ref['version']==2,'HTTP version predecessor wrong')
            check(packet['context']['resume_state']=={},'HTTP stale review state reused')
        lineage.append({'version':version,'sha256':ref['sha256'],'stage':info['stage'],'accepted':info['accepted'],'bytes_changed':info['bytes_changed']})
        old_ref=ref
    check(not public_issues,'private evaluator marker exposed')
    total=26+len(extra)+len(http['calls'])
    check(total==summary['combined_current_request_attempts']<=38,'combined cap/count mismatch')
    output={'frozen_checks':checks,'candidate_sha256':image['candidate_sha256'],'archived_files_checked':len(archive['files']),
        'original_java_prefix_and_binding_unchanged':current['binding']==original['binding'] and current['calls'][:7]==original['calls'],
        'current_request_actual_http_attempts':total,'java_topic_attempts':len(current['calls']),'http_topic_attempts':len(http['calls']),
        'phase_request_result_checks':packets,'actual_report_lineage':lineage,'private_marker_exposure':public_issues,
        'errors':issues,'audit_script_sha256':sha(__file__),'mock_calls_counted_as_paid':0,'quality_grade_inferred':False}
    with (report/'verification/final-integrity.json').open('x',encoding='utf-8') as handle:json.dump(output,handle,ensure_ascii=False,indent=2)
    print(json.dumps({'actual_http_total':total,'archive_files':len(archive['files']),'errors':issues}))
    if issues:raise SystemExit(1)


if __name__=='__main__':main()
