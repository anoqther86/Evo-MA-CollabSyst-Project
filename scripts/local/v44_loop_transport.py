"""Bounded v4.4 transport and network-free exact-source-overlay worker bridge."""
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import FunctionType
import uuid

import support_rework_controller as base

REPO = Path(__file__).resolve().parents[2]
TIMEOUT = 300.0
OUTPUT_TOKENS = 16384
LIMITS = base.CallLimits(max_calls=10,
    max_reserved_tokens=10 * (base.INPUT_LIMIT + OUTPUT_TOKENS + 512), max_input_bytes=base.INPUT_LIMIT)
PHASES = ('generate', 'review-initial', 'revise', 'review-final')
FUTURE = {'generate': 6, 'review-initial': 4, 'revise': 2, 'review-final': 0}
MAXIMUM = {'generate': 4, 'review-initial': 2, 'revise': 4, 'review-final': 2}


def parameters():
    return {'model': base.MODEL, 'response_format': {'type': 'json_object'}, 'stream': False,
            'max_tokens': OUTPUT_TOKENS, 'thinking': {'type': 'enabled'}, 'reasoning_effort': 'low'}


def phase_cap(phase, used):
    if phase not in PHASES or type(used) is not int or not 0 <= used <= 10:
        raise ValueError('Invalid phase/reservation total.')
    cap = min(MAXIMUM[phase], 10 - used - FUTURE[phase])
    if cap < 1:
        raise ValueError('Reserved later-phase capacity cannot be consumed.')
    return cap


class TopicLedger(base.TopicLedger):
    def __init__(self, path, binding, phase, phase_limit=None):
        base.BudgetLedger.__init__(self, path, LIMITS, binding)
        if phase not in PHASES:
            raise ValueError('Unknown phase.')
        self.arm, self.phase = 'candidate', phase
        self.phase_limit = MAXIMUM[phase] if phase_limit is None else phase_limit
        if type(self.phase_limit) is not int or not 1 <= self.phase_limit <= MAXIMUM[phase]:
            raise ValueError('Invalid phase limit.')
        self.last_request_id = None

    def reserve(self, reserved_tokens, provider, model, metadata=None):
        expected = {'agent_version': 'candidate', 'provider_route': 'deepseek', 'generation_parameters': parameters()}
        if type(reserved_tokens) is not int or reserved_tokens < 1 or provider != 'deepseek' or model != base.MODEL or metadata != expected:
            raise ValueError('Fixed request identity changed.')
        with self._locked():
            data = self._read(); calls = data['calls']
            for row in calls:
                meta = row.get('metadata', {})
                if (row.get('provider') != provider or row.get('model') != model or meta.get('phase') not in PHASES
                        or {key: meta.get(key) for key in expected} != expected):
                    raise ValueError('Retained request identity changed.')
            if (len(calls) + 1 + FUTURE[self.phase] > 10
                    or sum(row['metadata']['phase'] == self.phase for row in calls) >= self.phase_limit
                    or sum(self._charged_tokens(row) for row in calls) + reserved_tokens > self.limits.max_reserved_tokens):
                raise ValueError('Fixed ten-attempt/phase budget exhausted.')
            request_id = uuid.uuid4().hex
            calls.append({'request_id': request_id, 'provider': provider, 'model': model,
                'reserved_tokens': reserved_tokens, 'reserved_at_utc': datetime.now(timezone.utc).isoformat(),
                'status': 'reserved', 'usage': None, 'metadata': {**expected, 'phase': self.phase}})
            self._write(data); self.last_request_id = request_id
            return request_id


class Client(base.FixedClient):
    def __init__(self, key, ledger, *, transport=None):
        super().__init__(key, ledger, transport=transport)
        self.settings = replace(self.settings, max_output_tokens=OUTPUT_TOKENS, timeout_s=TIMEOUT)
        self.limits = LIMITS

    def generation_parameters(self):
        return parameters()


def validate_request(packet):
    messages, schema, _ = base.validate_request(packet)
    budget = base.Budget.model_validate(packet['budget'])
    return messages, schema, budget.model_copy(update={'remaining_seconds': min(TIMEOUT, budget.remaining_seconds)})


bridge = FunctionType(base.run_worker.__code__, {**base.run_worker.__globals__, 'validate_request': validate_request},
                      name='v44_bridge', argdefs=base.run_worker.__defaults__)
bridge.__kwdefaults__ = dict(base.run_worker.__kwdefaults__ or {})


def worker_command(worker, public_directory, image):
    bootstrap = ("import sys,runpy;sys.path.insert(0,'/candidate');import evo_ma;"
                 "assert evo_ma.__file__=='/candidate/evo_ma/__init__.py';"
                 "runpy.run_path('/runner/worker.py',run_name='__main__')")
    return ['/usr/bin/apptainer', 'exec', '--containall', '--cleanenv', '--no-eval', '--no-home',
        '--no-mount', 'home,cwd,hostfs,bind-paths', '--net', '--network', 'none',
        '--bind', f'{worker}:/runner/worker.py:ro', '--bind', f'{public_directory}:/input:ro',
        '--bind', f'{REPO / "src/evo_ma"}:/candidate/evo_ma:ro', '--pwd', '/tmp',
        str(image), 'python', '-I', '-c', bootstrap]


def package_hashes():
    return {str(path.relative_to(REPO)): base.sha_file(path)
            for path in sorted((REPO / 'src/evo_ma').rglob('*.py'))}
