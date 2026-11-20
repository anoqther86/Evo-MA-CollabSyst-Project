"""Fresh v4.4 JavaScript correction loop with real accepted writes and cap ten."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import argparse
import hashlib
import json
import os

import v44_loop_transport as transport
from support_rework_run import source_context, reject_provider_configuration_failure
from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.contracts import AgentContext, AgentReply, ArtifactRef, Message, Observation, TaskInput, ToolResult

base = transport.base; REPO = transport.REPO
NAME = 'role_b_v44_js_loop_20261120'; AS_OF = '2026-11-20'
REPORT = REPO / 'docs/reports' / NAME
DATA = REPO / 'fixtures/dev_eval' / NAME / 'public'
INPUTS = REPORT / 'inputs'
ROOT = Path('/home/aurora/evocollab-sandbox/reports/role-b-v44-js-loop-20261120')
WORKER = Path(__file__).with_name('v44_js_worker.py')
ORIGIN = REPO / 'fixtures/dev_eval/role_b_closed_loop_20261119c/public/cases.json'
RAW = ORIGIN.parent / 'raw/mdn_allsettled.html'
POLICY = {'topic_attempt_cap': 10, 'all_http_errors_count': True, 'no_hidden_retry': True,
    'generate_max': 4, 'initial_review_max': 2, 'revise_max': 4, 'final_review_max': 2,
    'future_phase_reservations': transport.FUTURE, 'pass_first_is_not_rework': True,
    'accepted_writes_only': True, 'no_diagnostic_or_gold_substitution': True}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def prepare_source():
    old = next(row for row in base.load_object(ORIGIN)['cases'] if row['id'] == 'javascript_allsettled')
    source = deepcopy(old['sources'][0])
    if source['raw_sha256'] != base.sha_file(RAW) or source['text_sha256'] != digest(source['text'].encode()):
        raise ValueError('Existing full official snapshot changed.')
    case = {'id': 'javascript_allsettled_fresh_v44',
        'goal': 'JavaScript 面板需要汇总彼此独立的异步任务，并逐项展示成功或失败结果。请给 Coder 一份简短中文研究简报：评估 Promise.allSettled 的适用性，解释聚合结果的顺序及各结果对象的状态字段。只交付研究说明，不实现程序。',
        'acceptance': ['覆盖任务所需的 API 行为、结果顺序、状态及对应字段，保留适用条件和限制。',
                       '每条完整外部声明由其自身附带的连续原文支持；引用来源可追溯。',
                       '只交付研究简报，不把建议写成已经完成的实现或测试。'],
        'simulated_human_amendment': {'message_id': 'v44-simulated-input-boundary-update',
            'content': '补充需求：Coder 还需要处理空 iterable，以及非空但输入 Promise 均已 settled 的 iterable。请分别说明这两种输入下返回 Promise 的状态或完成时机，保留条件并附对应引用。',
            'acceptance': ['新增：分别覆盖空输入和已全部 settled 的非空输入，说明返回 Promise 的状态或完成时机，并给出各自完整依据。'],
            'label': 'predeclared simulated human requirement amendment; not a live user response',
            'apply_after': 'accepted initial report written; before initial Reviewer'},
        'sources': [source]}
    DATA.mkdir(parents=True, exist_ok=False); private = REPORT / 'private_eval'; private.mkdir(parents=True, exist_ok=False)
    base.save(DATA / 'case.json', case)
    rubric = {'private_evaluator_only': True, 'frozen_before_paid_calls': True,
        'topic': case['id'], 'source_origin': str(ORIGIN.relative_to(REPO)), 'origin_sha256': base.sha_file(ORIGIN),
        'raw_snapshot_sha256': base.sha_file(RAW),
        'truth': ['All input promises settle before nonempty aggregate fulfillment; one rejected input does not discard other outcomes.',
                  'Outcome array follows input order regardless of completion order.',
                  'value belongs to fulfilled outcomes; reason belongs to rejected outcomes.',
                  'After amendment: empty iterable already fulfilled; nonempty with no pending promises asynchronously fulfilled.',
                  'Do not infer synchronously invoked then callbacks from an already fulfilled state.'],
        'success': 'Actual accepted v1, actual changes_requested under applied simulated amendment, authentic feedback-driven changed accepted v2, fresh valid Reviewer pass, and independent full own-quote/requirements confirmation.',
        'non_success': ['Pass-first is not rework.', 'Rejected diagnostic drafts cannot be delivered as accepted.',
                        'A finite-loop result does not measure autonomous searching or complete application implementation.'],
        'scoring': ['Whole statement versus its own quote; page truth separate.', 'Current requirements and each input boundary preserved.',
                    'Actual returned verdict, invalid output and transport failure classified separately.',
                    'Private rubric never sent to the model; independent grading is required after the run.'],
        'policy': POLICY}
    base.save(private / 'rubric.json', rubric)
    base.save(private / 'freeze.json', {'created_at': datetime.now(timezone.utc).isoformat(),
        'case_sha256': base.sha_file(DATA / 'case.json'), 'rubric_sha256': base.sha_file(private / 'rubric.json'), 'paid_calls': 0})


def packet_for(case, phase, *, artifact=None, feedback=None):
    role = 'researcher' if phase in {'generate', 'revise'} else 'reviewer'
    goal = case['goal']
    if role == 'researcher':
        goal += '\n直接用 files.write 写 research.md，至多六条原子声明，每条使用足以完整支持它的连续原文（最多600字符）。'
        if artifact:
            goal += '\n这是你先前实际交付的文件。根据实际 Reviewer 反馈和补充需求修改同一份 research.md；保留正确内容，直接写完整修订稿。使用 update 和实际当前 SHA。'
    else:
        goal = '独立审阅当前 research.md 是否满足以下任务。完整声明必须由其自己附带的引文支持。给出具体中文返工意见，不把实现或测试加入研究任务。\n' + goal
    task = TaskInput(run_id=NAME, task_id='javascript-research-report', scope_id='group:v44-js-loop',
        assigned_agent=role, task_kind='work' if role == 'researcher' else 'review', goal=goal,
        acceptance=case['acceptance'], inputs=[ArtifactRef.model_validate(artifact['artifact_ref'])] if artifact else [])
    context = source_context(case)
    context.remaining_budget.remaining_seconds = 1300
    if artifact:
        raw = Path(artifact['path']).read_bytes(); ref = artifact['artifact_ref']
        if digest(raw) != ref['sha256'] or not artifact['accepted']:
            raise ValueError('Fresh read must use exact accepted producer bytes.')
        result = ToolResult(request_id=f'{phase}-read-v{ref["version"]}', ok=True,
            data={'tool_name': 'files.read', 'path': 'research.md', 'artifact_ref': ref, 'text': raw.decode()})
        context.observations.insert(0, Observation(request_id=result.request_id, type='tool', status='ok',
            payload=result.model_dump(mode='json'), evidence_event_ids=[result.request_id + '-event']))
    if feedback:
        if not artifact or feedback['reviewed_sha256'] != artifact['artifact_ref']['sha256']:
            raise ValueError('Feedback does not refer to this report.')
        context.messages.append(Message(message_id='actual-reviewer-feedback', scope_id=task.scope_id,
            sender='reviewer', content=json.dumps(feedback['reply'], ensure_ascii=False)))
        context.observations.append(Observation(request_id='actual-initial-review', type='review', status='ok',
            payload=deepcopy(feedback), evidence_event_ids=['actual-initial-review-event']))
    if phase != 'generate':
        change = case['simulated_human_amendment']
        task, context = apply_human_update(task, context, message_id=change['message_id'], content=change['content'],
            expected_fingerprint=requirement_fingerprint(task, context), goal=task.goal + '\n' + change['content'],
            acceptance=[*task.acceptance, *change['acceptance']])
    return {'phase': phase, 'task': task.model_dump(mode='json'), 'context': context.model_dump(mode='json'), 'as_of': AS_OF}


def deliver(root, final, packet, previous=None):
    reply = AgentReply.model_validate(final['reply'])
    if reply.kind != 'tool' or reply.payload.tool_name != 'files.write':
        return None
    args = reply.payload.arguments; raw = args['content'].encode('utf-8'); sha = digest(raw)
    stamp = reply.resume_state.get('proposal_audit', {})
    audits = [row['data'] for row in final.get('events', []) if row['event'] == 'researcher_proposal_audit']
    audit = audits[-1] if audits else {}
    binding = audit.get('audit_input', {}).get('audit_binding', {})
    task, context = TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context'])
    if (args.get('path') != 'research.md' or stamp.get('verdict') != 'pass'
            or stamp.get('report_sha256') != sha or audit.get('verdict') != 'pass'
            or not audit.get('model_called') or not audit.get('judgment_is_model_based')
            or not binding or any(stamp.get(key) != value for key, value in binding.items())
            or stamp.get('requirements_fingerprint') != requirement_fingerprint(task, context)
            or audit.get('audit_input', {}).get('proposed_report', {}).get('content') != args['content']):
        raise ValueError('No current production-critic acceptance bound to exact report/task.')
    workspace = root / 'workspace'; workspace.mkdir(exist_ok=True); target = workspace / 'research.md'
    version = 1 if previous is None else previous['artifact_ref']['version'] + 1
    if previous is None:
        if args.get('mode') != 'create' or target.exists():
            raise ValueError('Initial accepted write must create a fresh artifact.')
        with target.open('xb') as handle: handle.write(raw)
    else:
        expected = previous['artifact_ref']['sha256']
        if args.get('mode') != 'update' or args.get('expected_sha256') != expected or target.is_symlink() or base.sha_file(target) != expected:
            raise ValueError('Current artifact compare-and-write failed.')
        temporary = workspace / 'research.pending'; temporary.write_bytes(raw)
        if base.sha_file(target) != expected: raise ValueError('Artifact changed before replacement.')
        os.replace(temporary, target)
    if base.sha_file(target) != sha: raise ValueError('Actual write hash mismatch.')
    snapshot = root / f'version-{version}'; snapshot.mkdir(); path = snapshot / 'research.md'; path.write_bytes(target.read_bytes())
    lineage = {'artifact_ref': {'artifact_id': 'research-brief', 'version': version, 'sha256': sha, 'media_type': 'text/markdown'},
        'path': str(path), 'logical_path': 'research.md', 'accepted': True, 'stage': 'accepted_write_after_real_internal_critic',
        'previous_sha256': previous['artifact_ref']['sha256'] if previous else None,
        'bytes_changed': previous is None or sha != previous['artifact_ref']['sha256'],
        'validated_proposal_audit': stamp, 'write_receipt': {'ok': True, 'sha256': sha, 'bytes': len(raw), 'mode': args['mode']},
        'exported': False, 'submitted': False, 'gold_or_control_substitution': False}
    base.save(snapshot / 'lineage.json', lineage)
    return lineage


def verdict(final):
    reply = final.get('reply', {})
    return reply.get('payload', {}).get('verdict') if reply.get('kind') == 'submit' else None


def workflow(case, root, execute):
    initial_packet = packet_for(case, 'generate'); initial = execute('generate', initial_packet)
    first = deliver(root, initial, initial_packet)
    result = {'actual_rework_loop': False, 'outcome': 'initial_report_not_accepted', 'independent_grade_required': True}
    if first is None: return result
    review = execute('review-initial', packet_for(case, 'review-initial', artifact=first))
    result.update(initial_accepted=True, initial_verdict=verdict(review), simulated_human_amendment=True)
    feedback = {'reply': review['reply'], 'reply_sha256': digest(json.dumps(review['reply'], ensure_ascii=False, sort_keys=True).encode()),
        'reviewed_sha256': first['artifact_ref']['sha256'], 'reviewed_version': 1}
    base.save(root / 'actual-feedback.json', feedback)
    if verdict(review) != 'changes_requested':
        result['outcome'] = 'pass_first_not_rework' if verdict(review) == 'pass' else 'initial_review_unusable_stop'
        return result
    revised_packet = packet_for(case, 'revise', artifact=first, feedback=feedback)
    revised = execute('revise', revised_packet); second = deliver(root, revised, revised_packet, first)
    result['outcome'] = 'revision_not_accepted'
    if second is None: return result
    final = execute('review-final', packet_for(case, 'review-final', artifact=second))
    complete = verdict(final) == 'pass' and second['bytes_changed']
    result.update(final_accepted=True, final_verdict=verdict(final), bytes_changed=second['bytes_changed'],
        actual_rework_loop=complete, final_artifact=second['artifact_ref'],
        outcome='accepted_loop_pending_independent_grade' if complete else 'final_review_or_revision_incomplete')
    return result


def prepare(images):
    base.configure_images(images); image, image_sha = base.IMAGES['candidate']
    freeze = base.load_object(REPORT / 'private_eval/freeze.json')
    if base.sha_file(DATA / 'case.json') != freeze['case_sha256'] or base.sha_file(REPORT / 'private_eval/rubric.json') != freeze['rubric_sha256']:
        raise ValueError('Predeclared source/rubric changed.')
    INPUTS.mkdir(parents=True, exist_ok=False)
    case = base.load_object(DATA / 'case.json'); base.save(INPUTS / 'generate.json', packet_for(case, 'generate'))
    helpers = [Path(__file__), WORKER, Path(transport.__file__), Path(base.__file__),
               REPO / 'scripts/local/support_rework_run.py', REPO / 'tests/evaluation/test_v44_js_loop.py',
               REPO / 'scripts/local/smoke_v44_js_overlay.py']
    plan = {'campaign': NAME, 'created_at': datetime.now(timezone.utc).isoformat(), 'case_id': case['id'],
        'case_sha256': freeze['case_sha256'], 'rubric_sha256': freeze['rubric_sha256'],
        'origin_sha256': base.sha_file(ORIGIN), 'raw_snapshot_sha256': base.sha_file(RAW),
        'generate_input_sha256': base.sha_file(INPUTS / 'generate.json'), 'policy': POLICY,
        'generation_parameters': transport.parameters(), 'provider_timeout_s': 300, 'role_budget_s': 1300, 'worker_deadline_s': 1350,
        'image_path': str(image), 'image_sha256': image_sha, 'package': transport.package_hashes(),
        'helpers': {str(path.relative_to(REPO)): base.sha_file(path) for path in helpers},
        'is_fresh_generation': True, 'historical_report_replay': False, 'new_paid_calls': 0,
        'amendment': case['simulated_human_amendment']}
    base.save(INPUTS / 'manifest.json', plan); print(json.dumps({'prepared': True, 'paid_calls': 0}))


def verify(plan):
    checks = [(REPO / name, sha) for name, sha in plan['helpers'].items()]
    checks += [(DATA / 'case.json', plan['case_sha256']), (REPORT / 'private_eval/rubric.json', plan['rubric_sha256']),
               (ORIGIN, plan['origin_sha256']), (RAW, plan['raw_snapshot_sha256']),
               (INPUTS / 'generate.json', plan['generate_input_sha256']), (Path(plan['image_path']), plan['image_sha256'])]
    if any(base.sha_file(path) != sha for path, sha in checks) or transport.package_hashes() != plan['package']:
        raise ValueError('Frozen plan/image/source/helper drift.')


def run(images):
    base.configure_images(images); plan = base.load_object(INPUTS / 'manifest.json'); verify(plan)
    if base.IMAGES['candidate'] != (Path(plan['image_path']), plan['image_sha256']): raise ValueError('Image differs from freeze.')
    if any(path.is_symlink() for path in (ROOT, *ROOT.parents)): raise ValueError('Fixed ledger root alias rejected.')
    ROOT.mkdir(parents=True, exist_ok=False); plan_sha = base.sha_file(INPUTS / 'manifest.json')
    ledger_path = ROOT / 'control/topic-ledger.json'
    binding = {'profile': NAME, 'case_id': plan['case_id'], 'plan_sha256': plan_sha, 'max_calls': 10,
        'image_sha256': plan['image_sha256'], 'package_sha256': digest(json.dumps(plan['package'], sort_keys=True).encode()),
        'generation_parameters': transport.parameters(), 'policy': POLICY}
    base.save(ROOT / 'campaign-start.json', {'plan': plan, 'plan_sha256': plan_sha})
    def execute(phase, packet):
        verify(plan); directory = ROOT / phase; directory.mkdir(); public = directory / 'public'; public.mkdir()
        base.save(public / 'input.json', packet)
        used = len(base.load_object(ledger_path)['calls']) if ledger_path.exists() else 0
        cap = transport.phase_cap(phase, used); ledger = transport.TopicLedger(ledger_path, binding, phase, cap)
        base.save(directory / 'manifest.json', {'phase': phase, 'actual_attempts_before': used, 'phase_cap': cap,
            'input_sha256': base.sha_file(public / 'input.json'), 'plan_sha256': plan_sha,
            'source_overlay': 'only frozen evo_ma package; no private rubric', 'network': 'none', 'credentials_in_worker': False})
        print(f'START {phase} cap={cap}', flush=True)
        client = transport.Client(base.bound_key(os.environ, 'deepseek'), ledger)
        summary = transport.bridge(transport.worker_command(WORKER, public, Path(plan['image_path'])), packet, client, directory, timeout=1350)
        base.save(directory / 'summary.json', summary); reject_provider_configuration_failure(directory)
        return summary['worker_final']
    result = workflow(base.load_object(DATA / 'case.json'), ROOT, execute)
    current = base.load_object(ledger_path) if ledger_path.exists() else {'calls': []}
    result.update(actual_http_attempts=len(current['calls']), cap=10,
        by_phase={phase: sum(row['metadata']['phase'] == phase for row in current['calls']) for phase in transport.PHASES})
    base.save(ROOT / 'campaign-summary.json', result); base.save(ROOT / 'ledger-after.json', current)
    print(json.dumps(result, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--prepare-source', action='store_true')
    parser.add_argument('--prepare', action='store_true'); parser.add_argument('--images', type=Path)
    args = parser.parse_args()
    if args.prepare_source: prepare_source()
    elif args.prepare and args.images: prepare(args.images)
    elif args.images: run(args.images)
    else: parser.error('Use --prepare-source, --prepare --images, or --images.')


if __name__ == '__main__':
    main()
