"""Literal quote locations and nearby API signatures, not semantic evidence.

Offsets address the actual receipt text. All occurrences are retained up to a
bound; a truncated or ambiguous list cannot justify a wrong-method objection.
"""
import hashlib
import re


_SIGNATURE = re.compile(
    r'\b(?:public|protected|private)\s+(?:(?:static|final|abstract|synchronized|native|default)\s+)*'
    r'[^;{}\n]{0,180}?\b(?P<java>[A-Za-z_$][\w$]*)\s*\([^()\n]{0,240}\)'
    r'|\b(?:async\s+)?(?:def|function)\s+(?P<dynamic>[A-Za-z_$][\w$]*)\s*\([^()\n]{0,240}\)')


def _normalized_with_offsets(text):
    chunks = list(re.finditer(r'\S+', text))
    normalized, positions = [], []
    for match in chunks:
        if normalized:
            normalized.append(' ')
            positions.append((positions[-1][1], match.start()))
        normalized.extend(match.group())
        positions.extend((index, index + 1) for index in range(match.start(), match.end()))
    return ''.join(normalized), positions


def quote_occurrences(quote, body, *, limit=8):
    """Whitespace-normalized match with exact raw receipt spans and signatures."""
    normalized, positions = _normalized_with_offsets(body)
    needle = ' '.join(quote.split())
    found, offset = [], 0
    while needle:
        start = normalized.find(needle, offset)
        if start < 0:
            break
        if len(found) >= limit:
            return {'occurrences': found, 'complete': False}
        end = start + len(needle)
        raw_start, raw_end = positions[start][0], positions[end - 1][1]
        # A signature is a literal navigation anchor only. In unstructured text
        # without a recognizable signature ownership remains unknown.
        signatures = list(_SIGNATURE.finditer(body, max(0, raw_start - 4000), raw_start))
        signature = signatures[-1] if signatures else None
        quoted_signatures = [match for match in _SIGNATURE.finditer(body, max(0, raw_start - 4000), min(len(body), raw_end + 500))
                             if match.start() < raw_end and match.end() > raw_start]
        found.append({'occurrence_index': len(found), 'start': raw_start, 'end': raw_end,
            'literal_quote': body[raw_start:raw_end],
            'context_start': max(0, raw_start - 700),
            'context': body[max(0, raw_start - 700):min(len(body), raw_end + 300)],
            'preceding_signature': None if signature is None else {
                'start': signature.start(), 'end': signature.end(), 'text': signature.group(),
                'symbol': signature.group('java') or signature.group('dynamic')},
            'quoted_signatures': [{'start': found.start(), 'end': found.end(), 'text': found.group(),
                'symbol': found.group('java') or found.group('dynamic')} for found in quoted_signatures],
            'offset_unit': 'Unicode characters in actual extracted receipt text'})
        offset = start + 1
    return {'occurrences': found, 'complete': True}


def occurrence_envelope(pair, source):
    return {'claim_id': pair['claim_id'], 'source_request_id': source.request_id,
        'source_event_ids': sorted(source.evidence_event_ids),
        'source_sha256': hashlib.sha256(source.text.encode()).hexdigest(),
        **quote_occurrences(pair['quote'], source.text)}


def scope_mismatch_is_grounded(issue, pair, envelope):
    """Reject guessed owners and a favorable first match among duplicates.

This verifies a model's selected different symbol, not that an API contract has
been disproved. The main review still owns that semantic judgment.
"""
    witness = issue.get('scope_witness')
    if not isinstance(witness, dict) or not envelope['complete'] or not envelope['occurrences']:
        return False
    expected, observed = witness.get('expected_symbol'), witness.get('observed_symbol')
    if (not isinstance(expected, str) or not isinstance(observed, str) or expected == observed
            or re.fullmatch(r'[A-Za-z_$][\w$]*', expected) is None
            or re.fullmatch(r'[A-Za-z_$][\w$]*', observed) is None
            or re.search(r'(?<![\w$])' + re.escape(expected) + r'(?![\w$])', pair['statement']) is None):
        return False
    signatures = []
    for row in envelope['occurrences']:
        # A quote may start with the desired signature, or span two methods.
        # Neither case can inherit only the preceding method's identity.
        interior = row.get('quoted_signatures', [])
        if interior:
            if len({signature['symbol'] for signature in interior}) != 1:
                return False
            first = interior[0]
            prefix = row['literal_quote'][:max(0, first['start'] - row['start'])].strip(' \t\r\n#`')
            preceding = row['preceding_signature']
            if prefix not in {'', first['symbol']} and (preceding is None or preceding['symbol'] != first['symbol']):
                return False  # Literal prose before a new method spans owners.
            signatures.append(interior[0])
        else:
            signatures.append(row['preceding_signature'])
    return (all(signature is not None and signature['symbol'] == observed for signature in signatures)
            and witness.get('signature_text') in {signature['text'] for signature in signatures})
