# Completes the one-time archive after the immutable collector's raw-newline hash check.
# Checks equal JSON state for a deliberately reserialized snapshot; never rewrites
# source evidence or repeats its copy. The original collector is retained unchanged.
"""Archive the completed supplementary experiment once; account all real calls."""
from collections import Counter
import json
from pathlib import Path
import shutil

import closed_loop_supplement_run as run


def main():
    base=run.base;root=run.ROOT;report=run.REPORT;summary=base.load_object(root/'campaign-summary.json')
    target=report/'results'
    if not target.is_dir():raise ValueError('Expected the already copied one-time archive.')
    for original_file in root.rglob('*'):
        if original_file.is_file():
            copied=target/original_file.relative_to(root)
            if not copied.is_file() or base.sha_file(original_file)!=base.sha_file(copied):raise ValueError('Existing archive differs from completed run.')
    original=base.load_object(run.JAVA_ARCHIVE);after=base.load_object(root/'java-ledger-after.json')
    if after['binding']!=original['binding'] or after['calls'][:7]!=original['calls'] or len(after['calls'])>10:
        raise ValueError('Java original entries/binding or topic cap failed.')
    if base.load_object(run.JAVA_LEDGER)!=base.load_object(root/'java-ledger-after.json'):
        raise ValueError('Java ledger changed after supplement.')
    http=base.load_object(root/'http_response_cache_directives/control/topic-ledger.json')
    calls=[*after['calls'][7:],*http['calls']]
    if len(http['calls'])>10 or len(after['calls'])-7>2 or len(calls)!=summary['supplement_http_attempts']:
        raise ValueError('Supplement attempt caps/counts mismatch.')
    rows=[];totals=Counter();statuses=Counter();reasoning_unknown=0
    for label,items in [('java-posthoc-r2',after['calls'][7:]),('http_response_cache_directives',http['calls'])]:
        tokens=Counter();phase=Counter();state=Counter();missing=0
        for call in items:
            phase[call['metadata']['phase']]+=1;state[call['status']]+=1
            usage=call.get('provider_usage') or {};cache=call.get('cache_usage') or {}
            if not usage:missing+=1
            for key in ('prompt_tokens','completion_tokens','total_tokens'):tokens[key]+=usage.get(key,0)
            for key in ('hit_tokens','miss_tokens'):tokens['cache_'+key]+=cache.get(key) or 0
            if type(call.get('reasoning_tokens')) is int:tokens['reported_reasoning_tokens']+=call['reasoning_tokens']
            else:reasoning_unknown+=1
        rows.append({'case_id':label,'new_http_attempts':len(items),'by_phase':dict(phase),'statuses':dict(state),
            'known_usage':dict(tokens),'unknown_usage_calls':missing})
        totals.update(tokens);statuses.update(state)
    old=base.load_object(run.previous.REPORT/'verification/final-accounting.json')
    combined={key:old['combined_usage'].get(key,0)+totals.get(key,0) for key in
        ('prompt_tokens','completion_tokens','total_tokens','cache_hit_tokens','cache_miss_tokens')}
    protected=[]
    for case in ('python_named_temporary_file','javascript_allsettled'):
        actual=run.previous.ROOT/case/'control/topic-ledger.json';archive=run.previous.REPORT/'results'/case/'control/topic-ledger.json'
        protected.append({'case_id':case,'unchanged':base.sha_file(actual)==base.sha_file(archive),'sha256':base.sha_file(actual)})
    if not all(row['unchanged'] for row in protected):raise ValueError('Excluded old topic ledger changed.')
    accounting={'supplement_actual_http_attempts':len(calls),'combined_current_request_http_attempts':26+len(calls),
        'topic_totals':{'python':10,'java':len(after['calls']),'javascript':9,'http':len(http['calls'])},
        'supplement_usage':dict(totals),'combined_usage':combined,'statuses':dict(statuses),'phases':rows,
        'reasoning_token_telemetry_unknown_calls':reasoning_unknown,
        'java_original_seven_entries_and_binding_unchanged':True,'java_original_archive_sha256':base.sha_file(run.JAVA_ARCHIVE),
        'java_current_ledger_sha256':base.sha_file(run.JAVA_LEDGER),'excluded_topic_checks':protected,
        'mock_calls_counted':0,'currency_cost':None,
        'interpretation':'HTTP includes new thinking/low-effort/8192 configuration and r2 code, not code-only A/B. Java retains original nonthinking4096 parameters. Java extra calls are posthoc historical discrimination, not generation/repair.'}
    report.joinpath('verification').mkdir(exist_ok=True)
    base.save(report/'verification/final-accounting.json',accounting)
    lines=['# Actual posthoc Java review and new HTTP report loop','',accounting['interpretation'],'',
        '## Posthoc Java: identical historical report, r2 Reviewer','',run.JAVA_REPORT.read_text(encoding='utf-8'),'','```json',
        json.dumps(base.load_object(root/'java-posthoc-r2/final.json')['reply'],ensure_ascii=False,indent=2),'```','']
    directory=root/'http_response_cache_directives'
    for version,phase in [(1,'review-initial'),(2,'review-final')]:
        path=directory/f'version-{version}/research.md'
        if path.exists():
            lineage=base.load_object(path.parent/'lineage.json')
            lines += [f'## HTTP actual report version {version}','',
                f"Producer stage: {lineage['stage']}; accepted={lineage['accepted']}; SHA `{lineage['artifact_ref']['sha256']}`.",'',path.read_text(encoding='utf-8'),'']
        final=directory/phase/'final.json'
        if final.exists():lines += [f'### Actual Reviewer {phase}','','```json',json.dumps(base.load_object(final)['reply'],ensure_ascii=False,indent=2),'```','']
    with (report/'ACTUAL_OUTPUTS.md').open('x',encoding='utf-8') as handle:handle.write('\n'.join(lines))
    files=[{'path':str(path.relative_to(report)).replace('\\','/'),'sha256':base.sha_file(path),'bytes':path.stat().st_size}
           for path in sorted(target.rglob('*')) if path.is_file()]
    base.save(report/'collected-evidence-manifest.json',{'files':files,'actual_http_attempts':len(calls),'combined_actual_http_attempts':26+len(calls)})
    print(json.dumps(accounting,ensure_ascii=False))


if __name__=='__main__':main()
