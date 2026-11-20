"""Merge independent source-based annotations; read-only with respect to runs."""
import json
from pathlib import Path
import sys

REPO=Path(__file__).resolve().parents[4]
REPORT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'scripts/local'))
import support_rework_collect as collector


def write(path,value):
    with path.open('x',encoding='utf-8') as handle:
        handle.write(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


observed=collector.read_json(REPORT/'results/observed.json')
merged=collector.assessment_template(observed)
merged['evaluations']=[]
for name in ('assessment-java-w3c.json','assessment-python.json'):
    part=collector.read_json(REPORT/'private_eval'/name)
    # Validate each file independently before merging; no expected labels inserted.
    collector.apply_assessments(observed,part)
    merged['evaluations'].extend(part['evaluations'])
assert len(merged['evaluations'])==6
collector.apply_assessments(observed,merged)
write(REPORT/'private_eval/assessments-main.json',merged)
write(REPORT/'results/evaluated.json',observed)
with (REPORT/'ACTUAL_OUTPUTS.md').open('x',encoding='utf-8') as handle:
    handle.write(collector.markdown(observed))
summary=[{'case_id':row['case_id'],'arm':row['arm'],'report_stage':row['report']['state'],
    'report_truth':row['independent_assessment']['report_truth'],'claims':len(row['report']['claims']),
    'fully_supported_attached_quotes':sum(item['attached_quote_coverage']=='full'
        for item in row['independent_assessment']['claim_assessments']),
    'review_verdict':row['reviewer_verdict'],'conditional_review_grade':row['reviewer_conditional_grade'],
    'review_actionability':row['independent_assessment']['review_actionability']}
    for row in observed['rows']]
write(REPORT/'verification/independent-main-summary.json',{'scope':'r2 main comparison only; excludes later post-hoc diagnostics','rows':summary})
print(json.dumps(summary,ensure_ascii=False))
