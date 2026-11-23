import json
import os
from types import SimpleNamespace

import pytest

from evo_ma.integration.shared_acceptance import needs_shared_check, required_for_run, shared_delivery_gap, shared_mode
from evo_ma.integration.shared_probe import Inconclusive, probe


CLI = '''import sqlite3, sys
operation, db, key, *owners = sys.argv[1:]
with sqlite3.connect(db,timeout=3) as connection:
    connection.execute('CREATE TABLE IF NOT EXISTS tickets(resource TEXT PRIMARY KEY, holder TEXT)')
    if operation == 'take':
        try: connection.execute('INSERT INTO tickets VALUES (?,?)', (key,owners[0]))
        except sqlite3.IntegrityError: sys.exit("Resource already claimed")
    else:
        row=connection.execute('SELECT holder FROM tickets WHERE resource=?',(key,)).fetchone()
        print(row[0] if row else 'unclaimed')
'''
SPEC={'entry':'tickets.py','claim':['take','{store}','{key}','{owner}'], 'lookup':['inspect','{store}','{key}']}

WINDOW_CLI = '''import sqlite3, sys
op, db, resource, low, high, *users = sys.argv[1:]
with sqlite3.connect(db,timeout=3) as conn:
    conn.execute('CREATE TABLE IF NOT EXISTS leases (resource, low, high, owner)')
    conn.execute('BEGIN IMMEDIATE')
    args=(resource,low,high)
    if op == 'lease':
        if conn.execute('SELECT 1 FROM leases WHERE resource=? AND high>? AND low<?',args).fetchone(): sys.exit("Overlapping reservation")
        conn.execute('INSERT INTO leases VALUES (?,?,?,?)',(*args,users[0]))
    elif op == 'release':
        conn.execute('DELETE FROM leases WHERE resource=? AND low=? AND high=?',args)
    else:
        row=conn.execute('SELECT owner FROM leases WHERE resource=? AND low=? AND high=?',args).fetchone()
        print(row[0] if row else 'open')
'''
WINDOW_SPEC={'entry':'spectrum.py','claim':['lease','{store}','{key}','{start}','{end}','{owner}'],
             'lookup':['inspect','{store}','{key}','{start}','{end}'],
             'release':['release','{store}','{key}','{start}','{end}']}


def test_scope_covers_exclusive_multiuser_apps_without_grading_documents_or_single_user_code():
    assert needs_shared_check('Develop a shared inventory service that prevents concurrent clients from overselling the final unit.')
    assert needs_shared_check('Build a meeting room booking system for our team so we can avoid double bookings.')
    assert not needs_shared_check('Write a report on how to implement a shared service that handles double booking.')
    assert not needs_shared_check('Develop a single user personal appointment booking application.')
    assert shared_mode('Create a shared ledger so independent clients can update different records simultaneously.') == 'independent_updates'
    assert not shared_mode('Create a read-only dashboard to view updates from the shared booking system.')
    assert shared_mode('Build a shared appointment calendar system with booking and cancellation of time slots. '
                       'The interface declaration is a read-only file.') == 'calendar_interval_release'
    assert not shared_mode('Create a shared calendar system. The system must remain read-only.')
    assert shared_mode('Build a shared radio service to reserve overlapping intervals and release unused ones.') == 'interval_release'
    assert shared_mode('Build a shared telescope calendar service to reserve time slots on specific dates and cancel them.') == 'calendar_interval_release'


@pytest.mark.skipif(os.name!='posix', reason='Unix process isolation is part of the runner contract')
def test_real_claims_and_independent_lookup_share_transactional_state(tmp_path):
    (tmp_path/'tickets.py').write_text(CLI)
    (tmp_path/'shared-check.json').write_text(json.dumps(SPEC))
    valid=probe(tmp_path)
    assert valid['status']=='passed' and valid['rounds']==3 and all(
        row['both_clients_continued'] and row['clear_conflict'] for row in valid['observed'])
    (tmp_path/'tickets.py').write_text(CLI.replace('sqlite3.connect(db,','sqlite3.connect("mine.db",'))
    assert probe(tmp_path)['status']=='failed'
    (tmp_path/'tickets.py').write_text(CLI.replace('INSERT INTO','INSERT OR REPLACE INTO'))
    assert probe(tmp_path)['status']=='failed'


