"""Archive final replay results; preserve all earlier comparison/diagnostic files."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import sys

REPO=Path(__file__).resolve().parents[4]
REPORT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'scripts/local'))
import support_rework_binding_followup as followup
import support_rework_collect as collector
from collect_diagnostics import usage


def write(path,value):
    with path.open('x',encoding='utf-8') as handle:handle.write(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def main():
    root=followup.ROOT
    waiting=[mode for mode in followup.MODES if not (root/mode/'summary.json').exists()]
    if waiting:print(json.dumps({'ready':False,'waiting':waiting}));return
    freeze=collector.read_json(followup.REPORT/'prelaunch-freeze.json')
    mismatches=[name for name,item in freeze['files'].items() if followup.base.sha_file(REPO/name)!=item['sha256']]
    if mismatches:raise ValueError('Final replay freeze changed: '+str(mismatches))
    before=collector.read_json(REPORT/'verification/combined-accounting.json')
    old_main=collector.read_json(REPORT/'results/evaluated.json')
    rows=[];new_calls=[];errors=[]
    for mode,rule in followup.MODES.items():
        _,manifest,packet=followup.verify(mode)
        ledger=followup.FinalLedger(root/mode/'control/ledger.json',manifest['binding'])
        prior=ledger.verify_predecessors();calls=ledger._read()['calls'];new_calls.extend(calls)
        if prior+len(calls)>10 or len(calls)>manifest['binding']['new_max_calls']:
            errors.append('Final topic ceiling exceeded: '+mode)
        identities=[item['request_id'] for item in calls]
        result_ids=[collector.read_json(path).get('request_id') for path in (root/mode/'review').glob('call-*-result.json')]
        result_ids=[value for value in result_ids if value is not None]
        if len(set(identities))!=len(identities) or len(set(result_ids))!=len(result_ids) or set(result_ids)-set(identities):
            errors.append('Final reservation/result reconciliation failed: '+mode)
        final_path=root/mode/'review/final.json';final=collector.read_json(final_path)
        raw_results=[collector.read_json(path) for path in sorted((root/mode/'review').glob('call-*-result.json'))]
        source=next(row for row in old_main['rows'] if row['case_id']==rule['case'] and row['arm']=='candidate')
        if final['report_sha256']!=source['report']['sha256'] or final['original_model_results_replayed_without_http']!=1:
            errors.append('Actual report/replay identity differs: '+mode)
        rows.append({'mode':mode,'case_id':rule['case'],'prior_actual_calls':prior,
            'new_actual_calls':len(calls),'combined_topic_calls':prior+len(calls),'new_usage':usage(calls),
            'report_sha256':source['report']['sha256'],'original_report_truth':source['independent_assessment']['report_truth'],
            'final_sha256':followup.base.sha_file(final_path),'final':final,
            'raw_new_results':raw_results,
            'new_final_verdict':(final.get('reply') or {}).get('payload',{}).get('verdict'),
            'free_replay_source_sha256':final['prior_result_sha256'],'predecessor_ledgers_unchanged':True,
            'reserved_without_result':len(set(identities)-set(result_ids))})
    target=followup.REPORT/'results';target.mkdir(exist_ok=False);archived=[]
    for path in sorted(root.rglob('*')):
        if path.is_symlink():raise ValueError('Linked final replay result.')
        if not path.is_file():continue
        raw=path.read_bytes()
        if path.suffix not in ('.json','.txt','.md') or len(raw)>8*1024*1024:
            raise ValueError('Unexpected final result file.')
        if re.search(rb'\bsk-[A-Za-z0-9]{20,}\b',raw):raise ValueError('Possible credential in final result.')
        relative=path.relative_to(root);destination=target/relative;destination.parent.mkdir(parents=True,exist_ok=True)
        with destination.open('xb') as handle:handle.write(raw)
        archived.append({'path':str(relative),'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
    write(target/'archive-manifest.json',{'files':archived,'api_calls_by_collector':0})
    write(target/'observed.json',{'post_hoc_final_binding_diagnostics_only':True,'rows':rows})
    extra=usage(new_calls);old=before['combined_usage']
    totals={'requests':old['requests']+extra['requests'],
        'reported_tokens':{name:old['reported_tokens'][name]+extra['reported_tokens'][name]
            for name in ('prompt_tokens','completion_tokens','total_tokens')},
        'cache_hit_tokens':old['cache_hit_tokens']+extra['cache_hit_tokens'],
        'cache_miss_tokens':old['cache_miss_tokens']+extra['cache_miss_tokens'],
        'unknown_token_usage_requests':old['unknown_token_usage_requests']+extra['unknown_token_usage_requests'],
        'unknown_cache_usage_requests':old['unknown_cache_usage_requests']+extra['unknown_cache_usage_requests']}
    topics=[]
    for original in before['topics']:
        new=next((row for row in rows if row['case_id']==original['case_id']),None)
        total=original['combined_requests']+(new['new_actual_calls'] if new else 0)
        if total>10:errors.append('Aggregate topic ceiling exceeded: '+original['case_id'])
        topics.append({'case_id':original['case_id'],'main_requests':original['main_requests'],
            'earlier_diagnostic_requests':original['new_requests'],'final_requests':new['new_actual_calls'] if new else 0,
            'total_requests':total})
    historical=collector.read_json(REPORT/'verification/postrun-integrity.json')['old_ledgers']
    predecessor_checks=[]
    for phase_root,archive_root in ((followup.main_run.ROOT,REPORT/'results'),
            (followup.previous.ROOT,followup.previous.REPORT/'results')):
        for archive in sorted(archive_root.glob('*/control/*ledger.json')):
            actual=phase_root/archive.relative_to(archive_root)
            predecessor_checks.append({'actual_path':str(actual),'prior_archive':str(archive.relative_to(REPO)),
                'sha256':followup.base.sha_file(actual),'unchanged':followup.base.sha_file(actual)==followup.base.sha_file(archive)})
    image_checks=[]
    for item in collector.read_json(REPORT/'verification/postrun-integrity.json')['images'].values():
        image_checks.append({'path':item['path'],'expected_sha256':item['sha256'],
            'actual_sha256':followup.base.sha_file(item['path'])})
    for path in (followup.previous.REPORT/'java-audit/manifest.json',followup.REPORT/'w3c/manifest.json'):
        manifest=collector.read_json(path)
        image_checks.append({'path':manifest['image_path'],'expected_sha256':manifest['binding']['image_sha256'],
            'actual_sha256':followup.base.sha_file(manifest['image_path'])})
    if not all(item['unchanged'] for item in predecessor_checks):errors.append('A predecessor ledger changed.')
    if not all(item['actual_sha256']==item['expected_sha256'] for item in image_checks):errors.append('A paid-run image changed.')
    accounting={'observed_at_utc':datetime.now(timezone.utc).isoformat(),'main_requests':22,
        'earlier_diagnostic_requests':5,'final_diagnostic_usage':extra,'combined_usage':totals,'topics':topics,
        'budget_or_provenance_errors':errors,'final_freeze_mismatches':mismatches,
        'historical_ledgers_unchanged':all(followup.base.sha_file(item['host'])==item['prior_sha256'] for item in historical),
        'main_and_diagnostic_predecessor_ledgers':predecessor_checks,'images_used_by_paid_runs':image_checks,
        'replayed_responses_counted_as_new_http':False,'currency_cost':None,'currency_cost_status':'not queried'}
    write(REPORT/'verification/final-all-rounds-accounting.json',accounting)
    lines=['# 引用绑定修复：最后一轮实际输出','',
        '这一轮回放上一轮真实模型回答，再运行新版 Reviewer 的修复分支。原始研究报告和所有前序结果均保留；没有重新生成报告。',
        '回放不发生 HTTP，也不算新增调用。以下是该轮实际返回的最终回复。','']
    for row in rows:
        lines.extend([f"## {row['case_id']}",'',f"原报告 SHA256：`{row['report_sha256']}`",'',
            f"原独立评估：{row['original_report_truth']}；最新最终结论：{row['new_final_verdict']}；本轮新增请求：{row['new_actual_calls']}。",'',
            '### 新增 API 的实际原始回答',''])
        for result in row['raw_new_results']:
            lines.extend([collector.fenced(json.dumps(result.get('result',{}).get('content') or result.get('result',{}).get('error'),
                ensure_ascii=False,indent=2)),''])
        lines.extend(['### 实际最终回复','',collector.fenced(json.dumps(row['final']['reply'],ensure_ascii=False,indent=2)),''])
    lines.extend(['## 全轮次用量','',f"主对照22次 + 前次补充5次 + 最后一轮{extra['requests']}次 = {totals['requests']}次实际请求。",'',
        '| 题目 | 主对照 | 前次补充 | 最后修复 | 合计 |','|---|---:|---:|---:|---:|',
        *[f"| {row['case_id']} | {row['main_requests']} | {row['earlier_diagnostic_requests']} | {row['final_requests']} | {row['total_requests']} |" for row in topics],
        '', '新增调用均受不可重置的前序账本哈希及每题10次总上限约束。',''])
    with (REPORT/'FINAL_BINDING_OUTPUTS.md').open('x',encoding='utf-8') as handle:handle.write('\n'.join(lines))
    print(json.dumps({'new_calls':extra['requests'],'combined_usage':totals,'topics':topics,'errors':errors},ensure_ascii=False))


if __name__=='__main__':main()
