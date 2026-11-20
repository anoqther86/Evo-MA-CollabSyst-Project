"""Copy only this new campaign's completed nonsecret evidence into the repo."""
import json
from pathlib import Path
import shutil

from closed_loop_run import ROOT, REPORT
from support_rework_controller import load_object, save, sha_file


def collect():
    # Fixed roots and exclusive destination prevent an accidental merge/rewrite
    # of a previous campaign. Failed/incomplete campaigns can still be archived.
    if not ROOT.is_dir() or ROOT.is_symlink():
        raise ValueError('New campaign root absent or aliased.')
    target = REPORT/'results'
    shutil.copytree(ROOT,target,symlinks=False)
    records = []; counts = []; lines = [
        '# Actual generated reports, feedback, revisions and fresh reviews',
        '', 'This is a source-conditioned report loop. The JavaScript requirement amendment is a predeclared simulation, not a live user message. Rejected drafts are labelled and are not accepted deliveries. No gold/control report is substituted.', '']
    for directory in sorted(target.iterdir()):
        if not directory.is_dir(): continue
        ledger_path=directory/'control/topic-ledger.json'
        if not ledger_path.exists(): continue
        ledger=load_object(ledger_path); calls=ledger['calls']
        counts.append({'case_id':directory.name,'http_attempts':len(calls),
            'known_prompt_tokens':sum((row.get('provider_usage') or {}).get('prompt_tokens',0) for row in calls),
            'known_completion_tokens':sum((row.get('provider_usage') or {}).get('completion_tokens',0) for row in calls),
            'known_cache_hit_tokens':sum((row.get('cache_usage') or {}).get('hit_tokens') or 0 for row in calls),
            'known_cache_miss_tokens':sum((row.get('cache_usage') or {}).get('miss_tokens') or 0 for row in calls),
            'usage_unknown_calls':sum(not row.get('provider_usage') for row in calls)})
        lines += ['## '+directory.name,'']
        for version,reviewphase in [(1,'review-initial'),(2,'review-final')]:
            report=directory/f'version-{version}/research.md'
            if report.exists():
                lineage=load_object(report.parent/'lineage.json')
                lines += [f'### Actual report version {version}', '',
                    f"Producer status: **{lineage['stage']}**; SHA-256 `{lineage['artifact_ref']['sha256']}`; accepted={lineage['accepted']}; changed bytes={lineage['bytes_changed']}.", '',report.read_text(encoding='utf-8'),'']
            final=directory/reviewphase/'final.json'
            if final.exists():
                lines += [f'### Actual Reviewer response ({reviewphase})','','```json',
                    json.dumps(load_object(final)['reply'],ensure_ascii=False,indent=2),'```','']
        outcome=directory/'outcome.json'
        regression=directory/'review-regression/final.json'
        if regression.exists():
            packet=load_object(directory/'review-regression/public/input.json')
            body=next(row['payload']['data']['text'] for row in packet['context']['observations']
                      if row['payload'].get('data',{}).get('tool_name')=='files.read')
            lines += ['### Optional historical discrimination check','',
                'The following is an exact archived actual report. This is not a fresh generated/revised report and is excluded from correction-loop success.','',
                body,'','Actual fresh Reviewer response to the historical bytes:','','```json',
                json.dumps(load_object(regression)['reply'],ensure_ascii=False,indent=2),'```','']
        if outcome.exists():
            lines += ['### Recorded outcome','','```json',json.dumps(load_object(outcome),ensure_ascii=False,indent=2),'```','']
    for file in sorted(target.rglob('*')):
        if file.is_file(): records.append({'path':str(file.relative_to(REPORT)).replace('\\','/'),'sha256':sha_file(file),'bytes':file.stat().st_size})
    save(REPORT/'collected-evidence-manifest.json',{'source_root':str(ROOT),'files':records,'cases':counts,
        'total_http_attempts':sum(row['http_attempts'] for row in counts),'independent_grade_not_inferred_from_model_verdict':True})
    with (REPORT/'ACTUAL_OUTPUTS.md').open('x',encoding='utf-8') as handle: handle.write('\n'.join(lines))
    print(json.dumps({'cases':counts,'files':len(records),'total_http_attempts':sum(row['http_attempts'] for row in counts)}))


if __name__=='__main__':
    collect()