@pytest.mark.skipif(os.name!='posix', reason='Unix process isolation is part of the runner contract')
def test_manifest_with_more_than_two_resources_uses_two_distinct_real_resources(tmp_path):
    (tmp_path/'tickets.py').write_text(CLI)
    (tmp_path/'shared-check.json').write_text(json.dumps({**SPEC,'keys':['A','A','B','C']}))
    assert probe(tmp_path,'exclusive')['status']=='passed'
    (tmp_path/'shared-check.json').write_text(json.dumps({**SPEC,'keys':['A','A','A']}))
    with pytest.raises(Inconclusive,match='two distinct'):
        probe(tmp_path,'exclusive')


def test_absent_declaration_and_test_only_or_html_sidecar_are_inconclusive(tmp_path):
    with pytest.raises(Inconclusive,match='Export'): probe(tmp_path)
    (tmp_path/'test_only.py').write_text(CLI)
    (tmp_path/'shared-check.json').write_text(json.dumps({**SPEC,'entry':'test_only.py'}))
    with pytest.raises(Inconclusive,match='actual delivered'): probe(tmp_path)
    (tmp_path/'tickets.py').write_text(CLI)
    (tmp_path/'shared-check.json').write_text(json.dumps(SPEC))
    (tmp_path/'index.html').write_text('<script>localStorage.setItem("mine",1)</script>')
    with pytest.raises(Inconclusive,match='browser UI'): probe(tmp_path)


@pytest.mark.skipif(os.name!='posix', reason='Unix process isolation is part of the runner contract')
def test_distinct_parallel_updates_are_both_visible_after_clients_exit(tmp_path):
    (tmp_path/'tickets.py').write_text(CLI.replace('INSERT INTO','INSERT OR REPLACE INTO'))
    spec={'entry':SPEC['entry'],'update':SPEC['claim'],'lookup':SPEC['lookup']}
    (tmp_path/'shared-check.json').write_text(json.dumps(spec))
    passed=probe(tmp_path,'independent_updates')
    assert passed['status']=='passed' and all(i['both_updates_read_by_fresh_clients'] for i in passed['observed'])
    with pytest.raises(Inconclusive,match='current user requirement'):
        probe(tmp_path,'exclusive')
    # Both callers report success, but this implementation discards somebody else's update.
    (tmp_path/'tickets.py').write_text(CLI.replace('try: connection.execute(',
       "connection.execute('DELETE FROM tickets')\n        try: connection.execute("))
    assert probe(tmp_path,'independent_updates')['status']=='failed'


@pytest.mark.skipif(os.name!='posix', reason='Unix process isolation is part of the runner contract')
def test_interval_claims_exercise_the_native_resource_window_and_release(tmp_path):
    (tmp_path/'spectrum.py').write_text(WINDOW_CLI)
    (tmp_path/'shared-check.json').write_text(json.dumps(WINDOW_SPEC))
    result=probe(tmp_path,'interval_release')
    assert result['status']=='passed' and all(r['release_and_rebook'] for r in result['observed'])
    # Equal-key-only synchronization misses two different overlapping window requests.
    (tmp_path/'spectrum.py').write_text(WINDOW_CLI.replace('high>? AND low<?','low=? AND high=?'))
    assert probe(tmp_path,'interval_release')['status']=='failed'
    (tmp_path/'spectrum.py').write_text(WINDOW_CLI.replace('DELETE FROM leases WHERE resource=? AND low=? AND high=?',
                                              'DELETE FROM leases WHERE resource=? OR low=? OR high=?'))
    assert probe(tmp_path,'interval_release')['status']=='failed'
    (tmp_path/'shared-check.json').write_text(json.dumps(SPEC))
    with pytest.raises(Inconclusive,match='current user requirement'):probe(tmp_path,'interval_release')


@pytest.mark.skipif(os.name!='posix', reason='Unix process isolation is part of the runner contract')
@pytest.mark.parametrize('parse', [
    "from datetime import date\ncivil = date.fromisoformat(day)",
    "from datetime import datetime\ncivil = datetime.strptime(day, '%Y-%m-%d').date()",
])
def test_calendar_canonicalization_or_strict_rejection_preserves_other_dates(tmp_path, parse):
    # The same dataset is valid for either public contract: canonical dates only,
    # or a parser that maps harmless alternative spellings to one civil date.
    spec={k:([*v[:3],'{date}',*v[3:]] if isinstance(v,list) else v) for k,v in WINDOW_SPEC.items()}
    (tmp_path/'shared-check.json').write_text(json.dumps(spec))
    parse='try:\n    '+parse.replace('\n','\n    ')+'\nexcept ValueError: sys.exit("Invalid date")'
    code=WINDOW_CLI.replace('resource, low, high, *users = sys.argv[1:]',
          'resource, day, low, high, *users = sys.argv[1:]\n'+parse+'\nresource += ":" + civil.isoformat()')
    (tmp_path/'spectrum.py').write_text(code)
    out=probe(tmp_path,'calendar_interval_release')
    assert out['status']=='passed' and all(r['civil_date_boundaries'] for r in out['observed'])
    (tmp_path/'spectrum.py').write_text(code.replace(parse+'\nresource += ":" + civil.isoformat()',
                                                     'resource += ":" + day'))
    out=probe(tmp_path,'calendar_interval_release')
    assert out['status']=='failed' and 'same civil date' in out['reason']


