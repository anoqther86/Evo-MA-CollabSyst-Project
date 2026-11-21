"""Separate declared HTML runtime resources from factual source references.

This is a citation-inventory helper, not an HTML sanitizer or browser validator.
Only known resource attributes are excluded; visible text and links remain data
requiring normal source checks. Unknown constructs fall back conservatively.
"""
from html import unescape
from html.parser import HTMLParser
import re

from evo_ma.agents.evidence import quote_matches, source_evidence
from .agent import _ref_key, _refs_in_data
from .report_registry import _ENTRY, report_registry
from .v2 import URL_PATTERN, _read_evidence

HTML_MEDIA = frozenset({'text/html', 'application/xhtml+xml'})
RESOURCE_ATTRIBUTES = {
    'script': {'src'}, 'img': {'src', 'srcset'}, 'source': {'src', 'srcset'},
    'video': {'src', 'poster'}, 'audio': {'src'}, 'track': {'src'},
}


def _urls(text):
    return {unescape(url.rstrip('.,;`')).rstrip('.,;`') for url in URL_PATTERN.findall(text)}


def document_reference_urls(text):
    """Exclude literal code syntax, keeping actual visible evidence references.

    Escaped HTML tags are displayed examples, not rendered citation links. Only
    URLs inside their tags are excluded; adjacent quote prose and explicit source
    labels remain eligible. Raw HTML links outside code retain their usual role.
    """
    visible=[]
    explicit=set()
    fence=None
    for line in text.splitlines(keepends=True):
        marker=re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$',line)
        if fence:
            if marker and marker[1][0]==fence[0] and len(marker[1])>=len(fence) and not marker[2].strip():
                fence=None
            continue
        if marker:
            fence=marker[1]
            continue
        if re.match(r'^\s*(?:[-*]\s*)?(?:sources?|references?|来源|参考(?:文献|资料)?)[：:]',line,re.IGNORECASE):
            explicit.update(_urls(line))
        # Match a complete inline-code delimiter pair, not an arbitrary quote.
        line=re.sub(r'(`+)(?!`)(.+?)(?<!`)\1(?!`)', ' ', line)
        # Escape syntax is unambiguous even inside a source's quoted code sample.
        line=re.sub(r'&lt;/?[A-Za-z][^\n]*?&gt;', ' ', line, flags=re.IGNORECASE)
        visible.append(line)
    return _urls(''.join(visible)) | explicit


class _HTMLReferences(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.references = set()

    def handle_starttag(self, tag, attrs):
        rels = {value.lower() for key, value in attrs if key == 'rel' and value}
        stylesheet = tag == 'link' and any('stylesheet' in value.split() for value in rels)
        for key, value in attrs:
            if value is None:
                continue
            if key in RESOURCE_ATTRIBUTES.get(tag, set()) or stylesheet and key == 'href':
                continue
            # alt/title/data attributes may carry claims; anchors remain citations.
            self.references.update(_urls(value))

    handle_startendtag = handle_starttag

    def handle_data(self, data):
        # Keep inline script/style data conservative; only explicit resource
        # attributes above have a sufficiently clear role to exclude.
        self.references.update(_urls(data))

    def handle_comment(self, data):
        self.references.update(_urls(data))

    def handle_decl(self, decl):
        self.references.update(_urls(decl))


def html_reference_urls(text):
    parser = _HTMLReferences()
    try:
        parser.feed(text)
        parser.close()
    except (ValueError, AssertionError):
        return _urls(text)
    return parser.references


def artifact_citation_urls(task, context):
    refs = {_ref_key(ref): ref for ref in task.inputs}
    reads, _ = _read_evidence(task.inputs, context)
    found = set()
    registry = report_registry(task, context)
    sources = source_evidence(context)
    for receipt, _ in reads:
        bound = [refs[key] for key in _refs_in_data(receipt.data) if key in refs]
        text = receipt.data['text']
        # Mixed-type/multi-ref read cannot safely omit anything as HTML assets.
        if bound and all(ref.media_type in HTML_MEDIA for ref in bound):
            found.update(html_reference_urls(text))
        else:
            if registry['status'] == 'ready' and len(bound) == 1:
                # A URL inside a literal quote belongs to the quoted source.
                # Other occurrences in claims, conditions and explicit reference
                # lists still establish independent report citations.
                quoted = {pair['claim_id']: pair['quote'] for pair in registry['pairs']
                          if pair['report_sha256'] == bound[0].sha256 and any(
                              not source.partial and pair['source_url'] in source.urls
                              and quote_matches(pair['quote'], source.text) for source in sources)}
                lines = text.splitlines(keepends=True)
                appendix = next((i for i, line in enumerate(lines)
                                 if line.rstrip('\r\n') in {'## Evidence', '## 证据'}), len(lines))
                for index in range(appendix + 2, len(lines)):
                    entry = _ENTRY.fullmatch(lines[index - 1].rstrip('\r\n'))
                    if entry and entry[1] in quoted:
                        line = re.fullmatch(r'  - (?:Quote|原文): (.+)', lines[index].rstrip('\r\n'))
                        if line and unescape(line[1]) == quoted[entry[1]]:
                            lines[index] = '\n'
                text = ''.join(lines)
            found.update(document_reference_urls(text))
    return found
