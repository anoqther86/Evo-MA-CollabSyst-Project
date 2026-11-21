"""Check explicit self-descriptions against the bound source card declaration."""
import hashlib
import re

from evo_ma.agents.local_materials import valid_material


_CARD_NAME = (r'(?:(?:supplied|provided|assigned|bounded|local|study|source|evidence)\s+)*'
              r'(?:card|source(?:\s+document)?)')
_CARD = rf'(?:(?:the|this|that)\s+|(?=(?:supplied|provided|assigned)\s+)){_CARD_NAME}'
_SYNTHETIC = r'(?:simulated|synthetic|fictional|fabricated)'
_RECORD = r'(?:local\s+)?(?:record|fixture|source|card|document)'
_PACKAGING = r'(?:assigned|supplied|provided|local|bounded|educational|training)'
_JOIN = r'(?:\s*[/&]\s*|\s+and\s+)'
# Packaging can coexist with a type label. "assigned/local" alone says nothing
# about whether the source is an excerpt or a synthetic fixture.
_TYPE = rf'(?:{_PACKAGING}{_JOIN}){{0,3}}{_SYNTHETIC}(?:{_JOIN}(?:{_PACKAGING}|{_SYNTHETIC})){{0,3}}'
_RECORD_LABEL = rf'(?:(?:a|an)\s+)?{_TYPE}\s+{_RECORD}'
_TRAIL = (r'(?=\s*(?:$|[.;；。]|,?\s+(?:which|whose|that|containing|describing|including|'
          r'summarizing|summarising|prepared|provided)\b|,\s*not\s+independent\s+verification\b|，(?:未|未经)独立核实))')
_APPOSITIVE = rf'(?:\s*\(\s*{_RECORD_LABEL}\s*\)|\s*,\s*{_RECORD_LABEL}\s*,|\s*[—–]\s*{_RECORD_LABEL}\s*[—–])'
_MISLABEL = re.compile(
    r'(?i)(?:^|[.;；。]\s*)\s*(?P<label>'
    rf'{_CARD}\s+(?:itself\s+)?(?:is|was)\s+(?:{_RECORD_LABEL}|{_TYPE})'
    r'|(?:该|本|这(?:张|份)?)(?:资料卡|来源卡|证据卡)(?:本身)?(?:是|为|属于)(?:模拟|虚构|合成)(?:的)?(?:记录|资料|材料|来源)?)'
    + _TRAIL)

# An apposition names its immediate subject. Restrict both that subject and any
# copular complement to the supplied card; a paper can legitimately report simulations.
_CARD_APPOSITION = re.compile(
    rf'(?i)(?:^|[.;；。]\s*)\s*(?:according\s+to\s+)?(?P<label>{_CARD}'
    rf'(?:\s+(?:itself\s+)?(?:is|was)\s+(?:a\s+|the\s+)?{_CARD_NAME})?{_APPOSITIVE})')


PRIMARY = 'local_evidence_card_with_primary_excerpt'
SYNTHETIC = 'controlled_synthetic_snapshot'
DESCRIPTIONS = {PRIMARY: 'a bounded excerpt of the attributed publication',
                SYNTHETIC: 'a controlled synthetic fixture'}
_PRIMARY_LABEL = re.compile(
    rf'(?i)(?:^|[.;；。]\s*)\s*(?P<label>{_CARD}\s+(?:itself\s+)?(?:is|was)\s+'
    r'(?:a|an)\s+(?:(?:bounded|local|verbatim|primary)\s+)*'
    r'(?:primary[- ]publication excerpt|excerpt (?:of|from) (?:the|an?) (?:attributed|upstream|primary|original) publication))'
    + _TRAIL)


