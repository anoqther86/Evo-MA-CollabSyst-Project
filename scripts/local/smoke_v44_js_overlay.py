"""Real isolated worker/overlay transport smoke; scripted errors, zero paid calls."""
import argparse
import json
from pathlib import Path

import httpx
import v44_js_loop as run
import v44_loop_transport as transport


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('--images', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True); args = parser.parse_args()
    run.base.configure_images(args.images); image, image_sha = run.base.IMAGES['candidate']
    if run.base.sha_file(image) != image_sha: raise ValueError('Image mismatch.')
    directory = args.output; directory.mkdir(parents=True, exist_ok=False)
    public = directory / 'public'; public.mkdir()
    packet = run.packet_for(run.base.load_object(run.DATA / 'case.json'), 'generate')
    run.base.save(public / 'input.json', packet)
    attempts = []
    def answer(request):
        body = json.loads(request.content)
        assert body['max_tokens'] == 16384 and request.extensions['timeout']['read'] == 300
        attempts.append(True)
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"invalid_offline_fixture":true}'},
            'finish_reason': 'stop'}], 'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15}})
    ledger = transport.TopicLedger(directory / 'mock-only-ledger.json', {'profile': 'offline-overlay-smoke'}, 'generate')
    client = transport.Client('offline-only-no-real-key', ledger, transport=httpx.MockTransport(answer))
    result = transport.bridge(transport.worker_command(run.WORKER, public, image), packet, client, directory, timeout=90)
    assert result['worker_final']['reply']['kind'] == 'fail'
    assert len(attempts) == 2 and not result['worker_final']['actual_delivery_performed']
    summary = {'paid_calls': 0, 'mock_http_attempts': len(attempts), 'candidate_image_sha256': image_sha,
        'source_package': transport.package_hashes(), 'network': 'none', 'worker_received_credentials': False,
        'real_isolated_worker_started': True, 'invalid_author_output_rejected': True,
        'scope': 'Overlay/import/bridge/bounded repair mechanics only; not accepted-write or semantic-quality evidence.'}
    run.base.save(directory / 'smoke-summary.json', summary)
    print(json.dumps({'ok': True, 'paid_calls': 0, 'mock_http_attempts': 2}))


if __name__ == '__main__':
    main()
