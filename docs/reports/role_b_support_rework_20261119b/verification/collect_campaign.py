"""Post-run exact-byte archive and independent collection; never uses an API."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

REPO=Path(__file__).resolve().parents[4]
REPORT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'scripts/local'))
import support_rework_collect as collector


def sha(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle,'sha256').hexdigest()


def write(path,value):
    with Path(path).open('x',encoding='utf-8') as handle:
        handle.write(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def integrity(root,observed):
    freeze=collector.read_json(REPORT/'verification/prelaunch-freeze-r3.json')
    changed=[name for name,item in freeze['files'].items() if sha(REPO/name)!=item['sha256']]
    start=collector.read_json(root/'campaign-start.json')
    config=collector.read_json(REPORT/'images.json')
    images={'baseline':freeze['baseline_image'],
            'candidate':{'path':config['candidate_path'],'sha256':config['candidate_sha256']}}
    image_checks={arm:{**item,'actual_sha256':sha(item['path']),
        'campaign_binding_matches':start['images'][arm]==item['sha256']} for arm,item in images.items()}
    for check in image_checks.values():
        check['matches']=check['actual_sha256']==check['sha256'] and check['campaign_binding_matches']
    source_manifest=collector.read_json(REPORT/'verification/r2/source_manifest.json')
    source_changed=[row['path'] for row in source_manifest['files'] if sha(REPO/row['path'])!=row['sha256']]
    old=[]
    old_archive=REPO/'docs/reports/role_b_live_comparison_20261119/results'
    old_host=Path('/home/aurora/evocollab-sandbox/reports/role-b-live-comparison-20261119')
    for archive in sorted(old_archive.glob('*/control/topic-ledger.json')):
        host=old_host/archive.relative_to(old_archive)
        old.append({'host':str(host),'prior_archive':str(archive.relative_to(REPO)),
                    'prior_sha256':sha(archive),'actual_sha256':sha(host),'unchanged':sha(host)==sha(archive)})
    prior=collector.read_json(REPO/'docs/reports/role_b_v42_research_recovery/verification/campaign_accounting.json')
    v42=Path('/home/aurora/evocollab-sandbox/role-b-research-recovery-v42-control/research-recovery-v42-pro.json')
    old.append({'host':str(v42),'prior_sha256':prior['final_ledger_sha256'],'actual_sha256':sha(v42),
                'unchanged':sha(v42)==prior['final_ledger_sha256']})
    phase_errors=[]
    allocation=[]
    for row in observed['rows']:
        base=root/row['case_id']/row['arm']
        for phase in collector.PHASES:
            path=base/phase/'manifest.json'
            if not path.exists():
                continue
            manifest=collector.read_json(path)
            original=(REPORT/'inputs-r3'/row['case_id']/'researcher.json' if phase=='researcher'
                      else base/'generated-handoff/reviewer.json')
            if sha(original)!=manifest['input_sha256'] or sha(REPO/'scripts/local/support_rework_worker.py')!=manifest['worker_sha256']:
                phase_errors.append(f"{row['case_id']}/{row['arm']}/{phase}: input/worker mismatch")
            if manifest['binding']['images']!=start['images']:
                phase_errors.append(f"{row['case_id']}/{row['arm']}/{phase}: image binding mismatch")
        item=row.get('review_allocation')
        if item:
            expected=min(2,10-item['actual_topic_reservations_before']-item['reserved_for_later_reviewers'])
            allocation.append({'case_id':row['case_id'],'arm':row['arm'],**item,'matches_policy':item['allocated_review_phase_cap']==expected})
    order=[]
    for ledger in observed['ledgers']:
        path=root/ledger['case_id']/'control/topic-ledger.json'
        if not path.exists():
            continue
        calls=collector.read_json(path)['calls']
        phases=[row['metadata']['phase'] for row in calls]
        first_review=next((index for index,name in enumerate(phases) if name=='review-generated'),len(phases))
        order.append({'case_id':ledger['case_id'],'both_research_before_review':all(name=='review-generated' for name in phases[first_review:])})
    return {'observed_at_utc':datetime.now(timezone.utc).isoformat(),'prelaunch_freeze_mismatches':changed,
        'production_source_mismatches_from_frozen_r2':source_changed,'images':image_checks,
        'phase_input_worker_binding_errors':phase_errors,'allocation':allocation,'phase_order':order,
        'old_ledgers':old,'old_ledgers_unchanged':all(item['unchanged'] for item in old),
        'controller_matches_start':sha(REPO/'scripts/local/support_rework_controller.py')==start['controller_sha256'],
        'runner_matches_start':sha(REPO/'scripts/local/support_rework_run.py')==start['runner_sha256'],
        'worker_matches_start':sha(REPO/'scripts/local/support_rework_worker.py')==start['worker_sha256']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--allow-incomplete',action='store_true')
    args=parser.parse_args()
    root=collector.DEFAULT_ROOT
    complete=(root/'campaign-summary.json').exists()
    if not complete and not args.allow_incomplete:
        print(json.dumps({'ready':False,'reason':'Waiting for campaign-summary or explicit stopped-run collection.'}))
        return
    observed=collector.collect(root)
    checks=integrity(root,observed)
    target=REPORT/'results';target.mkdir(exist_ok=False)
    files=[]
    for path in sorted(root.rglob('*')):
        if path.is_symlink():
            raise ValueError('Do not archive a linked campaign path.')
        if not path.is_file():
            continue
        if path.suffix not in ('.json','.md','.txt') or path.stat().st_size>8*1024*1024:
            raise ValueError('Unexpected or oversized campaign output.')
        raw=path.read_bytes()
        text=raw.decode('utf-8')
        if re.search(r'\bsk-[A-Za-z0-9]{20,}\b',text):
            raise ValueError('Possible credential in archive input; halt rather than alter evidence.')
        relative=path.relative_to(root);destination=target/relative;destination.parent.mkdir(parents=True,exist_ok=True)
        with destination.open('xb') as handle:
            handle.write(raw)
        files.append({'path':str(relative),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),
                      'archive_matches':sha(destination)==sha(path)})
    write(target/'archive-manifest.json',{'complete':complete,'files':files,
        'sanitization':'Controller redacts configured secret before persistence; worker has no credential. Archive key-pattern check passed; original bytes preserved.',
        'api_calls_by_collector':0})
    write(target/'observed.json',observed)
    write(REPORT/'private_eval/assessment-template.json',collector.assessment_template(observed))
    with (REPORT/'ACTUAL_OUTPUTS_PENDING.md').open('x',encoding='utf-8') as handle:
        handle.write(collector.markdown(observed))
    usage={'requests':sum(item['reservations'] for item in observed['ledgers']),
        'by_topic':observed['ledgers'],'reported_tokens':{name:sum(item.get('reported_usage',{}).get(name,0) for item in observed['ledgers'])
            for name in ('prompt_tokens','completion_tokens','total_tokens')},
        'cache_hit_tokens':sum(item.get('known_cache_hit_tokens',0) for item in observed['ledgers']),
        'cache_miss_tokens':sum(item.get('known_cache_miss_tokens',0) for item in observed['ledgers']),
        'unknown_cache_records':sum(item.get('cache_records_unknown',0) for item in observed['ledgers']),
        'currency_cost':None,'currency_cost_status':'not queried; use provider billing for actual currency charge',
        'all_actual_errors_and_reserved_attempts_preserved':True}
    write(REPORT/'verification/final-accounting.json',usage)
    write(REPORT/'verification/postrun-integrity.json',checks)
    print(json.dumps({'collected':len(files),'requests':usage['requests'],'tokens':usage['reported_tokens'],
        'cache_hit_tokens':usage['cache_hit_tokens'],'cache_miss_tokens':usage['cache_miss_tokens'],
        'freeze_mismatches':checks['prelaunch_freeze_mismatches'],'old_ledgers_unchanged':checks['old_ledgers_unchanged']}))


if __name__=='__main__':
    main()
