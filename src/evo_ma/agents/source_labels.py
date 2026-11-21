"""Check explicit self-descriptions against the bound source card declaration."""
import hashlib
import re

from evo_ma.agents.local_materials import valid_material


_MISLABEL = re.compile(
    r'(?i)(?:^|[.;；。]\s*)\s*(?P<label>'
    r'(?:(?:the|this|that|a|an)\s+)?(?:(?:supplied|local|study|source|evidence)\s+)*(?:card|source)\s+'
    r'(?:itself\s+)?(?:is|was)\s+(?:a\s+|an\s+)?(?:simulated|synthetic|fictional|fabricated)'
    r'(?:\s+(?:local\s+)?(?:record|fixture|source|card))?'
    r'|(?:该|本|这(?:张|份)?)(?:资料卡|来源卡|证据卡)(?:本身)?(?:是|为|属于)(?:模拟|虚构|合成)(?:的)?(?:记录|资料|材料|来源)?)'
    r'(?=\s*(?:$|[.;；。]|,\s*not\s+independent\s+verification\b|，(?:未|未经)独立核实))')


def primary_card_mislabel(conditions, declaration):
    """Require an affirmative statement about the card and a current primary-excerpt receipt."""
    if (not isinstance(conditions, str) or declaration.get('source_origin') != 'local_evidence_card_with_primary_excerpt'
            or declaration.get('body_kind') != 'complete_local_card' or not declaration.get('provenance')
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
    match = _MISLABEL.search(conditions)
    return match['label'] if match else None