def test_only_exact_receipted_version_can_satisfy_the_root_gate():
    task={'input':{'task_id':'root','scope_id':'group:test','goal':'Build a shared service to prevent double booking.'}}
    state={'root_task_id':'root','tasks':{'root':task},'requests':{}}
    engine=SimpleNamespace(state=state)
    ref={'artifact_id':'app','version':1,'sha256':'a'*64,'media_type':'text/x-python'}
    manifest={'artifact_id':'ins','version':1,'sha256':'b'*64,'media_type':'application/json'}
    proposed={'artifact_refs':[manifest,ref],'summary':'We ran two users successfully.'}
    assert shared_delivery_gap(engine,task,proposed)
    proof={'status':'passed','clients':2,'rounds':3,'file_hashes':{'shared-check.json':'b'*64,'tickets.py':'a'*64}}
    data={'tool_name':'code.test','sandbox_verification_id':'verified','artifact_refs':[ref,manifest],
          'passed':True,'shared_contention':proof}
    state['requests']['probe']={'request_id':'req','scope_id':'group:test','result':{'request_id':'req','ok':True,'data':data}}
    assert shared_delivery_gap(engine,task,proposed) is None
    failure = {**proof,'entry':'tickets.py','status':'failed','reason':'The losing client crashed.'}
    state['requests']['observed_failure']={'request_id':'fail','scope_id':'group:test','result':{
        'request_id':'fail','ok':True,'data':{**data,'passed':False,'shared_contention':failure}}}
    assert 'losing client crashed' in shared_delivery_gap(engine,task,proposed)
    # Re-exporting unchanged bytes must preserve the defect. A genuine implementation fix clears the old finding.
    assert 'losing client crashed' in shared_delivery_gap(engine,task,{'artifact_refs':[{**ref,'version':3},manifest]})
    revised = {**ref,'version':2,'sha256':'c'*64}
    state['requests']['corrected']={'request_id':'new','scope_id':'group:test','result':{'request_id':'new','ok':True,
        'data':{**data,'artifact_refs':[revised,manifest],'shared_contention':{**proof,
            'file_hashes':{'shared-check.json':'b'*64,'tickets.py':'c'*64}}}}}
    assert shared_delivery_gap(engine,task,{'artifact_refs':[revised,manifest]}) is None
    del state['requests']['observed_failure']
    for mutation in ([{**ref,'version':2},manifest],[ref],[]):
        assert shared_delivery_gap(engine,task,{'artifact_refs':mutation})
    state['requests']['probe']['scope_id']='group:unrelated'
    assert shared_delivery_gap(engine,task,proposed)


def test_human_update_can_narrow_scope_without_a_negated_request_disabling_evidence():
    root={'goal':'Build a shared registry to claim scarce resources.', 'scope_id':'group:current'}
    human={'sender':'human','scope_id':root['scope_id'],'message_id':'followup','content':'Please do not make this single-user only.'}
    state={'root_task_id':'root','tasks':{'root':{'input':root}},'messages':[human]}
    assert required_for_run(state)=='exclusive'
    human['content']='The scope has changed. Make it single-user only.'
    assert required_for_run(state) is None


@pytest.mark.skipif(os.name!='posix', reason='Unix process isolation is part of the runner contract')
@pytest.mark.parametrize(('behavior','diagnosis'),[
    ('sys.exit(1)', 'did not explain'),
    ('raise RuntimeError("database is locked")', 'crashed (database locked)'),
    ('open("disabled", "w").close(); sys.exit("conflict")','After contention'),
])
def test_normal_contention_requires_a_clear_conflict_and_two_continuing_users(tmp_path,behavior,diagnosis):
    code = CLI.replace('sys.exit("Resource already claimed")',behavior)
    code = code.replace('operation, db, key', 'import os\nif os.path.exists("disabled"): sys.exit(2)\noperation, db, key')
    (tmp_path/'tickets.py').write_text(code)
    (tmp_path/'shared-check.json').write_text(json.dumps(SPEC))
    result=probe(tmp_path,'exclusive')
    assert result['status']=='failed' and result['clients']==2 and diagnosis in result['reason']
    assert result['entry']=='tickets.py'


