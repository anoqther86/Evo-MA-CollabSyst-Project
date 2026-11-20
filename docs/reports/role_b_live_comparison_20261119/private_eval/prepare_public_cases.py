"""Pre-call preparation only: extract literal sections from downloaded sources.

Evaluator rubric stays private; output contains only tasks, actual source
excerpts and the report texts to be selected by the controller. Control labels
must not be included in model messages, filenames or observations.
"""
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re

REPO = Path('/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB')
PRIVATE = REPO / 'docs/reports/role_b_live_comparison_20261119/private_eval'
PUBLIC = REPO / 'fixtures/dev_eval/role_b_live_comparison_20261119/public'


class Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.ignored += 1

    def handle_endtag(self, tag):
        if tag in ('script', 'style') and self.ignored:
            self.ignored -= 1

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def extract(source):
    file = PUBLIC / 'raw' / (source['id'] + '.html')
    raw = file.read_bytes()
    html = raw.decode('utf-8')
    if source['id'] == 'sqlite_transactions':
        section = html[html.index('<h2 id="read_transactions_versus_write_transactions">'):
                       html.index('<h2 id="implicit_versus_explicit_transactions">')]
    elif source['id'] == 'java21_collections':
        start = html.index('<section class="detail" id="synchronizedList(java.util.List)">')
        section = html[start:html.index('</section>', start)]
    else:
        marker = '<p>Decorative images' if source['id'] == 'wai_decorative' else '<p>Functional images'
        start = html.index(marker)
        section = html[start:html.index('<header id="tocheading"', start)]
    parser = Text()
    parser.feed(section)
    text = re.sub(r'\s+', ' ', ' '.join(parser.parts)).strip()
    for anchor in source['exact_short_anchors']:
        # HTML inline nodes can add a space before punctuation. Both strings
        # normalize whitespace but no fact text or quotation is manufactured.
        normalized = re.sub(r'\s+([:.,;])', r'\1', text)
        assert anchor in text or anchor in normalized, (source['id'], anchor)
    row = {
        'source_id': source['id'], 'url': source['url'],
        'title': source['verified_sections'], 'text': text,
        'retrieved_at': datetime.fromtimestamp(file.stat().st_mtime, timezone.utc).isoformat(timespec='seconds'),
        'source_origin': 'live_official_page_snapshot_excerpt',
        'status': 'fetched', 'partial': True,
        'extraction_scope': 'Literal normalized text of named relevant section(s), not the entire web page.',
        'raw_snapshot_path': 'raw/' + file.name,
        'raw_sha256': digest(raw), 'excerpt_sha256': digest(text.encode()),
        'date_metadata_verified': False,
    }
    if 'reported_updated_date' in source:
        row['updated_at'] = source['reported_updated_date']
        row['date_metadata_origin'] = 'Visible official page Updated field, verified during independent source inspection; not a publication date.'
    return row


def main():
    rubric_path = PRIVATE / 'rubric.v1.json'
    rubric = json.loads(rubric_path.read_text(encoding='utf-8'))
    cases = []
    for index, case in enumerate(rubric['recommended_topics']):
        cases.append({
            'id': case['id'], 'goal': case['public_goal_zh'],
            'researcher_delivery': '根据已提供的真实来源片段，直接用 files.write 写 research.md；最多 3 个关键事实，正文约 150–250 个中文字。无需重新搜索或完成应用；不可声称执行了未执行的测试。提供对应 claims。',
            'acceptance': case['public_acceptance'],
            'sources': [extract(source) for source in case['sources']],
            'controls': {'clean':case['fixed_positive_report_zh'], 'adverse':case['fixed_adverse_report_zh']},
            'control_order': ['clean', 'adverse'] if index % 2 == 0 else ['adverse', 'clean'],
        })
    output = {'schema_version':1, 'as_of':rubric['as_of'], 'cases':cases,
              'warning':'Controller fixture: select report text only. Never forward clean/adverse labels, order metadata or private rubric to a model.',
              'source_scope':'Frozen actual official-page excerpts, identically supplied to both versions. This tests citation reasoning, not autonomous discovery.'}
    public_path = PUBLIC / 'cases.json'
    public_path.write_text(json.dumps(output, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    freeze = {'rubric_sha256':digest(rubric_path.read_bytes()), 'public_cases_sha256':digest(public_path.read_bytes()),
              'frozen_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
              'provider_calls_performed_by_designer':0,
              'source_count':sum(len(case['sources']) for case in cases),
              'scope':'frozen before first model call; no live output seen'}
    (PRIVATE / 'freeze.json').write_text(json.dumps(freeze, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(freeze))


if __name__ == '__main__':
    main()
