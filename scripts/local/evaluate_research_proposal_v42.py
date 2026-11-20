#!/usr/bin/env python3
"""One paid critique of a preserved actual proposal; never a full-task rerun.

The controller copies only the original public role input and accepted candidate
into a read-only mount. The fixed image makes one call on the shared 50-call
ledger. No private rubric or expected answer is projected to the model.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time


def worker():
    import os
    from evo_ma.agents.researcher.proposal_audit import (
        ProposalAuditRejected, ProposalAuditUnavailable, audit_proposal)
    from evo_ma.contracts import AgentContext, TaskInput, validate_reply
    from evo_ma.providers.profiles import build_client, select_profile
    from evo_ma.role_b import _redact_credential

    source = Path('/input/candidate.json')
    if source.stat().st_size > 1024 * 1024:
        raise ValueError('Bounded public candidate input required.')
    data = json.loads(source.read_text())
    task, context = TaskInput.model_validate(data['task']), AgentContext.model_validate(data['context'])
    reply = validate_reply(data['proposal'], task, context)
    if task.assigned_agent != 'researcher' or reply.kind != 'tool' or reply.payload.tool_name != 'files.write':
        raise ValueError('Only an actual research write proposal can be critiqued.')
    client = build_client(select_profile('deepseek', 'v4', 'research-recovery-v42'), os.environ, Path('/control'))
    logs = []
    output = {'mode': 'audit_only', 'role_completed': False}
    try:
        stamp = audit_proposal(reply, task, context, model=client, log=lambda event, data: logs.append({'event': event, **data}),
                               started=time.monotonic(), rejected_cache={}, max_attempts=1)
        output.update(status='accepted', stamp=stamp)
    except ProposalAuditRejected as error:
        output.update(status='rejected', judgment=error.judgment)
    except ProposalAuditUnavailable as error:
        output.update(status='unavailable', reason=error.reason)
    output.update(audits=logs, usage=client.usage.model_dump(mode='json'), cache_usage=client.cache_usage)
    print(json.dumps(_redact_credential(output), ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker', action='store_true')
    parser.add_argument('--role-directory', type=Path)
    parser.add_argument('--step', type=int)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    if args.worker:
        if args.role_directory or args.step or args.output:
            parser.error('Worker input is fixed to its read-only mount.')
        return worker()
    if args.role_directory is None or args.output is None or args.step is None or not 1 <= args.step <= 16:
        parser.error('Controller needs an original role directory, step 1..16 and a fresh output.')
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import evaluate_research_recovery_v42 as recovery
    from run_role_b import _inside_root, capture_bounded, launcher_environment

    recovery.configure()
    app = recovery.application
    prefix = args.role_directory / f'step-{args.step:02d}'
    paths = {kind: app.input_file(str(prefix) + suffix, checkpoint=True, max_bytes=2_000_000)
             for kind, suffix in [('input', '-case.json'), ('result', '-result.json'), ('receipt', '-tool.json')]}
    prior_manifest = app.old.read_json(app.input_file(args.role_directory.parent / 'manifest.json', checkpoint=True, max_bytes=2_000_000))
    if prior_manifest.get('freeze_status') != 'verified_unchanged':
        raise ValueError('Only a preserved verified original run can be used.')
    original = app.old.read_json(paths['input'])
    result = app.old.read_json(paths['result'])
    role_output = json.loads(result.get('stdout', '{}'))
    proposal = role_output.get('reply', {})
    if (result.get('ok') is not True or role_output.get('ok') is not True or proposal.get('kind') != 'tool'
            or proposal.get('payload', {}).get('tool_name') != 'files.write'):
        raise ValueError('A successful original accepted write candidate is required.')
    receipt = app.old.read_json(paths['receipt'])
    content_hash = hashlib.sha256(proposal['payload']['arguments']['content'].encode()).hexdigest()
    receipt_data = receipt.get('data', {})
    original_checkpoint = app.old.read_json(app.input_file(args.role_directory / 'checkpoint.json', checkpoint=True, max_bytes=2_000_000))
    witnessed = any(ob.get('type') == 'tool' and ob.get('status') in {'ok', 'success'}
        and ob.get('request_id') == receipt.get('request_id') and ob.get('payload') == receipt
        for ob in original_checkpoint.get('state', {}).get('context', {}).get('observations', []))
    if (receipt.get('ok') is not True or receipt_data.get('sha256') != content_hash
            or receipt_data.get('tool_name') != 'files.write'
            or receipt_data.get('path') != proposal['payload']['arguments'].get('path') or not witnessed):
        raise ValueError('Candidate differs from the actual original written report.')
    candidate = {**original, 'proposal': proposal}
    output = app._new_output(args.output)
    inputs, work = output / 'input', output / 'work'
    inputs.mkdir(mode=0o700)
    work.mkdir(mode=0o700)
    app.old.write_json(inputs / 'candidate.json', candidate)
    (inputs / 'audit.py').write_bytes(Path(__file__).read_bytes())
    for path in inputs.iterdir():
        path.chmod(0o400)
    control = _inside_root(recovery.LEDGER.parent)
    freeze = recovery.frozen_state()
    manifest = {'created_at': datetime.now(timezone.utc).isoformat(), 'mode': 'audit_only',
        'profile': recovery.PROFILE, 'private_answers_projected': False, 'full_task_rerun': False,
        'original_image_sha256': prior_manifest['freeze']['image_sha256'], 'freeze': freeze,
        'freeze_status': 'pending', 'input_files': {key: {'path': str(path), 'sha256': app.old.digest(path.read_bytes())}
            for key, path in paths.items()}}
    app.old.write_json(output / 'manifest.json', manifest)
    app.old.write_json(output / 'ledger-before.json', app.old.read_json(recovery.LEDGER))
    command = ['/usr/bin/apptainer', 'exec', '--containall', '--cleanenv', '--no-eval', '--no-home',
        '--no-mount', 'home,cwd,hostfs,bind-paths', '--pwd', '/work', '--bind', f'{inputs}:/input:ro',
        '--bind', f'{work}:/work:rw', '--bind', f'{control}:/control:rw',
        '--bind', '/sys/fs/cgroup:/sys/fs/cgroup:ro', '--bind', '/etc/resolv.conf:/etc/resolv.conf:ro',
        '--cpus', '1', '--memory', '512M', '--memory-swap', '512M', '--pids-limit', '64',
        str(recovery.IMAGE), 'python', '-I', '/input/audit.py', '--worker']
    result = app.old.clean(capture_bounded(command, launcher_environment(True, 'deepseek'), timeout=75.0))
    app.old.write_json(output / 'result.json', result)
    try:
        if (result.get('ok') is not True or result.get('status') != 'OK'
                or result.get('exit_code') != 0 or result.get('truncated')):
            raise ValueError('Worker did not finish successfully.')
        outcome = json.loads(result.get('stdout', '{}'))
        if not isinstance(outcome, dict) or outcome.get('mode') != 'audit_only' or outcome.get('role_completed') is not False:
            raise ValueError('Invalid audit-only result.')
    except ValueError:
        outcome = {'status': 'worker_failed', 'mode': 'audit_only', 'role_completed': False}
    app.old.write_json(output / 'outcome.json', outcome)
    if freeze != recovery.frozen_state():
        raise RuntimeError('Frozen inputs changed during the audit-only call.')
    manifest['freeze_status'] = 'verified_unchanged'
    app.old.write_json(output / 'manifest.json', manifest)
    app.old.write_json(output / 'ledger-after.json', app.old.read_json(recovery.LEDGER))
    print(json.dumps({'output': str(output), 'status': outcome.get('status'), 'usage': outcome.get('usage')}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
