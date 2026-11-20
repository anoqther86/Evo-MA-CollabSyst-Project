"""Archive completed diagnostics and aggregate actual paid ledgers exactly once."""
from collections import Counter
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import sys

REPO=Path(__file__).resolve().parents[4]
REPORT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'scripts/local'))
import support_rework_supplement as supplement
import support_rework_collect as collector


def write(path,value):
    with path.open('x',encoding='utf-8') as handle:
        handle.write(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def usage(calls):
    return {'requests':len(calls),'statuses':dict(Counter(row.get('status') for row in calls)),
        'reported_tokens':{name:sum((row.get('usage') or {}).get(name,0) for row in calls)
            for name in ('prompt_tokens','completion_tokens','total_tokens')},
        'cache_hit_tokens':sum((row.get('cache_usage') or {}).get('hit_tokens') or 0 for row in calls),
        'cache_miss_tokens':sum((row.get('cache_usage') or {}).get('miss_tokens') or 0 for row in calls),
        'unknown_token_usage_requests':sum(not row.get('usage') for row in calls),
        'unknown_cache_usage_requests':sum((row.get('cache_usage') or {}).get('status')!='known' for row in calls)}


def actual_judgment(final):
    if final.get('reply'):
        return final['reply']
    if final.get('judgment'):
        return final['judgment']
    for event in reversed(final.get('events',[])):
        data=event.get('data') or {}
        if event.get('event')=='researcher_proposal_audit' and isinstance(data.get('judgment'),dict):
            return data['judgment']
    return final.get('stamp') or {'status':final.get('status'),'reason':final.get('reason')}


def main():
    root=supplement.ROOT
    waiting=[mode for mode in supplement.MODES if not (root/mode/'summary.json').exists()]
    if waiting:
        print(json.dumps({'ready':False,'missing_completed_modes':waiting}));return
    freeze=collector.read_json(REPORT/'diagnostics-r3/prelaunch-freeze.json')
    freeze_mismatches=[name for name,item in freeze['files'].items() if supplement.base.sha_file(REPO/name)!=item['sha256']]
    if freeze_mismatches:
        raise ValueError('Diagnostic frozen files changed: '+str(freeze_mismatches))
    old_main=collector.read_json(REPORT/'results/evaluated.json')
    all_calls=[];new_calls=[];topic_rows=[];errors=[]
    for case in sorted(set(supplement.MODES.values())):
        prior_path=supplement.original.ROOT/case/'control/topic-ledger.json'
        previous=collector.read_json(prior_path)
        if supplement.base.sha_file(prior_path)!=supplement.base.sha_file(REPORT/'results'/case/'control/topic-ledger.json'):
            errors.append('Original main ledger changed: '+case)
        extra_path=root/case/'control/ledger.json';extra=collector.read_json(extra_path)
        binding=extra['binding'];calls=extra['calls']
        if (len(previous['calls'])!=binding['original_count']
                or supplement.base.sha_file(prior_path)!=binding['original_ledger_sha256']
                or len(previous['calls'])+len(calls)>10 or len(calls)>binding['supplement_max_calls']):
            errors.append('Combined topic budget or original binding mismatch: '+case)
        counts=Counter(row['metadata']['phase'] for row in calls)
        if any(counts[name]>cap for name,cap in binding['phase_caps'].items()):
            errors.append('Supplement phase cap exceeded: '+case)
        if set(counts)-set(binding['phase_caps']):
            errors.append('Unknown supplemental phase: '+case)
        identities=[row.get('request_id') for row in calls]
        if len(set(identities))!=len(identities):
            errors.append('Duplicate supplemental reservation: '+case)
        result_ids=[]
        for mode in binding['phase_caps']:
            for path in sorted((root/mode/'audit').glob('call-*-result.json')):
                result=collector.read_json(path)
                if result.get('request_id'):
                    result_ids.append(result['request_id'])
        if len(set(result_ids))!=len(result_ids) or set(result_ids)-set(identities):
            errors.append('Diagnostic result/ledger reconciliation failed: '+case)
        all_calls.extend(previous['calls']);all_calls.extend(calls);new_calls.extend(calls)
        topic_rows.append({'case_id':case,'main_requests':len(previous['calls']),
            'new_requests':len(calls),'combined_requests':len(previous['calls'])+len(calls),
            'by_phase':dict(counts),'new_usage':usage(calls),'combined_usage':usage(previous['calls']+calls),
            'original_ledger_sha256':binding['original_ledger_sha256'],
            'supplement_ledger_sha256':supplement.base.sha_file(extra_path),
            'reserved_without_result':len(set(identities)-set(result_ids))})
    destination=REPORT/'diagnostics-r3/results';destination.mkdir(exist_ok=False)
    archived=[]
    for path in sorted(root.rglob('*')):
        if path.is_symlink():raise ValueError('Linked diagnostic output cannot be archived.')
        if not path.is_file():continue
        raw=path.read_bytes()
        if path.suffix not in ('.json','.txt','.md') or len(raw)>8*1024*1024:
            raise ValueError('Unexpected diagnostic output file.')
        if re.search(rb'\bsk-[A-Za-z0-9]{20,}\b',raw):
            raise ValueError('Possible credential; preserve evidence and halt archive.')
        relative=path.relative_to(root);target=destination/relative;target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as handle:handle.write(raw)
        archived.append({'path':str(relative),'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
    records=[]
    for mode,case in supplement.MODES.items():
        _,manifest,packet=supplement.verify(mode)
        final_path=root/mode/'audit/final.json';final=collector.read_json(final_path)
        original=next(row for row in old_main['rows'] if row['case_id']==case and row['arm']=='candidate')
        if final['report_sha256']!=original['report']['sha256']:
            errors.append('Diagnostic changed report bytes: '+mode)
        records.append({'mode':mode,'case_id':case,'report_sha256':final['report_sha256'],
            'original_report_stage':original['report']['state'],
            'original_report_truth':original['independent_assessment']['report_truth'],
            'final_sha256':supplement.base.sha_file(final_path),'final':final,
            'actual_new_call_summary':collector.read_json(root/mode/'summary.json'),
            'recorded_first_result_replayed':mode=='w3c-review-replay','report_regenerated':False})
    old_integrity=collector.read_json(REPORT/'verification/postrun-integrity.json')
    old_checks=[{'path':item['host'],'unchanged':supplement.base.sha_file(item['host'])==item['prior_sha256']}
                for item in old_integrity['old_ledgers']]
    accounting={'observed_at_utc':datetime.now(timezone.utc).isoformat(),'main_requests':22,
        'new_diagnostic_usage':usage(new_calls),'combined_usage':usage(all_calls),'topics':topic_rows,
        'budget_errors':errors,'diagnostic_freeze_mismatches':freeze_mismatches,
        'historical_ledgers':old_checks,'all_historical_ledgers_unchanged':all(item['unchanged'] for item in old_checks),
        'currency_cost':None,'currency_cost_status':'not queried; provider billing is authoritative',
        'replayed_old_response_counted_as_new_http':False,'main_comparison_replaced':False}
    write(destination/'archive-manifest.json',{'files':archived,'api_calls_by_collector':0})
    write(destination/'observed.json',{'post_hoc_diagnostics_only':True,'records':records})
    write(REPORT/'verification/combined-accounting.json',accounting)
    # Exact judgments/feedback; independent notes are rendered separately after review.
    lines=['# 补充诊断的实际输出','','以下使用主对照已经生成的原报告；原报告字节和主对照结果均保留。',
        'Java 为新 critic 审核；W3C 回放旧首轮回答后调用新版 Reviewer 返工；Python 分别进行新 critic 审核和独立的新 Reviewer 审阅。',
        '这些是事后诊断，不是重新生成报告或完整流程重跑。','']
    for row in records:
        final=row['final'];summary=row['actual_new_call_summary']
        lines.extend([f"## {row['mode']}",'',f"原报告 SHA256：`{row['report_sha256']}`",'',
            f"原报告阶段：{row['original_report_stage']}；原独立真值：{row['original_report_truth']}。",'',
            f"本阶段新增请求：{summary['new_http_reservations_for_phase']}；报告重新生成：否；旧回答免费回放：{'是' if row['recorded_first_result_replayed'] else '否'}。",'',
            collector.fenced(json.dumps(actual_judgment(final),ensure_ascii=False,indent=2)),''])
    lines.extend(['## 用量','',f"主对照 22 次 + 补充 {len(new_calls)} 次 = {len(all_calls)} 次实际请求。",'',
        '| 题目 | 主对照 | 补充 | 合计 |','|---|---:|---:|---:|',
        *[f"| {row['case_id']} | {row['main_requests']} | {row['new_requests']} | {row['combined_requests']} |" for row in topic_rows],
        '', '所有实际失败和未确定收费的保留请求均计入；W3C 的旧回答回放不计入新增 HTTP。',''])
    with (REPORT/'DIAGNOSTIC_OUTPUTS.md').open('x',encoding='utf-8') as handle:handle.write('\n'.join(lines))
    print(json.dumps({'archived_files':len(archived),'new_calls':len(new_calls),'combined_calls':len(all_calls),
        'by_topic':[{k:row[k] for k in ('case_id','combined_requests')} for row in topic_rows],
        'errors':errors,'combined_usage':accounting['combined_usage']},ensure_ascii=False))


if __name__=='__main__':main()
