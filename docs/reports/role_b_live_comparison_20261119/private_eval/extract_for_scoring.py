"""Read-only harvest of observed outputs; does not assign grades or call models."""
import argparse
import json
from pathlib import Path


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('results', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    rows = []
    for final_path in sorted(args.results.rglob('final.json')):
        final = load(final_path)
        directory = final_path.parent
        manifest = load(directory/'manifest.json')
        summary = load(directory/'summary.json') if (directory/'summary.json').is_file() else {}
        calls = []
        for result_path in sorted(directory.glob('call-*-result.json')):
            recorded = load(result_path)
            result = recorded['result']
            calls.append({'file':result_path.relative_to(args.results).as_posix(),
                          'ok':result.get('ok'), 'content':result.get('content'),
                          'error':result.get('error'), 'usage':recorded.get('provider_usage')})
        rows.append({'case_id':manifest['case_id'], 'arm':manifest['arm'], 'phase':manifest['phase'],
                     'phase_path':directory.relative_to(args.results).as_posix(),
                     'final_reply':final.get('reply'), 'accepted_artifact':final.get('artifact'),
                     'model_calls':calls, 'model_requests':summary.get('model_requests'),
                     'events':final.get('events')})
    output = {'scope':'Observed outputs only; private independent scoring still required.', 'rows':rows}
    args.output.write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'rows':len(rows),'output':str(args.output)}))


if __name__ == '__main__':
    main()
