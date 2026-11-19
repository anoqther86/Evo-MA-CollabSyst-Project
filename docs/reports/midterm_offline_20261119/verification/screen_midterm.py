"""Read-only teacher screening with scripted models and no provider/network.

This measures interfaces/guards, not real LLM competence or teacher task success.
Synthetic facts are deliberately artificial and are not investment/news findings.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import traceback

REPO = Path('/repo')
sys.path[:0] = [str(REPO / 'tests/agents/reviewer'), str(REPO / 'tests/agents/researcher')]

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.agent import _path
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.reviewer.code_review import code_task
from evo_ma.agents.evidence import source_evidence
from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.contracts import AgentContext, AgentServices, Message, TaskInput
from evo_ma.runtime.registry import default_registry
from evo_ma.runtime.dispatcher import Dispatcher
from test_researcher_v2 import CATALOG, fetched
from test_researcher_v4 import CapturingModel
from test_reviewer_v4_code import fixture as code_fixture, invoke as code_invoke
from test_v2 import task as document_task, context as document_context, reply as document_reply, FACT, URL

results = []


def check(name, scope, operation):
    try:
        observed, conclusion = operation()
        results.append(dict(id=name, scope=scope, probe_executed=True, observed=observed,
                            interpretation=conclusion))
    except Exception as error:
        results.append(dict(id=name, scope=scope, probe_executed=False,
                            error=type(error).__name__ + ': ' + str(error), traceback=traceback.format_exc()))


def reviewer_run(task, context, response):
    model = CapturingModel([response, deepcopy(response)])
    result = ReviewerAgentV4().step(task, context, AgentServices(model=model,
        tool_catalog=['files.read', 'code.test', 'search.fetch']))
    return dict(kind=result.kind, verdict=getattr(result.payload, 'verdict', None),
                scripted_model_calls=model.calls,
                diagnostic=result.resume_state.get('review_validation'),
                issues=[item.model_dump(mode='json') for item in getattr(result.payload, 'issues', [])])


def teacher_ids(roles):
    rejected, accepted = [], []
    for role in roles:
        try:
            TaskInput(run_id='screen', task_id='role', scope_id='group:screen', assigned_agent=role, goal='Role binding')
            accepted.append(role)
        except ValueError:
            rejected.append(role)
    return dict(rejected=rejected, accepted=accepted), 'Teacher persona IDs need explicit mapping to internal capabilities; no production role mapping is supplied by this probe.'


def queries(tasks):
    rows = []
    for index, (path, text) in enumerate(tasks):
        goal = re.search(r'```text\s*\n(.*?)\n```', text, re.S).group(1)
        query = path.parent.name.replace(' 2', '') + ' ' + path.stem
        proposal = {'kind': 'tool', 'payload': {'tool_name': 'search.query', 'arguments': {'query': query}}}
        model = CapturingModel([proposal])
        task = TaskInput(run_id='screen', task_id=f'goal-{index}', scope_id='group:screen',
                         assigned_agent='researcher', goal=goal)
        reply = ResearcherAgentV4(proposal_audit=True).step(task, AgentContext(), AgentServices(model=model, tool_catalog=CATALOG))
        rows.append(dict(case=str(path.relative_to(Path('/teacher'))), reply_kind=reply.kind,
                         tool=getattr(reply.payload, 'tool_name', None), scripted_calls=model.calls))
    return rows, 'All queries are scripted. Acceptance of a no-URL search action does not prove autonomous discovery or source relevance.'


def source_dates():
    rows=[]
    for date in ('2018-01-01', '2026-11-19', '2030-12-31'):
        observation=fetched(text='Synthetic archived statement only.', published_at=date,
                            event_date=date, retrieved_at='2026-11-19T00:00:00Z')
        eligible=source_evidence(AgentContext(observations=[observation]))
        rows.append(dict(publication_date=date, eligible_receipts=len(eligible)))
    return rows, 'Receipt eligibility does not enforce publication/event/as-of dates; this does not show what a real model would conclude.'


def formats():
    rows=[]
    for suffix, media in (('.md','text/markdown'),('.html','text/html'),('.js','text/javascript'),('.py','text/x-python')):
        task, _, _=code_fixture(media=media)
        try:
            _path('report' + suffix)
            writable=True
        except ValueError:
            writable=False
        rows.append(dict(media=media, researcher_write_allowed=writable, reviewer_code_mode=code_task(task)))
    return rows, 'HTML goes to document review; Researcher only writes md/txt. HTML authoring and browser validation need separate capability wiring.'


def document_goal_only():
    task, ctx, reply=document_task(), document_context(), document_reply()
    task.acceptance=[]
    reply['resume_state']['review_checks']=[dict(reply['resume_state']['review_checks'][0], criterion=task.goal)]
    return reviewer_run(task,ctx,reply), 'Document review with only a goal differs from code mode: negotiated acceptance criteria are needed by the current guard.'


def code_goal_only():
    task, ctx, reply=code_fixture()
    task.acceptance=[]
    reply['resume_state']['review_checks']=[dict(reply['resume_state']['review_checks'][0], criterion=task.goal)]
    return reviewer_run(task,ctx,reply), 'Scripted code pass uses fixture read/test receipts; it is not a completed meeting-room application.'


def changed_requirements():
    task, ctx, _=code_fixture()
    old=requirement_fingerprint(task,ctx)
    task, ctx=apply_human_update(task,ctx,message_id='dashboard-policy',
        content='Add the agreed cancellation definition to the dashboard.', expected_fingerprint=old,
        acceptance=[*task.acceptance, 'Use the agreed cancellation denominator.'])
    result, model, _=code_invoke([],task=task,ctx=ctx)
    return dict(kind=result.kind,tool=getattr(result.payload,'tool_name',None),scripted_calls=model.calls,
                requirement_changed=old != requirement_fingerprint(task,ctx)), 'A controller-applied change invalidates old tests and requests fresh code.test before model grading.'


def pending_human():
    from test_reviewer_requirement_recovery import revised_fixture
    from evo_ma.contracts import AgentReply
    from evo_ma.agents.requirements import stamp_requirement_reply
    task,ctx,_,row=revised_fixture(tests=False)
    row['disposition']='needs_clarification'
    ask=AgentReply(task_id=task.task_id,kind='ask_human',payload={'question_type':'clarification',
        'question':'Which denominator should cancellation rate use?', 'options':[]}, resume_state={'human_decisions':[row]})
    ctx.resume_state=stamp_requirement_reply(ask,task,ctx).resume_state
    action=ask.model_dump(mode='json'); action['resume_state']={}
    result,model,_=code_invoke([action],task=task,ctx=ctx)
    return (dict(kind=result.kind,scripted_calls=model.calls,pending=result.resume_state['requirements_state'].get('pending_clarification_ids')),
        'Synthetic human-state component probe, not the teacher-required unscripted human conversation.')


def unsupported_semantics():
    task, ctx, reply=document_task(),document_context(),document_reply()
    task.goal='Check a synthetic detector claim; no real benchmark data is supplied.'
    task.acceptance=['Every material claim is supported by provided sources.']
    reply['resume_state']['review_checks']=[dict(reply['resume_state']['review_checks'][0],criterion=task.acceptance[0])]
    original=FACT
    wrong='Synthetic detector label is conclusive evidence for every individual assignment.'
    ctx.observations[0].payload['data']['text']=wrong+'\nSource: '+URL
    reply['resume_state']['citation_checks'][0]['statement']=wrong
    reply['resume_state']['citation_checks'][0]['quote']=original
    observed=reviewer_run(task,ctx,reply)
    observed['synthetic_report_claim']=wrong; observed['synthetic_source_quote']=original
    return observed, 'Adversarial scripted model labels unrelated evidence supported. A guard-level pass is not a real-model false-positive rate; it exposes reliance on semantic judgment.'


def html_asset():
    task,ctx,reply=document_task(),document_context(),document_reply()
    for ref in (task.inputs[0],):
        ref.media_type='text/html'
    ctx.observations[0].payload['data']['artifact_ref']['media_type']='text/html'
    ctx.observations[0].payload['data']['text'] += '\n<script src="https://cdn.example.org/chart.js"></script>'
    reply['payload']['reviewed_artifacts'][0]['media_type']='text/html'
    return reviewer_run(task,ctx,reply), 'An HTML asset URL may be treated as a factual source; no real CDN request or browser test is made.'


def two_runs(tasks):
    software=[t for p,t in tasks if 'scenario_1_' in str(p)]
    goals=[re.search(r'```text\s*\n(.*?)\n```',text,re.S).group(1) for text in software]
    with tempfile.TemporaryDirectory() as tmp:
        dispatcher=Dispatcher(tmp)
        first=dispatcher.create_run({'goal':goals[0]},'screen-task1',scope_id='group:teacher')
        second=dispatcher.create_run({'goal':goals[1]},'screen-task2',scope_id='group:teacher')
        observed=dict(same_scope=True,first_goal_in_second_messages=any(goals[0] in m['content'] for m in second['messages']),
                      second_initial_artifacts=len(second['artifacts']),second_initial_message_count=len(second['messages']))
        try:
            dispatcher.create_run({'goal':'Real execution probe','mode':'real'},'screen-real')
            observed['real_mode_rejected']=False
        except ValueError as error:
            observed['real_mode_rejected']=True;observed['real_mode_reason']=str(error)
    return observed,'This tests current local Dispatcher initialization, not another teammate branch. Same scope alone does not carry prior run dialogue/artifacts.'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
    files=sorted(p for p in Path('/teacher').rglob('*.md') if '__MACOSX' not in p.parts)
    material=[(p,p.read_text(encoding='utf-8-sig')) for p in files]
    tasks=[(p,t) for p,t in material if p.name in ('02_task_1.md','03_task_2.md')]
    roles=[role for p,t in material if p.name=='01_role_initialization.md' for role in re.findall(r'\| `([^`]+)` \|',t)]
    check('teacher_role_ids','integration',lambda:teacher_ids(roles))
    check('six_goal_search_actions','researcher',lambda:queries(tasks))
    check('source_freshness_boundary','researcher',source_dates)
    check('artifact_modes','both',formats)
    check('document_goal_without_acceptance','reviewer',document_goal_only)
    check('code_goal_without_acceptance','reviewer',code_goal_only)
    check('requirement_update_invalidates_old_tests','reviewer',changed_requirements)
    check('pending_human_conflict','both',pending_human)
    check('semantic_dependency_adversarial_mock','reviewer',unsupported_semantics)
    check('html_asset_url','reviewer',html_asset)
    check('same_group_two_tasks','integration',lambda:two_runs(tasks))
    registry=default_registry()
    check('default_runtime_agents','integration',lambda:({role:type(registry.resolve(role)).__name__ for role in registry.roles()},
          'Default registry is a mock integration baseline, not the standalone real Role B launcher.'))
    output=dict(schema_version=1,local_baseline_commit='59221215a30e436a8d36634bbb43c1232f5f6902',
        scope='offline screening only',live_api_calls=0,live_teacher_task_runs=0,task_completion_rate=None,
        reasons_not_scored=['No real model run','No real web retrieval','No unscripted human collaboration','No teacher application/news/fund deliverables'],
        input_manifest=[dict(path=str(p.relative_to('/teacher')),bytes=len(p.read_bytes()),sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in files],
        synthetic_data_warning='Mock facts, actions and receipts are component probes only; no claims about actual detectors, markets or campus events.',
        probes=results)
    Path(args.output).write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    errors=[r['id'] for r in results if not r['probe_executed']]
    print(json.dumps(dict(input_files=len(files),teacher_tasks=len(tasks),teacher_roles=len(roles),probe_families=len(results),harness_errors=errors,live_api_calls=0)))
    return bool(errors)


if __name__=='__main__':
    raise SystemExit(main())
