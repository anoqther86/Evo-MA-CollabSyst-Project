"""Re-run selected frozen screening fixtures; no model provider or web access.

Historical observations are read from the prior artifact, never recomputed or
overwritten. These scripted checks measure guard behavior, not task success.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import runpy


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    previous = Path('/repo/docs/reports/midterm_offline_20261119/verification')
    probe = runpy.run_path(str(previous / 'screen_midterm.py'))
    baseline = json.loads((previous / 'probes.json').read_text(encoding='utf-8'))
    old = {row['id']: row for row in baseline['probes']}
    rows = []
    for name, function in [
        ('document_goal_without_acceptance', 'document_goal_only'),
        ('html_asset_url', 'html_asset'),
        ('semantic_dependency_adversarial_mock', 'unsupported_semantics'),
        ('requirement_update_invalidates_old_tests', 'changed_requirements'),
        ('pending_human_conflict', 'pending_human'),
    ]:
        observed, _historical_interpretation = probe[function]()
        rows.append({'probe': name, 'baseline_observed': old[name]['observed'],
                     'candidate_observed': observed})

    from evo_ma.agents.researcher import ResearcherAgentV4
    from evo_ma.agents.temporal_evidence import TemporalPolicy
    from evo_ma.contracts import AgentContext, AgentServices
    from test_researcher_v2 import fetched, write, task, CATALOG
    from test_researcher_v4 import CapturingModel
    temporal = []
    for name, dates, policy in [
        ('future_publication', {'published_at': '2030-01-01'}, TemporalPolicy('2026-11-19')),
        ('old_publication_new_fetch', {'published_at': '2020-01-01', 'retrieved_at': '2026-11-19'}, TemporalPolicy('2026-11-19', max_age_days=30)),
        ('scheduled_future_event', {'published_at': '2026-11-19', 'event_date': '2030-01-01'}, TemporalPolicy('2026-11-19')),
    ]:
        raw = write()
        model = CapturingModel([raw, deepcopy(raw)])
        reply = ResearcherAgentV4(temporal_policy=policy).step(task(),
            AgentContext(observations=[fetched(**dates)]), AgentServices(model=model, tool_catalog=CATALOG))
        temporal.append({'probe': name, 'policy': policy.as_dict(), 'reported_dates': dates,
                         'candidate_kind': reply.kind, 'scripted_model_calls': model.calls,
                         'message': getattr(reply.payload, 'message', None)})
    result = {'scope': 'offline scripted guard comparison only', 'baseline_commit': baseline['local_baseline_commit'],
              'candidate': 'local uncommitted offline-hardening candidate; installed image identified in manifest',
              'live_api_calls': 0, 'teacher_task_completion_rate': None,
              'comparison': rows, 'additional_temporal_controls': temporal,
              'limitations': ['Not a real-model accuracy measurement.',
                  'Warnings do not establish factual falsity; no warning does not establish truth.',
                  'Publisher dates are metadata claims, not independently verified dates.']}
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'comparisons':len(rows), 'temporal_controls':len(temporal), 'live_api_calls':0}))


if __name__ == '__main__':
    main()
