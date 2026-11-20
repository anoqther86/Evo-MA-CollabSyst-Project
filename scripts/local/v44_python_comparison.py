"""Paired Python citation experiment. The historical bad report is real.

The two short controls differ only in the scope of one assertion. No expected
verdict, previous review or private scoring material enters the worker.
"""
import argparse
import json
import os
from pathlib import Path

import closed_loop_run as history
from evo_ma.agents.reviewer.report_registry import report_registry
from evo_ma.contracts import AgentContext, TaskInput

REPO = history.REPO
SOURCE_PACK = history.DATA / 'cases.json'
OLD_REPORT = history.REPORT / 'results/python_named_temporary_file/version-1/research.md'
EXPECTED_ORIGINAL = '3d84990641dcae40f9059ee4afdb0c3e52988135981849ebe14332ce301a56b7'
OUT = REPO / 'docs/reports/role_b_v44/python'
INPUTS = OUT / 'inputs'
PHASES = ('sample-a', 'sample-b', 'sample-c', 'author')
IMAGE_MANIFEST = REPO / 'docs/reports/role_b_closed_loop_20261119d/candidate-image.json'


def inputs():
    pack = history.base.load_object(SOURCE_PACK)
    case = next(case for case in pack['cases'] if case['id'] == 'python_named_temporary_file')
    if history.base.sha_file(OLD_REPORT) != EXPECTED_ORIGINAL:
        raise ValueError('Archived report differs from v4.3.')
    INPUTS.mkdir(parents=True, exist_ok=False)
    lines = OLD_REPORT.read_text(encoding='utf-8').splitlines()
    original = lines[8]
    narrow = original.replace('文件不会被自动删除', '关闭文件时不会删除该文件')
    assert narrow != original
    own_quote = lines[lines.index('- **C3** (行 9) → S1') + 1]
    source = next(line for line in lines if line.startswith('- S1:'))
    control = ('## Research findings\n\n{statement}\n' + lines[9] +
               '\n\n## Research handoff\n\nStatus: COMPLETE\n\n## 证据\n\n'
               '- **C1** (行 3) → S1\n' + own_quote + '\n  - 条件: delete=False。\n\n' +
               source + '\n\n原文匹配只核验出处，不证明语义支持。\n')
    focused = {**case, 'goal': '用 Python 3.12 官方资料简述在 delete=False 时 delete_on_close 的作用和关闭文件时的行为。',
               'acceptance': ['回答参数关系以及关闭时的行为。', '每条完整声明均需有其自身连续引文支持。']}
    for label, text, task in [('sample-a', narrow, focused), ('sample-b', None, case),
                              ('sample-c', original, focused)]:
        path = INPUTS / (label + '.md')
        path.write_bytes(OLD_REPORT.read_bytes() if text is None else control.format(statement=text).encode())
        packet = history.task_context(task, 'reviewer', pack['as_of'], artifact={
            'path': str(path), 'artifact_ref': {'artifact_id': 'research-brief', 'version': 1,
                'sha256': history.base.sha_file(path), 'media_type': 'text/markdown'}})
        packet.update(phase='review-regression')
        packet['task']['run_id'] = 'v44-python'
        packet['context']['remaining_budget']['remaining_seconds'] = 1200
        registry = report_registry(TaskInput.model_validate(packet['task']), AgentContext.model_validate(packet['context']))
        if registry['status'] != 'ready' or any(not any(pair['quote'] in s['text'] for s in case['sources'])
                                               for pair in registry['pairs']):
            raise ValueError('Incomplete report/source binding.')
        history.base.save(INPUTS / (label + '.json'), packet)
    packet = history.task_context(case, 'researcher', pack['as_of'])
    packet.update(phase='generate')
    packet['task']['run_id'] = 'v44-python'
    packet['context']['remaining_budget']['remaining_seconds'] = 1200
    history.base.save(INPUTS / 'author.json', packet)
    history.base.save(INPUTS / 'manifest.json', {p.name: history.base.sha_file(p) for p in INPUTS.iterdir()})


def run():
    import v44_loop_transport as transport
    base = history.base
    manifest = base.load_object(INPUTS / 'manifest.json')
    if any(base.sha_file(INPUTS / name) != digest for name, digest in manifest.items()):
        raise ValueError('Public comparison inputs changed.')
    directory = OUT / 'results'
    directory.mkdir(exist_ok=False)
    image = base.load_object(IMAGE_MANIFEST)
    if base.sha_file(Path(image['candidate_path'])) != image['candidate_sha256']:
        raise ValueError('Base image mismatch.')
    package = {p.relative_to(REPO).as_posix(): base.sha_file(p) for p in (REPO / 'src/evo_ma').rglob('*.py')}
    binding = {'profile': 'v44-python', 'topic': 'python_named_temporary_file',
               'inputs': base.sha_file(INPUTS / 'manifest.json'), 'source': history.digest(json.dumps(package, sort_keys=True).encode()),
               'image': image['candidate_sha256'], 'max_calls': 10}
    base.save(directory / 'manifest.json', {'binding': binding, 'source_files': package, 'generation': transport.parameters(),
                                            'worker_sha256': base.sha_file(history.WORKER), 'paid_calls_before_run': 0})
    limits = base.CallLimits(max_calls=10, max_reserved_tokens=10*(base.INPUT_LIMIT+16384+512),
                             max_input_bytes=base.INPUT_LIMIT)
    class Ledger(base.TopicLedger):
        def __init__(self):
            base.BudgetLedger.__init__(self, directory / 'topic-ledger.json', limits, binding)
            self.arm = 'candidate'

        def reserve(self, reserved_tokens, provider, model, metadata=None):
            ident = base.BudgetLedger.reserve(self, reserved_tokens, provider, model,
                                              {**metadata, 'phase': self.phase})
            self.last_request_id = ident
            return ident
    ledger = Ledger()
    for phase in PHASES:
        if any(base.sha_file(REPO / name) != digest for name, digest in package.items()):
            raise ValueError('Candidate changed during the experiment.')
        current = directory / phase
        current.mkdir()
        public = current / 'public'
        public.mkdir()
        packet = base.load_object(INPUTS / (phase + '.json'))
        base.save(public / 'input.json', packet)
        ledger.phase = phase
        client = transport.Client(base.bound_key(os.environ, 'deepseek'), ledger)
        print(f'Start {phase}', flush=True)
        result = transport.bridge(transport.worker_command(history.WORKER, public, Path(image['candidate_path'])),
                                  packet, client, current, timeout=1350)
        final = result['worker_final']
        if phase == 'author' and final.get('artifact'):
            (current / 'research.md').write_bytes(final['artifact']['text'].encode())
        history.reject_provider_configuration_failure(current)
        print(phase, final['reply']['kind'], final['reply']['payload'].get('verdict'), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare', action='store_true')
    args = parser.parse_args()
    inputs() if args.prepare else run()