def authenticated_source_origin(declaration):
    """Read the declared kind from an integrity-checked complete receipt."""
    origin = declaration.get('source_origin')
    expected_body = {PRIMARY:'complete_local_card', SYNTHETIC:'synthetic'}.get(origin) if isinstance(origin, str) else None
    if (not expected_body or declaration.get('body_kind') != expected_body
            or not declaration.get('provenance')
            or declaration.get('truncated', False) is not False or declaration.get('source_partial', False) is not False):
        return None
    body = declaration.get('text')
    if not isinstance(body, str) or declaration.get('sha256') != hashlib.sha256(body.encode()).hexdigest():
        return None
    if declaration.get('tool_name') == 'task.material':
        if declaration.get('material_kind') != 'artifact' or not valid_material(declaration):
            return None
    elif (declaration.get('tool_name'), declaration.get('status')) != ('search.fetch', 'fetched'):
        return None
    return origin


def mislabeled_source(text, declaration):
    """Return a contradictory label only for an integrity-checked, explicitly classified source."""
    origin = authenticated_source_origin(declaration)
    if origin is None or not isinstance(text, str):
        return None
    if origin == SYNTHETIC:
        match = _PRIMARY_LABEL.search(text)
    else:
        match = _MISLABEL.search(text) or _CARD_APPOSITION.search(text)
    return match['label'] if match else None


# Match direct affirmative editing instructions, not questions, prohibited labels,
# descriptions of a simulation in a publication, or quotations of someone else's advice.
_DIRECT_LABEL = re.compile(
    r'(?im)(?:^|[.;]\s+)\s*(?:'
    r'(?:add|include|insert)\s+(?:an?\s+)?(?:explicit\s+)?(?:note|sentence|statement)\s+that\s+'
    r'|(?:state|clarify|explain|note|say)\s+that\s+|(?:label|classify|describe|identify)\s+)'
    r'(?P<subject>(?:(?:the|this|that)\s+)?(?:[\w-]+\s+){0,6}?(?:card|item|source|artifact|document|fixture))'
    r'\s+(?:is|was|as)\s+(?:an?\s+|the\s+)?'
    r'(?P<label>(?:simulated|synthetic|fictional|fabricated)\b(?:\s+(?:local|study|source))*'
    r'(?:\s+(?:record|fixture|card|document))?|(?:bounded\s+|primary\s+)?'
    r'excerpt\s+(?:of|from)\s+(?:an?|the)\s+(?:attributed|upstream|primary|original)\s+publication)'
    r'(?:\s*\((?P<type>[\w-]+)\))?'
    r'(?=\s*(?:[.,;]|$|\b(?:whose|which|containing|while)\b))')


def conflicting_origin_instruction(text, sources):
    """Identify an unambiguous directive that would misclassify a supplied material."""
    if not isinstance(text, str):
        return None
    for match in _DIRECT_LABEL.finditer(text):
        continuation = re.split(r'[.;\n]', text[match.end():], maxsplit=1)[0]
        if re.search(r'\b(?:if|unless|whether|when)\b', continuation, re.I):
            continue
        subject = match['subject'].casefold()
        candidates = []
        for source in sources:
            names = source['names']
            named = any(re.search(r'(?<!\w)' + re.escape(name.casefold()) + r'(?!\w)', subject)
                        for name in names if name)
            generic = re.fullmatch(r'(?:(?:the|this|that)\s+)?(?:(?:supplied|assigned|provided|local|study|source|evidence)\s+)*(?:card|source|document|artifact|fixture|item)', subject)
            if (match['type'] and match['type'] == source['origin']) or named or (generic and len(sources) == 1):
                candidates.append(source)
        if len(candidates) != 1:
            continue
        expected = candidates[0]['origin']
        demanded = SYNTHETIC if re.match(_SYNTHETIC, match['label'], re.I) else PRIMARY
        if expected in DESCRIPTIONS and demanded != expected:
            return candidates[0]['request_id'], DESCRIPTIONS[expected]
    return None


def primary_card_mislabel(conditions, declaration):
    if declaration.get('source_origin') == PRIMARY:
        return mislabeled_source(conditions, declaration)
    return None
