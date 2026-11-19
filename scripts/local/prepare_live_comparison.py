"""Prepare neutral public phase inputs before provider calls, no secrets/network."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'src'))
from evo_ma.contracts import AgentContext, ArtifactRef, Observation, TaskInput, ToolResult


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2)+'\n')


def receipt(request_id, event_id, data):
    result = ToolResult(request_id=request_id, ok=True, data=data)
    return Observation(request_id=request_id, type='tool', status='ok',
                       payload=result.model_dump(mode='json'), evidence_event_ids=[event_id])


def main():
    fixture = REPO / 'fixtures/dev_eval/role_b_live_comparison_20261119/public/cases.full.json'
    cases = json.loads(fixture.read_text(encoding='utf-8'))
    root = REPO / 'docs/reports/role_b_live_comparison_20261119/inputs'
    manifest = {'as_of':cases['as_of'], 'fixture_sha256':sha(fixture.read_bytes()),
                'max_calls_per_topic':10, 'max_calls_per_arm':5,
                'scope':'source-conditioned audited Researcher write + controlled Reviewer comparisons',
                'researcher_phase_max_calls':2, 'reviewer_total_remaining_per_arm':3,
                'no_autonomous_search_or_full_workflow_claim':True, 'cases':[]}
    for index, case in enumerate(cases['cases']):
        directory = root / case['id']
        source_rows = []
        for number, source in enumerate(case['sources'], 1):
            if source.get('partial') is not False:
                raise ValueError('Reviewer controls need genuinely complete source snapshots.')
            data = {key:deepcopy(source[key]) for key in (
                'url','title','text','retrieved_at','source_origin','status','partial',
                'published_at','updated_at','date_metadata_verified') if key in source}
            data.update(tool_name='search.fetch', source_id=f'source-{number}')
            source_rows.append(receipt(f'fetch-request-{number}', f'fetch-event-{number}', data))
        phase_hashes = {}
        for phase in ('researcher','review-clean','review-adverse'):
            role = 'researcher' if phase == 'researcher' else 'reviewer'
            goal = case['goal']
            observations, inputs = deepcopy(source_rows), []
            if role == 'researcher':
                goal += '\n\n' + case['researcher_delivery'].replace('真实来源片段','完整的真实来源快照')
            else:
                goal = '独立审查当前报告是否满足下列任务。审查总结、问题与具体修改建议用中文；保持原始英文引文。\n' + goal
                text = case['controls'][phase.removeprefix('review-')]
                report_path = directory / phase / 'report.md'
                report_path.parent.mkdir(parents=True, exist_ok=True)
                with report_path.open('x', encoding='utf-8') as handle:
                    handle.write(text)
                text = report_path.read_text(encoding='utf-8')
                ref = ArtifactRef(artifact_id='brief', version=1,
                                  sha256=sha(report_path.read_bytes()), media_type='text/markdown')
                inputs = [ref]
                observations.insert(0, receipt('read-request-1','read-event-1',
                    {'tool_name':'files.read','path':'report.md','artifact_ref':ref.model_dump(mode='json'), 'text':text}))
            task = TaskInput(run_id='source-comparison', task_id='task-1', assigned_agent=role,
                scope_id='group:source-comparison', task_kind='work' if role == 'researcher' else 'review',
                goal=goal, acceptance=case['acceptance'], inputs=inputs)
            context = AgentContext(observations=observations)
            # Both arms receive byte-identical neutral public task/context. The
            # controller adds arm/phase outside these model-visible objects.
            packet = {'task':task.model_dump(mode='json'), 'context':context.model_dump(mode='json'),
                      'as_of':cases['as_of']}
            path = directory / phase / 'input.json'
            save(path, packet)
            phase_hashes[phase] = sha(path.read_bytes())
        topic = {'case_id':case['id'], 'fixture_sha256':manifest['fixture_sha256'],
                 'phase_inputs':phase_hashes, 'as_of':cases['as_of']}
        save(directory / 'topic.json', topic)
        manifest['cases'].append({'case_id':case['id'], 'arm_order':(['baseline','candidate'] if index % 2 == 0 else ['candidate','baseline']),
            'review_order':case['control_order'], 'phase_input_sha256':phase_hashes,
            'topic_sha256':sha((directory / 'topic.json').read_bytes())})
    save(root / 'manifest.json', manifest)
    print(json.dumps({'topics':len(manifest['cases']), 'total_http_cap':10*len(manifest['cases']),
                      'fixture_sha256':manifest['fixture_sha256']}))


if __name__ == '__main__':
    main()
