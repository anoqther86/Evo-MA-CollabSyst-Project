"""Resume the same JavaScript topic after an exact zero-paid review replay.

The initial four-call ledger and archived first run remain identifiable. Replay
revalidates real recorded responses; it is not a new model judgment or new spend.
Only revision and a fresh final review may append up to the original ten calls.
"""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import argparse
import json
import os

import v44_js_loop as original
import v44_loop_transport as transport
from evo_ma.agents.requirements import requirement_fingerprint
from evo_ma.contracts import AgentContext, AgentReply, ModelResult, TaskInput

base = original.base; REPO = original.REPO
ARCHIVE = original.REPORT / 'results'
REPORT = original.REPORT / 'resume'
REPLAY = REPORT / 'replay'
INPUTS = REPORT / 'inputs'
ROOT = Path('/home/aurora/evocollab-sandbox/reports/role-b-v44-js-loop-20261120-resume')
LEDGER = original.ROOT / 'control/topic-ledger.json'


class ReplayClient:
    """No network transport, key loading, ledger reservation or invented response."""
    def __init__(self, directory):
        self.directory = Path(directory); self.calls = 0
        self.settings = SimpleNamespace(api_key='offline-replay-only-no-credential')
        self.ledger = SimpleNamespace(last_request_id=None)
        self.last_cache_usage = ({}, {'status': 'unknown'})

    def generate_json(self, messages, schema, budget):
        if self.calls >= 2: raise ValueError('Recorded review has only two responses.')
        index = self.calls + 1
        request = base.load_object(self.directory / f'call-{index:02d}-request.json')
        if messages != request['messages'] or schema != request['schema']:
            raise ValueError('Replay request messages/schema differ from the recorded real request.')
        recorded = base.load_object(self.directory / f'call-{index:02d}-result.json')
        result = ModelResult.model_validate(deepcopy(recorded['result']))
        self.calls += 1
        return result


def assert_prefix(current, predecessor):
    if (len(predecessor['calls']) != 4 or current.get('binding') != predecessor.get('binding')
            or current.get('max_calls') != 10 or current['calls'][:4] != predecessor['calls']):
        raise ValueError('Original four reservations/binding/ten-call cap changed.')
    if len(current['calls']) > 10 or any(row.get('metadata', {}).get('phase') not in {'revise', 'review-final'}
                                        for row in current['calls'][4:]):
        raise ValueError('Unexpected appended phase or quota overrun.')


def verify_first_run(require_four=True):
    record = base.load_object(original.REPORT / 'verification/first-run-archive-integrity.json')
    for row in record['files']:
        if base.sha_file(ARCHIVE / row['path']) != row['sha256']:
            raise ValueError('Immutable first-run archive changed.')
    plan = base.load_object(original.INPUTS / 'manifest.json')
    for name, sha in plan['helpers'].items():
        if base.sha_file(REPO / name) != sha: raise ValueError('Original frozen helper changed.')
    for path, key in [(original.DATA / 'case.json', 'case_sha256'),
                      (original.REPORT / 'private_eval/rubric.json', 'rubric_sha256'),
                      (original.ORIGIN, 'origin_sha256'), (original.RAW, 'raw_snapshot_sha256')]:
        if base.sha_file(path) != plan[key]: raise ValueError('Original frozen input changed.')
    if base.load_object(ARCHIVE / 'campaign-start.json')['plan'] != plan:
        raise ValueError('Initial execution plan changed.')
    predecessor = base.load_object(ARCHIVE / 'ledger-after.json'); current = base.load_object(LEDGER)
    assert_prefix(current, predecessor)
    if require_four and current != predecessor: raise ValueError('Continuation already started or ledger changed.')
    first = base.load_object(ARCHIVE / 'version-1/lineage.json')
    actual = base.load_object(original.ROOT / 'version-1/lineage.json')
    if actual != first or not first['accepted'] or first['artifact_ref']['version'] != 1:
        raise ValueError('Actual accepted initial lineage changed.')
    if base.sha_file(Path(first['path'])) != first['artifact_ref']['sha256']:
        raise ValueError('Initial accepted report changed.')
    return plan, predecessor, first