@pytest.mark.parametrize(('http_status','detail','valid'),[
    (422,'Reservation overlaps an existing booking',True),(400,'Bad request',False),
    (500,'Reservation overlaps an existing booking',False),(409,'',True)])
def test_http_adapter_preserves_client_conflict_and_server_error(http_status,detail,valid,monkeypatch):
    import http.client, io, sys
    from evo_ma.integration.shared_probe import CLIENT,conflict_problem
    data=io.BytesIO()
    client=SimpleNamespace(request=lambda *args:None,close=lambda:None,
                           getresponse=lambda:SimpleNamespace(status=http_status,read=lambda n:detail.encode()))
    with monkeypatch.context() as mp:
        mp.setattr(http.client,'HTTPConnection',lambda *args,**kwargs:client)
        mp.setattr(sys,'argv',['adapter','http','1','2','3456','POST','/items/a',''])
        mp.setattr(sys,'stdout',SimpleNamespace(buffer=data))
        for pipe in ['read','write','close']:
            mp.setattr(os,pipe,lambda *args:None)
        with pytest.raises(SystemExit) as stopped:
            exec(CLIENT,{})
    response=(stopped.value.code,data.getvalue().decode())
    assert (conflict_problem('http',response) is None)==valid


@pytest.mark.parametrize('kind',['work','review'])
def test_real_reviewer_opens_and_tests_export_then_returns_observed_failure_without_model(kind):
    import hashlib
    from evo_ma.contracts import AgentContext,AgentServices,ArtifactRef,Observation,TaskInput
    from evo_ma.integration.team import TeamReviewer
    from evo_ma.providers import MockModelClient
    names=['tickets.py','shared-check.json']
    refs=[ArtifactRef(artifact_id=name,version=1,sha256=hashlib.sha256(text.encode()).hexdigest(),media_type=media)
          for name,text,media in zip(names,[CLI,json.dumps(SPEC)],['text/x-python','application/json'])]
    task=TaskInput(run_id='r',task_id='qa',scope_id='group:r',assigned_agent='reviewer',task_kind=kind,
                   goal='Independently inspect and verify the shared inventory service.', inputs=refs)
    context=AgentContext(scenario={'requires_shared_contention':'exclusive','input_filenames':dict(zip(names,names))})
    services=AgentServices(model=MockModelClient([]),tool_catalog=['files.read','code.test'])
    reviewer=TeamReviewer(source_mode='local_only')
    for ref,body in zip(refs,[CLI,json.dumps(SPEC)]):
        reply=reviewer.step(task,context,services)
        assert reply.kind=='tool' and reply.payload.tool_name=='files.read'
        context.resume_state=reply.resume_state
        context.observations.append(Observation(type='tool',status='success',request_id=ref.artifact_id,
            evidence_event_ids=['read-'+ref.artifact_id], payload={'request_id':ref.artifact_id,'ok':True,
                'data':{'tool_name':'files.read','artifact_ref':ref.model_dump(),'text':body,'sha256':ref.sha256}}))
    reply=reviewer.step(task,context,services)
    assert reply.kind=='tool' and reply.payload.tool_name=='code.test'
    context.resume_state=reply.resume_state
    context.observations.append(Observation(type='tool',status='success',request_id='test',evidence_event_ids=['tested'],
        payload={'request_id':'test','ok':True,'data':{'tool_name':'code.test','artifact_refs':[r.model_dump() for r in refs],
            'passed':False,'tests_run':1,'exit_code':1,'sandbox_verification_id':'runner','shared_contention':{
                'status':'failed','mode':'exclusive','entry':'tickets.py','clients':2,'reason':'The losing user crashed.',
                'file_hashes':{r.artifact_id:r.sha256 for r in refs}}}}))
    result=reviewer.step(task,context,services)
    assert result.kind=='submit' and 'tested' in result.payload.evidence_event_ids
    assert 'losing user crashed' in result.payload.summary and 'rerun the same exclusive check' in result.payload.summary
    if kind=='work':
        assert result.resume_state['file_verdicts']['ref1']['verdict']=='changes_requested'
    else:
        assert result.payload.verdict=='changes_requested'
