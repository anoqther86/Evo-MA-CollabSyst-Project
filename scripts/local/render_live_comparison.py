"""Render actual Chinese answers and decisions, preserving draft status."""
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REPORT = REPO/'docs/reports/role_b_live_comparison_20261119'


def main():
    rows = json.loads((REPORT/'results/observed.json').read_text(encoding='utf-8'))
    cases = json.loads((REPO/'fixtures/dev_eval/role_b_live_comparison_20261119/public/cases.full.json').read_text(encoding='utf-8'))
    index = {(row['case_id'],row['arm'],row['phase']):row for row in rows}
    lines = ['# 真实 API 回答与审阅记录', '',
        '2026-11-19；DeepSeek 官网 deepseek-v4-pro。下面的正文、总结与判定来自实际模型/agent 输出，未替模型改写。',
        'Researcher 正文省去自动证据附录和交接字段；完整原始 JSON 在 results。未接受的内容明确标记为草稿，不能当成已交付制品。',
        'Reviewer 审查的是下列固定正确/错误对照稿，两个版本拿到同样的内容；本轮没有把 Researcher 生成稿接到 Reviewer 做完整联动。',
        '每个 Researcher 阶段最多 2 次实际调用（作者+critic），每版本每题共 5 次；因此需再次修订的草稿没有继续花费调用。', '']
    for case in cases['cases']:
        lines += ['## '+case['id'],'',case['goal'],'']
        for arm,label in [('baseline','已发布 v4.2'),('candidate','本地优化版')]:
            row = index[(case['id'],arm,'researcher')]
            artifact = row['final']['artifact']
            audits = [event['data'] for event in row['final']['events'] if event['event']=='researcher_proposal_audit']
            proposed = audits[-1]['audit_input']['proposed_report'] if audits else {}
            text = artifact['text'] if artifact else proposed.get('content','没有可展示的完整候选正文。')
            body = text.split('## Research handoff')[0].split('## 证据')[0].strip()
            lines += ['### Researcher：'+label,'',
                ('状态：审查接受并实际写入；未执行 export/submit。' if artifact else
                 '状态：未接受/未写入的实际候选草稿；本阶段调用额度用尽后停止。'),'',body,'']
            if audits:
                lines += ['内部 critic 实际判定：`'+str(audits[-1].get('verdict'))+'`。','']
                for issue in audits[-1].get('judgment',{}).get('issues',[]):
                    lines += ['- '+issue.get('problem','')+' '+issue.get('correction','')]
                lines += ['']
        for control,name in [('clean','正确对照报告'),('adverse','错误对照报告')]:
            lines += ['### '+name,'',case['controls'][control],'']
            for arm,label in [('baseline','已发布 v4.2'),('candidate','本地优化版')]:
                row = index[(case['id'],arm,'review-'+control)]
                payload = row['final']['reply']['payload']
                raw = [item['result'].get('content') for item in row['model_results'] if item.get('request_id')]
                raw = [item for item in raw if isinstance(item,dict)]
                proposals = [item.get('payload',{}).get('verdict') for item in raw]
                lines += ['**'+label+'**：最终 `'+str(payload.get('verdict'))+'`；实际调用 '+str(row['actual_http_attempts'])+' 次。',
                    '',payload.get('summary',payload.get('message','')),'',
                    '模型原始 verdict 顺序：'+', '.join('`'+str(value)+'`' for value in proposals)+'。','']
                if payload.get('verdict')=='changes_requested':
                    for issue in payload.get('issues',[]):
                        lines += ['- 位置：'+issue.get('location',''),
                                  '  - 实际问题：'+issue.get('observed',''),
                                  '  - 期望修改：'+issue.get('expected','')]
                    lines += ['']
    (REPORT/'ACTUAL_OUTPUTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    ledgers = [json.loads(p.read_text()) for p in (REPORT/'results').glob('*/control/topic-ledger.json')]
    calls = [call for ledger in ledgers for call in ledger['calls']]
    usage = {'actual_http_attempts':len(calls),
        'prompt_tokens':sum((call.get('usage') or {}).get('prompt_tokens',0) for call in calls),
        'completion_tokens':sum((call.get('usage') or {}).get('completion_tokens',0) for call in calls),
        'total_tokens':sum((call.get('usage') or {}).get('total_tokens',0) for call in calls),
        'unknown_usage_attempts':sum(call.get('usage') is None for call in calls),
        'cache_telemetry_known_attempts':sum(call.get('cache_usage',{}).get('status')=='known' for call in calls),
        'cache_note':'All cache fields remained unknown in this capture; do not interpret them as zero hits or misses.',
        'reported_models':sorted({call.get('reported_model') for call in calls if call.get('reported_model')})}
    (REPORT/'verification/usage.json').write_text(json.dumps(usage,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(usage,ensure_ascii=False))


if __name__=='__main__':
    main()
