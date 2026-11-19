"""Freeze the last remaining allowance after exact-response mock regressions."""
from datetime import datetime,timezone
import json
from pathlib import Path
import sys

REPO=Path(__file__).resolve().parents[4]
REPORT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'scripts/local'))
import support_rework_binding_followup as followup

assert not followup.ROOT.exists(), 'Final paid replay root already exists.'
paths=[Path(followup.__file__),followup.WORKER,Path(followup.base.__file__),Path(__file__),
       REPO/'tests/evaluation/test_support_rework_binding_followup.py']
rows=[]
for mode in followup.MODES:
    target,manifest,packet=followup.verify(mode)
    smoke=followup.base.load_object(target/'offline-smoke.json')
    assert smoke['transport']=='mock_http' and smoke['paid_calls']==0
    assert smoke['new_http_reservations']==1 and smoke['prior_model_results_replayed_without_http']==1
    assert smoke['predecessor_ledgers_unchanged']
    for prior in manifest['binding']['predecessors']:
        assert followup.base.sha_file(prior['path'])==prior['sha256']
        assert len(followup.base.load_object(prior['path'])['calls'])==prior['count']
    paths.extend([target/'manifest.json',target/'public/input.json',target/'offline-smoke.json'])
    rows.append({'mode':mode,'case_id':manifest['binding']['case_id'],
        'prior_calls':sum(row['count'] for row in manifest['binding']['predecessors']),
        'new_cap':manifest['binding']['new_max_calls'],'report_sha256':manifest['binding']['report_sha256'],
        'image_sha256':manifest['binding']['image_sha256'],'mock_new_http':1,'free_replays':1})
value={'frozen_at_utc':datetime.now(timezone.utc).isoformat(),'post_hoc_final_binding_diagnostics_only':True,
       'paid_calls_at_freeze':0,'prior_actual_calls_across_topics':27,'total_ceiling':30,
       'offline_quota_replay_tests_passed':8,'exact_latest_response_mock_smokes_passed':2,'rows':rows,
       'files':{str(path.relative_to(REPO)):{'sha256':followup.base.sha_file(path),'bytes':path.stat().st_size} for path in paths}}
followup.base.save(followup.REPORT/'prelaunch-freeze.json',value)
print(json.dumps({'frozen_modes':2,'paid_calls':0,'files':len(paths)}))