def replay(images):
    base.configure_images(images); plan, predecessor, first = verify_first_run()
    if base.IMAGES['candidate'] != (Path(plan['image_path']), plan['image_sha256']): raise ValueError('Image mismatch.')
    packet = base.load_object(ARCHIVE / 'review-initial/public/input.json')
    REPLAY.mkdir(parents=True, exist_ok=False); public = REPLAY / 'public'; public.mkdir()
    base.save(public / 'input.json', packet)
    package = transport.package_hashes()
    base.save(REPLAY / 'preflight.json', {'paid_calls': 0, 'original_plan_sha256': base.sha_file(original.INPUTS / 'manifest.json'),
        'packet_sha256': base.sha_file(ARCHIVE / 'review-initial/public/input.json'),
        'predecessor_ledger_sha256': base.sha_file(LEDGER), 'execution_package': package,
        'changed_package_paths': [name for name in set(package) | set(plan['package']) if package.get(name) != plan['package'].get(name)],
        'purpose': 'Revalidate the same two recorded model responses after the source_fact guard fix; no new semantic model judgment.'})
    client = ReplayClient(ARCHIVE / 'review-initial')
    result = transport.bridge(transport.worker_command(original.WORKER, public, Path(plan['image_path'])),
                              packet, client, REPLAY, timeout=120)
    if client.calls != 2: raise ValueError('Expected exact two-stage replay.')
    final = result['worker_final']; reply = AgentReply.model_validate(final['reply'])
    stamp = reply.resume_state.get('requirements_state', {})
    expected = requirement_fingerprint(TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context']))
    if (original.verdict(final) != 'changes_requested' or not reply.payload.issues
            or first['artifact_ref'] not in [ref.model_dump(mode='json') for ref in reply.payload.reviewed_artifacts]
            or stamp.get('fingerprint') != expected):
        raise ValueError('Recorded responses did not yield current, artifact-bound actionable feedback.')
    if base.load_object(LEDGER) != predecessor: raise ValueError('Offline replay altered paid ledger.')
    summary = {'paid_calls': 0, 'replayed_historical_model_responses': 2,
        'historical_response_usage_is_not_new_usage': True, 'actual_validated_verdict': 'changes_requested',
        'reviewed_artifact': first['artifact_ref'], 'requires_fresh_paid_revision_and_final_review': True,
        'execution_package': package, 'final_sha256': base.sha_file(REPLAY / 'final.json')}
    base.save(REPLAY / 'summary.json', summary)
    print(json.dumps({'replay_ok': True, 'paid_calls': 0, 'verdict': 'changes_requested'}))


def prepare(images):
    base.configure_images(images); plan, predecessor, first = verify_first_run()
    image, image_sha = base.IMAGES['candidate']
    if image_sha != plan['image_sha256'] or base.sha_file(image) != image_sha: raise ValueError('Image mismatch.')
    summary = base.load_object(REPLAY / 'summary.json')
    if summary['paid_calls'] != 0 or summary['actual_validated_verdict'] != 'changes_requested' or base.sha_file(REPLAY / 'final.json') != summary['final_sha256']:
        raise ValueError('Validated exact replay missing or changed.')
    if base.sha_file(original.ROOT / 'workspace/research.md') != first['artifact_ref']['sha256']:
        raise ValueError('Current workspace is not the accepted initial file.')
    INPUTS.mkdir(parents=True, exist_ok=False)
    feedback = {'reply': base.load_object(REPLAY / 'final.json')['reply'],
        'reviewed_sha256': first['artifact_ref']['sha256'], 'reviewed_version': 1}
    feedback['reply_sha256'] = original.digest(json.dumps(feedback['reply'], ensure_ascii=False, sort_keys=True).encode())
    base.save(INPUTS / 'actual-feedback.json', feedback)
    case = base.load_object(original.DATA / 'case.json')
    base.save(INPUTS / 'revise.json', original.packet_for(case, 'revise', artifact=first, feedback=feedback))
    (INPUTS / 'predecessor-ledger.json').write_bytes(LEDGER.read_bytes())
    helpers = [Path(__file__), REPO / 'tests/evaluation/test_v44_js_resume.py']
    resume = {'created_at': datetime.now(timezone.utc).isoformat(), 'old_actual_calls': 4, 'total_cap_unchanged': 10,
        'original_plan_sha256': base.sha_file(original.INPUTS / 'manifest.json'),
        'original_binding_meaning': 'Original four-call execution retains its initial candidate binding; this manifest records the candidate for only appended revise/final phases.',
        'replay_summary_sha256': base.sha_file(REPLAY / 'summary.json'), 'replay_final_sha256': base.sha_file(REPLAY / 'final.json'),
        'revision_input_sha256': base.sha_file(INPUTS / 'revise.json'), 'feedback_sha256': base.sha_file(INPUTS / 'actual-feedback.json'),
        'predecessor_ledger_sha256': base.sha_file(LEDGER), 'image_path': str(image), 'image_sha256': image_sha,
        'initial_artifact_sha256': first['artifact_ref']['sha256'], 'execution_package': transport.package_hashes(),
        'generation_parameters': transport.parameters(), 'revise_max': 4, 'final_review_reserved': 2,
        'provider_timeout_s': 300, 'no_new_topic_or_budget_reset': True, 'no_further_replay_or_phase_retry': True,
        'helpers': {str(path.relative_to(REPO)): base.sha_file(path) for path in helpers}}
    base.save(INPUTS / 'manifest.json', resume)
    print(json.dumps({'prepared': True, 'paid_calls': 0, 'remaining_original_cap': 6}))


def verify_resume(plan):
    old, predecessor, first = verify_first_run(require_four=False)
    checks = [(REPO / name, sha) for name, sha in plan['helpers'].items()]
    checks += [(original.INPUTS / 'manifest.json', plan['original_plan_sha256']),
        (REPLAY / 'summary.json', plan['replay_summary_sha256']), (REPLAY / 'final.json', plan['replay_final_sha256']),
        (INPUTS / 'revise.json', plan['revision_input_sha256']), (INPUTS / 'actual-feedback.json', plan['feedback_sha256']),
        (INPUTS / 'predecessor-ledger.json', plan['predecessor_ledger_sha256']), (Path(plan['image_path']), plan['image_sha256'])]
    if any(base.sha_file(path) != sha for path, sha in checks) or transport.package_hashes() != plan['execution_package']:
        raise ValueError('Continuation freeze changed.')
    if base.load_object(INPUTS / 'predecessor-ledger.json') != predecessor: raise ValueError('Original four records changed.')
    return old, predecessor, first


def run(images):
    base.configure_images(images); plan = base.load_object(INPUTS / 'manifest.json')
    old, predecessor, first = verify_resume(plan)
    if base.load_object(LEDGER) != predecessor or base.IMAGES['candidate'] != (Path(plan['image_path']), plan['image_sha256']):
        raise ValueError('Continuation already started or image changed.')
    if any(path.is_symlink() for path in (ROOT, *ROOT.parents)): raise ValueError('Root aliases forbidden.')
    ROOT.mkdir(parents=True, exist_ok=False); plan_sha = base.sha_file(INPUTS / 'manifest.json')
    base.save(ROOT / 'campaign-start.json', {'plan': plan, 'plan_sha256': plan_sha, 'original_four_call_rows': predecessor['calls']})
    def execute(phase, packet):
        verify_resume(plan); directory = ROOT / phase; directory.mkdir(); public = directory / 'public'; public.mkdir()
        base.save(public / 'input.json', packet)
        current = base.load_object(LEDGER); assert_prefix(current, predecessor)
        cap = transport.phase_cap(phase, len(current['calls']))
        ledger = transport.TopicLedger(LEDGER, predecessor['binding'], phase, cap)
        base.save(directory / 'manifest.json', {'phase': phase, 'input_sha256': base.sha_file(public / 'input.json'),
            'resume_plan_sha256': plan_sha, 'actual_topic_attempts_before': len(current['calls']), 'phase_cap': cap,
            'execution_package': plan['execution_package'], 'original_binding_retained': True, 'network': 'none'})
        print(f'START resumed {phase} cap={cap}', flush=True)
        client = transport.Client(base.bound_key(os.environ, 'deepseek'), ledger)
        result = transport.bridge(transport.worker_command(original.WORKER, public, Path(plan['image_path'])),
                                  packet, client, directory, timeout=1350)
        base.save(directory / 'summary.json', result); original.reject_provider_configuration_failure(directory)
        assert_prefix(base.load_object(LEDGER), predecessor)
        return result['worker_final']
    packet = base.load_object(INPUTS / 'revise.json'); revised = execute('revise', packet)
    second = original.deliver(original.ROOT, revised, packet, first)
    outcome = {'actual_rework_loop': False, 'outcome': 'revision_not_accepted', 'replay_paid_calls': 0,
               'initial_feedback_origin': 'Exact original real responses revalidated after source_fact guard correction.'}
    if second:
        # Same artifact and original workspace, guarded by the actual v1 predecessor.
        base.save(ROOT / 'accepted-version-2-lineage.json', second)
        (ROOT / 'accepted-version-2-research.md').write_bytes(Path(second['path']).read_bytes())
        final_packet = original.packet_for(base.load_object(original.DATA / 'case.json'), 'review-final', artifact=second)
        final = execute('review-final', final_packet)
        complete = original.verdict(final) == 'pass' and second['bytes_changed']
        outcome.update(final_accepted=True, final_verdict=original.verdict(final), changed_bytes=second['bytes_changed'],
            actual_rework_loop=complete, final_artifact=second['artifact_ref'], independent_grade_required=True,
            outcome='accepted_loop_pending_independent_grade' if complete else 'final_review_or_revision_incomplete')
    current = base.load_object(LEDGER); assert_prefix(current, predecessor)
    outcome.update(original_four_entries_preserved=True, actual_topic_http_attempts=len(current['calls']),
                   new_http_attempts=len(current['calls']) - 4, total_cap=10)
    base.save(ROOT / 'ledger-after.json', current); base.save(ROOT / 'campaign-summary.json', outcome)
    print(json.dumps(outcome, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--replay', action='store_true')
    parser.add_argument('--prepare', action='store_true'); parser.add_argument('--images', type=Path, required=True)
    args = parser.parse_args()
    if args.replay: replay(args.images)
    elif args.prepare: prepare(args.images)
    else: run(args.images)


if __name__ == '__main__':
    main()
