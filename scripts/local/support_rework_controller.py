#!/usr/bin/env python3
"""Fresh bounded official-provider comparison; key stays in this controller.

Workers run installed frozen agents without network, credentials or ledgers.
Every actual HTTP attempt reserves first; failed calls and crashes retain cost.
No old profile, ledger, image, report or production module is modified.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import sys
import time
import uuid
import zlib

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'src'))
import httpx
from evo_ma.config import Settings
from evo_ma.contracts import Budget, ModelResult, canonical_json
from evo_ma.providers.budgeted import BudgetLedger, BudgetedModelClient, CallLimits, validated_cache_usage
from evo_ma.providers.profiles import bound_key

CAMPAIGN = 'support-rework-20261119b'
ARMS = ('baseline', 'candidate')
PHASES = ('researcher', 'review-generated')
MODEL = 'deepseek-v4-pro'
INPUT_LIMIT = 128 * 1024
OUTPUT_TOKENS = 4096
LIMITS = CallLimits(max_calls=10, max_reserved_tokens=10*(INPUT_LIMIT+OUTPUT_TOKENS+512), max_input_bytes=INPUT_LIMIT)
IMAGES = {
    'baseline': (Path('/home/aurora/evocollab-sandbox/images/role-b-offline-hardening-r2-python311.sif'),
                 'b29b9f80005806c276b8f3957c329f8d302aaba64563deb66c4087fac9d3a548'),
}


def configure_images(path):
    """Load a controller-owned new immutable image; never a model setting."""
    manifest = load_object(path)
    if set(manifest) != {'candidate_path','candidate_sha256'}:
        raise ValueError('Explicit candidate image and hash required.')
    image = Path(manifest['candidate_path'])
    if (image.parent != Path('/home/aurora/evocollab-sandbox/images') or image.suffix != '.sif'
            or image == IMAGES['baseline'][0] or image.is_symlink()
            or re.fullmatch('[a-f0-9]{64}', manifest['candidate_sha256']) is None):
        raise ValueError('Invalid new candidate snapshot.')
    IMAGES['candidate'] = (image, manifest['candidate_sha256'])


def sha_file(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024*1024), b''):
            value.update(chunk)
    return value.hexdigest()


def load_object(path, limit=2*1024*1024):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Invalid public input file.')
    value = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(value, dict):
        raise ValueError('Public input must be an object.')
    return value


def save(path, value):
    path = Path(path)
    with path.open('x', encoding='utf-8') as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n')


def redact(value, secret):
    if isinstance(value,str):
        return value.replace(secret,'[redacted]') if secret else value
    if isinstance(value,list):
        return [redact(item,secret) for item in value]
    if isinstance(value,dict):
        return {key:redact(item,secret) for key,item in value.items()}
    return value


def parameters():
    return {'model': MODEL, 'response_format': {'type':'json_object'}, 'stream':False,
            'max_tokens':OUTPUT_TOKENS, 'thinking':{'type':'disabled'}, 'temperature':0}


def campaign_binding(case_id, topic_sha):
    return {'profile':CAMPAIGN, 'revision':1, 'case_id':case_id, 'topic_sha256':topic_sha,
            'max_calls':10, 'max_calls_per_arm':6, 'provider':'deepseek',
            'allocation_policy':'research_both_then_review_pool_v1',
            'base_url':'https://api.deepseek.com', 'generation_parameters':parameters(),
            'images':{arm:digest for arm, (_,digest) in IMAGES.items()}}


class TopicLedger(BudgetLedger):
    """All three quotas are checked in the same persisted reservation lock."""
    def __init__(self, path, binding, arm, phase, phase_limit):
        super().__init__(path, LIMITS, binding)
        if (arm not in ARMS or phase not in PHASES or type(phase_limit) is not int
                or not 1 <= phase_limit <= (4 if phase=='researcher' else 2)):
            raise ValueError('Invalid controller phase quota.')
        self.arm, self.phase, self.phase_limit = arm, phase, phase_limit
        self.last_request_id = None

    def reserve(self, reserved_tokens, provider, model, metadata=None):
        expected = {'agent_version':self.arm, 'provider_route':'deepseek', 'generation_parameters':parameters()}
        if (type(reserved_tokens) is not int or reserved_tokens < 1 or provider != 'deepseek'
                or model != MODEL or metadata != expected):
            raise ValueError('Invalid comparison reservation identity.')
        with self._locked():
            data = self._read()
            calls = data['calls']
            for call in calls:
                previous = call.get('metadata', {})
                if (call.get('provider') != 'deepseek' or call.get('model') != MODEL
                        or previous.get('agent_version') not in ARMS or previous.get('phase') not in PHASES
                        or previous.get('provider_route') != 'deepseek'
                        or previous.get('generation_parameters') != parameters()):
                    raise ValueError('Invalid retained comparison reservation.')
            arm_calls = sum(row['metadata']['agent_version'] == self.arm for row in calls)
            phase_calls = sum(row['metadata']['agent_version'] == self.arm and row['metadata']['phase'] == self.phase for row in calls)
            reserved = sum(self._charged_tokens(row) for row in calls)
            if (len(calls) >= 10 or arm_calls >= 6 or phase_calls >= self.phase_limit
                    or reserved + reserved_tokens > self.limits.max_reserved_tokens):
                raise ValueError('Comparison topic, arm or phase quota exhausted.')
            request_id = uuid.uuid4().hex
            calls.append({'request_id':request_id, 'provider':provider, 'model':model,
                'reserved_tokens':reserved_tokens, 'reserved_at_utc':datetime.now(timezone.utc).isoformat(),
                'status':'reserved', 'usage':None, 'metadata':{**metadata, 'phase':self.phase}})
            self._write(data)
            self.last_request_id = request_id
            return request_id

    def telemetry(self, request_id, provider_usage, cache_usage):
        with self._locked():
            data = self._read()
            for call in data['calls']:
                if call['request_id'] == request_id:
                    call['provider_usage'], call['cache_usage'] = provider_usage, cache_usage
                    self._write(data)
                    return
            raise ValueError('Missing telemetry reservation.')


def decode_usage(raw, encoding='identity'):
    """Bounded decompression for numeric usage; unknown on unsupported encoding."""
    if len(raw) > 256*1024:
        return validated_cache_usage(None)
    try:
        if encoding in {'gzip','deflate'}:
            decoder = zlib.decompressobj(16+zlib.MAX_WBITS if encoding=='gzip' else zlib.MAX_WBITS)
            raw = decoder.decompress(raw, 256*1024+1)
            if len(raw)>256*1024 or not decoder.eof or decoder.unused_data:
                return validated_cache_usage(None)
        elif encoding not in {'identity',''}:
            return validated_cache_usage(None)
        body=json.loads(raw)
        return validated_cache_usage(body.get('usage') if isinstance(body,dict) else None)
    except (ValueError,TypeError,RecursionError,zlib.error):
        return validated_cache_usage(None)


class UsageStream(httpx.SyncByteStream):
    """Record only bounded numeric usage, never headers or provider text."""
    def __init__(self, stream, transport, encoding):
        self.stream, self.transport = stream, transport
        self.encoding = encoding
        self.body = bytearray()
        self.complete = False

    def __iter__(self):
        for chunk in self.stream:
            if len(self.body) <= 256*1024:
                self.body.extend(chunk[:max(0, 256*1024+1-len(self.body))])
            yield chunk
        self.complete = True

    def close(self):
        try:
            if self.complete and len(self.body) <= 256*1024:
                self.transport.usage = decode_usage(self.body,self.encoding)
        finally:
            self.stream.close()


class UsageTransport(httpx.BaseTransport):
    def __init__(self, wrapped=None):
        self.wrapped = wrapped or httpx.HTTPTransport(retries=0)
        self.usage = validated_cache_usage(None)

    def handle_request(self, request):
        # Prefer an uncompressed response; still support servers ignoring this.
        request.headers['Accept-Encoding'] = 'identity'
        response = self.wrapped.handle_request(request)
        if response.is_stream_consumed:
            # Mock/local transports can return an already buffered response.
            if len(response.content) <= 256*1024:
                self.usage = decode_usage(response.content)
        else:
            response.stream = UsageStream(response.stream, self,response.headers.get('content-encoding','identity').lower())
        return response

    def close(self):
        self.wrapped.close()


class FixedClient(BudgetedModelClient):
    def __init__(self, key, ledger, *, transport=None):
        settings = Settings(data_dir=ledger.path.parent, mode='real', provider='deepseek',
            model=MODEL, base_url='https://api.deepseek.com', api_key=key,
            max_output_tokens=OUTPUT_TOKENS, timeout_s=60.0)
        super().__init__(settings, ledger.path, limits=LIMITS, credential_provider='deepseek',
            ledger_binding=ledger.binding, generation_profile='legacy', agent_version=ledger.arm)
        self.ledger = ledger
        self._transport_factory = transport
        self.last_cache_usage = validated_cache_usage(None)

    def generation_parameters(self):
        return parameters()

    def generate_json(self, messages, schema, budget):
        # A fresh HTTP transport per call: no hidden retry or connection fallback.
        self.transport = UsageTransport(self._transport_factory)
        self.ledger.last_request_id = None
        result = super().generate_json(messages, schema, budget)
        self.last_cache_usage = self.transport.usage
        if self.ledger.last_request_id is not None:
            self.ledger.telemetry(self.ledger.last_request_id, *self.last_cache_usage)
        return result


def validate_request(packet):
    if not isinstance(packet, dict) or set(packet) != {'type','messages','schema','budget'} or packet['type'] != 'model_request':
        raise ValueError('Invalid worker model protocol.')
    messages, schema = packet['messages'], packet['schema']
    if (not isinstance(messages, list) or not 1 <= len(messages) <= 128 or not isinstance(schema, dict)
            or any(not isinstance(message,dict) or set(message) != {'role','content'}
                   or message['role'] not in {'system','user','assistant'} or not isinstance(message['content'],str)
                   for message in messages)
            or len(canonical_json({'messages':messages,'schema':schema}).encode()) > INPUT_LIMIT):
        raise ValueError('Invalid bounded model input.')
    budget = Budget.model_validate(packet['budget'])
    return messages, schema, budget.model_copy(update={'remaining_seconds':min(60.0,budget.remaining_seconds)})


def worker_command(worker, public_directory, arm):
    image, _ = IMAGES[arm]
    return ['/usr/bin/apptainer','exec','--containall','--cleanenv','--no-eval','--no-home',
        '--no-mount','home,cwd,hostfs,bind-paths','--net','--network','none',
        '--bind',f'{worker}:/runner/worker.py:ro','--bind',f'{public_directory}:/input:ro',
        '--pwd','/tmp',str(image),'python','-I','/runner/worker.py']


def clean_environment():
    return {'PATH':'/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin',
            'HOME':os.path.expanduser('~'),'LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'}


def run_worker(command, packet, client, directory, *, timeout=370.0):
    if client.settings.api_key in canonical_json(packet):
        raise ValueError('Public input contains a credential.')
    started = time.monotonic()
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd='/', env=clean_environment(), start_new_session=True, bufsize=0)
    selector = selectors.DefaultSelector()
    buffers = {'stdout':bytearray(), 'stderr':bytearray()}
    final, calls, total_output = None, 0, 0
    try:
        process.stdin.write((canonical_json(packet)+'\n').encode())
        process.stdin.flush()
        for name in buffers:
            stream = getattr(process,name)
            os.set_blocking(stream.fileno(),False)
            selector.register(stream,selectors.EVENT_READ,name)
        while selector.get_map():
            if time.monotonic()-started > timeout:
                raise TimeoutError('Worker deadline exceeded.')
            for selected,_ in selector.select(0.5):
                chunk = os.read(selected.fd,16384)
                if not chunk:
                    selector.unregister(selected.fileobj)
                    continue
                total_output += len(chunk)
                if total_output > 4*1024*1024:
                    raise ValueError('Worker output limit exceeded.')
                name = selected.data
                buffers[name].extend(chunk)
                if name != 'stdout':
                    continue
                if len(buffers[name]) > 512*1024:
                    raise ValueError('Worker line limit exceeded.')
                while b'\n' in buffers[name]:
                    line,_,rest = buffers[name].partition(b'\n')
                    buffers[name] = bytearray(rest)
                    value = redact(json.loads(line),client.settings.api_key)
                    if value.get('type') == 'final':
                        if final is not None:
                            raise ValueError('Duplicate worker final.')
                        final = value
                        save(directory/'final.json',value)
                        continue
                    if final is not None:
                        raise ValueError('Worker requested a call after final.')
                    messages,schema,budget = validate_request(value)
                    calls += 1
                    save(directory/f'call-{calls:02d}-request.json',value)
                    result = client.generate_json(messages,schema,budget)
                    result = ModelResult.model_validate(redact(result.model_dump(mode='json'),client.settings.api_key))
                    save(directory/f'call-{calls:02d}-result.json',{
                        'request_id':client.ledger.last_request_id,'result':result.model_dump(mode='json'),
                        'provider_usage':client.last_cache_usage[0],'cache_usage':client.last_cache_usage[1]})
                    process.stdin.write((canonical_json(result.model_dump(mode='json'))+'\n').encode())
                    process.stdin.flush()
        process.wait(timeout=2)
        if process.returncode != 0 or final is None or buffers['stdout'].strip():
            raise ValueError('Worker did not finish with a valid final record.')
        return {'ok':True,'worker_final':final,'model_requests':calls,'elapsed_seconds':round(time.monotonic()-started,3)}
    finally:
        if process.poll() is None:
            os.killpg(process.pid,signal.SIGKILL)
            process.wait(timeout=5)
        selector.close()
        for stream in (process.stdin,process.stdout,process.stderr):
            stream.close()
        # Key never entered the worker; still redact defensively at controller boundary.
        text = buffers['stderr'].decode('utf-8',errors='replace').replace(client.settings.api_key,'[redacted]')
        (directory/'worker-stderr.txt').write_text(text,encoding='utf-8')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--topic',type=Path,required=True)
    parser.add_argument('--images',type=Path,required=True)
    parser.add_argument('--input',type=Path,required=True)
    parser.add_argument('--phase',choices=PHASES,required=True)
    parser.add_argument('--arm',choices=ARMS,required=True)
    parser.add_argument('--phase-limit',type=int,required=True)
    parser.add_argument('--run-root',type=Path,required=True)
    parser.add_argument('--worker',type=Path,default=Path(__file__).with_name('support_rework_worker.py'))
    parser.add_argument('--dry-run',action='store_true')
    args = parser.parse_args(argv)
    directory = None
    try:
        configure_images(args.images)
        topic, public = load_object(args.topic), load_object(args.input)
        if args.phase=='researcher' and sha_file(args.input)!=topic.get('researcher_input_sha256'):
            raise ValueError('Frozen Researcher input changed.')
        case_id = topic.get('case_id')
        if not isinstance(case_id,str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',case_id) is None:
            raise ValueError('Invalid case identity.')
        if not 1 <= args.phase_limit <= (4 if args.phase=='researcher' else 2):
            raise ValueError('Invalid phase limit.')
        worker = args.worker.resolve(strict=True)
        root = args.run_root.expanduser().absolute()
        if any(path.is_symlink() for path in (root,*root.parents)):
            raise ValueError('Run root cannot use symbolic aliases.')
        for image,digest in IMAGES.values():
            if image.is_symlink() or sha_file(image) != digest:
                raise ValueError('Frozen worker image mismatch.')
        binding = campaign_binding(case_id,sha_file(args.topic))
        packet = {**public,'case_id':case_id,'arm':args.arm,'phase':args.phase}
        manifest = {'campaign':CAMPAIGN,'case_id':case_id,'arm':args.arm,'phase':args.phase,
            'phase_limit':args.phase_limit,'binding':binding,'input_sha256':sha_file(args.input),
            'worker_sha256':sha_file(worker),'network':'none','credential_in_worker':False}
        if args.dry_run:
            print(json.dumps({'ok':True,'dry_run':True,'manifest':manifest}))
            return 0
        key = bound_key(os.environ,'deepseek')
        if key in canonical_json(packet):
            raise ValueError('Public input contains a credential.')
        target = root/case_id/args.arm/args.phase
        if any(path.is_symlink() for path in (target,*target.parents)):
            raise ValueError('Phase paths cannot use symbolic aliases.')
        target.mkdir(parents=True,exist_ok=False,mode=0o700)
        directory = target
        public_directory = directory/'public-input'
        public_directory.mkdir(mode=0o700)
        save(public_directory/'input.json',packet)
        save(directory/'manifest.json',manifest)
        ledger = TopicLedger(root/case_id/'control'/'topic-ledger.json',binding,args.arm,args.phase,args.phase_limit)
        client = FixedClient(key,ledger)
        summary = run_worker(worker_command(worker,public_directory,args.arm),packet,client,directory)
        summary['http_attempts_total'] = len(ledger._read()['calls'])
        summary['phase_directory'] = str(directory)
        save(directory/'summary.json',summary)
        print(json.dumps({'ok':True,'phase_directory':str(directory),'http_attempts_total':summary['http_attempts_total']}))
        return 0
    except Exception as error:
        # Never print tracebacks, raw exception strings or credential environments.
        result = {'ok':False,'error_type':type(error).__name__,'message':'Comparison phase failed; inspect archived nonsecret evidence.'}
        if directory is not None and directory.is_dir() and not (directory/'controller-error.json').exists():
            save(directory/'controller-error.json',result)
        print(json.dumps(result))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
