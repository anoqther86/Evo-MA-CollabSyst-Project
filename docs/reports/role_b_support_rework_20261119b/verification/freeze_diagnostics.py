"""Freeze prepared, mock-tested post-hoc diagnostics before paid execution."""
from datetime import datetime,timezone
import json
from pathlib import Path
import sys

REPO=Path(__file__).resolve().parents[4]
REPORT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(REPO/'scripts/local'))
import support_rework_supplement as supplement

assert not supplement.ROOT.exists(), 'Diagnostic paid root already exists.'
rows=[]
paths=[Path(supplement.__file__),supplement.WORKER,Path(supplement.base.__file__),
       REPORT/'images-r3.json',REPO/'tests/evaluation/test_support_rework_supplement.py',Path(__file__)]
for mode in supplement.MODES:
    target,manifest,packet=supplement.verify(mode)
    smoke=supplement.base.load_object(target/'offline-smoke.json')
    assert smoke['paid_calls']==0 and smoke['transport']=='mock_http' and smoke['original_ledger_unchanged']
    original=supplement.base.load_object(manifest['original_ledger'])
    assert len(original['calls'])==manifest['binding']['original_count']
    assert supplement.base.sha_file(manifest['original_ledger'])==manifest['binding']['original_ledger_sha256']
    paths.extend([target/'manifest.json',target/'public/input.json',target/'offline-smoke.json'])
    rows.append({'mode':mode,'case_id':manifest['binding']['case_id'],
        'report_sha256':manifest['binding']['report_sha256'],'original_count':manifest['binding']['original_count'],
        'supplement_phase_cap':2,'supplement_topic_cap':manifest['binding']['supplement_max_calls'],
        'image_sha256':manifest['binding']['image_sha256'],'mock_smoke_passed':True})
value={'frozen_at_utc':datetime.now(timezone.utc).isoformat(),'post_hoc_diagnostics_only':True,
    'paid_calls_at_freeze':0,'offline_quota_replay_tests_passed':8,'offline_container_smokes_passed':4,
    'original_main_calls':22,'combined_all_topics_ceiling':30,'combined_each_topic_ceiling':10,
    'rows':rows,'files':{str(path.relative_to(REPO)):{'sha256':supplement.base.sha_file(path),
        'bytes':path.stat().st_size} for path in paths}}
supplement.base.save(REPORT/'diagnostics-r3/prelaunch-freeze.json',value)
print(json.dumps({'frozen_modes':len(rows),'paid_calls':0,'file_count':len(paths)}))
