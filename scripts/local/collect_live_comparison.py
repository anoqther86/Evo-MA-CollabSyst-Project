"""Copy completed comparison phases and retain actual outputs, no network."""
import json
from pathlib import Path
import shutil

REPO = Path(__file__).resolve().parents[2]
ROOT = Path('/home/aurora/evocollab-sandbox/reports/role-b-live-comparison-20261119')
DEST = REPO / 'docs/reports/role_b_live_comparison_20261119/results'


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    rows = []
    for summary_path in sorted(ROOT.glob('*/*/*/summary.json')):
        phase_dir = summary_path.parent
        target = DEST / phase_dir.relative_to(ROOT)
        if not target.exists():
            target.parent.mkdir(parents=True,exist_ok=True)
            shutil.copytree(phase_dir,target)
        summary = json.loads(summary_path.read_text())
        final = summary['worker_final']
        case_id,arm,phase = phase_dir.relative_to(ROOT).parts
        raw = [json.loads(p.read_text()) for p in sorted(phase_dir.glob('call-*-result.json'))]
        row = {'case_id':case_id,'arm':arm,'phase':phase,'final':final,
               'model_results':raw,
               'actual_http_attempts':sum(item.get('request_id') is not None for item in raw),
               'elapsed_seconds':summary['elapsed_seconds']}
        if phase != 'researcher':
            packet = json.loads((phase_dir/'public-input/input.json').read_text())
            row['reviewed_report'] = packet['context']['observations'][0]['payload']['data']['text']
        rows.append(row)
    for name in ('campaign-start.json','campaign-summary.json'):
        if (ROOT/name).exists() and not (DEST/name).exists():
            shutil.copyfile(ROOT/name,DEST/name)
    for case in {row['case_id'] for row in rows}:
        if len([row for row in rows if row['case_id']==case]) == 6:
            target=DEST/case/'control/topic-ledger.json'
            if not target.exists():
                target.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(ROOT/case/'control/topic-ledger.json',target)
    (DEST/'observed.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps([{'case':row['case_id'],'arm':row['arm'],'phase':row['phase'],
        'calls':row['actual_http_attempts'],'kind':row['final']['reply']['kind'],
        'verdict':row['final']['reply']['payload'].get('verdict'),
        'artifact':row['final']['artifact'] is not None,
        'summary':row['final']['reply']['payload'].get('summary',row['final']['reply']['payload'].get('message'))}
        for row in rows],ensure_ascii=False))


if __name__=='__main__':
    main()
