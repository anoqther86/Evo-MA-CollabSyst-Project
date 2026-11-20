"""Supplementary injected discovery checks; no network or provider calls.

These are deterministic mechanism observations, never teacher-task success scores.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import socket

import evo_ma.tools.research_search as module
from evo_ma.contracts import BoundToolRequest
from evo_ma.tools.research_search import ResearchSearchTools


REPO = Path('/repo')
TEACHER = Path('/teacher')
OUTPUT = Path('/output/search-rank.json')
NETWORK_ATTEMPTS = []


def deny_network(*args, **kwargs):
    NETWORK_ATTEMPTS.append('attempted_network')
    raise AssertionError('No network is authorized in this offline probe.')


socket.create_connection = deny_network
socket.getaddrinfo = deny_network


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def original_inputs():
    paths = list((REPO / 'src').rglob('*.py')) + list((REPO / 'scripts/local').rglob('*.py'))
    paths += [p for p in TEACHER.rglob('*.md') if '__MACOSX' not in p.parts]
    return {str(p): digest(p) for p in sorted(paths)}


def injected_tool(rows):
    return ResearchSearchTools(backends=[('offline_fixture', lambda query, limit: rows)],
                               fetcher=deny_network, discovery_fetcher=deny_network, use_index=False)


def query(tools, text, domains=None):
    request = BoundToolRequest(request_id='offline-search-rank', run_id='offline-run',
        task_id='offline-task', caller='researcher', scope_id='offline-scope',
        tool_name='search.query', arguments={'query': text, 'max_results': 10, 'domains': domains or []})
    result = tools.execute(request)
    assert result.ok
    assert result.data['network_used'] is False
    assert all(row['source_origin'] == 'injected_discovery' for row in result.data['sources'])
    return result.data


def main():
    before = original_inputs()
    source = REPO / 'src/evo_ma/tools/research_search.py'
    installed_source = Path(module.__file__)
    assert digest(installed_source) == digest(source), 'Installed r6 search code differs from repository.'
    observations = []

    positive_cases = [
        ('hkust', 'HKUST campus AI', {'url': 'https://hkust.edu.hk/news/offline-fixture',
            'title': 'HKUST campus AI research', 'snippet': 'Synthetic ranking fixture, not a real event.'}),
        ('news', 'AI detector assignment reliability', {'url': 'https://news.example.org/offline-fixture',
            'title': 'AI detector assignment reliability', 'snippet': 'Synthetic ranking fixture, not real reporting.'}),
        ('finance', 'US equity investment risk', {'url': 'https://www.sec.gov/offline-fixture',
            'title': 'US equity investment risk', 'snippet': 'Synthetic ranking fixture, not financial advice.'}),
    ]
    for label, text, row in positive_cases:
        result = query(injected_tool([row]), text)
        assert len(result['sources']) == 1
        observations.append({'probe': 'noncoding_domain_positive_' + label, 'query': text,
            'injected_row': row, 'result_count': len(result['sources']),
            'returned_url': result['sources'][0]['url'],
            'preferred_source': result['sources'][0]['preferred_source'],
            'source_origin': result['sources'][0]['source_origin'],
            'network_used': result['network_used'],
            'interpretation': 'This injected public-domain result is eligible; there is no coding-domain-only allowlist.'})

    target, outside = positive_cases[0][2], {**positive_cases[0][2], 'url': 'https://other.example.org/offline-fixture'}
    filtered = query(injected_tool([target, outside]), 'HKUST campus AI', ['hkust.edu.hk'])
    assert [row['url'] for row in filtered['sources']] == [target['url']]
    observations.append({'probe': 'explicit_domain_filter', 'domains': ['hkust.edu.hk'],
        'injected_urls': [target['url'], outside['url']],
        'returned_urls': [row['url'] for row in filtered['sources']],
        'interpretation': 'An explicitly requested domain filter restricts results; unrestricted discovery is different.'})

    expanded = {'url': 'https://example.org/event/42',
        'title': 'Artificial intelligence at Hong Kong University of Science and Technology campus',
        'snippet': 'Synthetic vocabulary-equivalence fixture.'}
    abbreviated = {**expanded, 'title': 'AI HKUST campus'}
    ranker = injected_tool([])
    expanded_rank = ranker._rank([expanded], 'AI HKUST campus', [])
    abbreviated_rank = ranker._rank([abbreviated], 'AI HKUST campus', [])
    assert len(expanded_rank) == 0 and len(abbreviated_rank) == 1
    observations.append({'probe': 'acronym_fullname_pair', 'query': 'AI HKUST campus',
        'full_name_row': expanded, 'abbreviated_row': abbreviated,
        'full_name_result_count': len(expanded_rank), 'abbreviated_result_count': len(abbreviated_rank),
        'abbreviated_relevance_terms_matched': abbreviated_rank[0]['relevance_terms_matched'],
        'interpretation': 'The same synthetic topic survives only after wording uses query abbreviations. This is a lexical-mechanism limitation, not a measured live search failure.'})

    dated = {**positive_cases[0][2], 'published_at': '2022-01-01T00:00:00Z',
        'event_date': '2021-12-15', 'updated_at': '2022-01-03T00:00:00Z'}
    ranked = ranker._rank([dated], 'HKUST campus AI', [])
    result = query(injected_tool([dated]), 'HKUST campus AI')
    retained = [key for key in ('published_at', 'event_date', 'updated_at') if key in result['sources'][0]]
    assert retained == [] and len(ranked) == 1
    assert result['sources'][0]['retrieved_at']
    observations.append({'probe': 'date_metadata_retention', 'injected_dates':
        {key: dated[key] for key in ('published_at', 'event_date', 'updated_at')},
        'ranked_row_keys': sorted(ranked[0]), 'returned_source_keys': sorted(result['sources'][0]),
        'retained_date_keys': retained, 'new_retrieval_timestamp': result['sources'][0]['retrieved_at'],
        'interpretation': 'Ranking/query reconstruct records without backend publication/event dates and add retrieval time. Body-text date reasoning was not tested; no answer was generated.'})

    after = original_inputs()
    assert before == after
    assert len([p for p in before if p.startswith('/teacher/')]) == 10
    assert NETWORK_ATTEMPTS == []
    output = {'schema_version': 1, 'scope': 'offline injected search mechanics only',
        'baseline_commit': '59221215a30e436a8d36634bbb43c1232f5f6902',
        'live_model_calls': 0, 'network_attempts': 0, 'live_teacher_task_runs': 0,
        'semantic_quality_score': None, 'source_implementation_sha256': digest(source),
        'installed_source_matches_repository': True, 'original_input_count': len(before),
        'original_input_hashes': before, 'original_inputs_unchanged': before == after,
        'observations': observations}
    OUTPUT.write_text(json.dumps(output, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'observations': len(observations), 'network_attempts': 0,
        'original_inputs_unchanged': True, 'output': str(OUTPUT)}))


if __name__ == '__main__':
    main()
