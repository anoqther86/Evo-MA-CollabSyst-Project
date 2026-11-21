"""Bound the whole-report review to assigned requirements and the actual authored paragraphs."""
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from evo_ma.agents.evidence import quote_matches
from .presentation import META_ATTESTATION, presentation_only
from .source_restrictions import assigned_source_restriction, explicit_source_declaration, resolve_source_restrictions


class CoverageWitness(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    line: Annotated[int, Field(ge=1)]
    excerpt: Annotated[str, Field(min_length=1, max_length=600)]


class UnitCoverage(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    unit_id: str
    assessment: Literal['answered', 'missing', 'unresolved']
    witnesses: Annotated[list[CoverageWitness], Field(max_length=8)]
    reason: Annotated[str, Field(min_length=1, max_length=400)]
    criterion_index: Annotated[int, Field(ge=0, le=15)] | None = None
    correction: Annotated[str, Field(min_length=1, max_length=420)] | None = None
    source_claim_id: str | None = None
    source_excerpt: Annotated[str, Field(min_length=1, max_length=600)] | None = None


# The course adapter embeds both team context and the assessed role assignment.
# Unframed tasks retain their full goal. Human updates are scoped by the controller.
_ROLE_BRIEF = "The assessed deliverable is this bounded role brief:"
_REVIEW_WRAPPER = re.compile(r'(?:^|(?<=[.!?])\s+)(?:The team owns\b|Inspect the supplied role brief against\b|Review only this brief\.)')
_BACKGROUND = re.compile(r'(?im)^(?:background|team context|context|背景)\s*[:：]')
_ASSIGNED = re.compile(r'(?im)^(?:deliverable|your task|assigned task|task|交付要求|当前任务)\s*[:：]')
_BINDING_HEADING = re.compile(r'(?im)^(?:constraints?|requirements?|acceptance|限制|约束|验收)\s*[:：]')
_SENTENCE = re.compile(r'(?<=[.!?])\s+(?=[A-Z\u4e00-\u9fff])|(?<=[。！？])\s*|[;；\n]+')
_COORDINATED = re.compile(r',\s+(?!(?:for example|e\.g\.|such as)\b)|\s+and\s+(?=(?:when|where|who|what|how|why|which|its|their|the|whether)\b)', re.I)


def coverage_requirements(goal, criteria, human):
    course = _ROLE_BRIEF in goal
    if course:
        goal = _REVIEW_WRAPPER.split(goal.partition(_ROLE_BRIEF)[2], maxsplit=1)[0]
    else:
        background = _BACKGROUND.search(goal)
        current = _ASSIGNED.search(goal, background.end()) if background else None
        if current and not _BINDING_HEADING.search(goal, background.end(), current.start()):
            goal = goal[:background.start()] + goal[current.end():]
    units = []
    def add(text, criterion=None, sentence=None):
        text = text.strip().strip(',;').strip()
        if not text:
            return
        if any(u['text'] == text and u.get('criterion_index') == criterion for u in units):
            return
        row = {'id': 'U' + str(len(units) + 1), 'text': text}
        if assigned_source_restriction(text):
            row['review_basis'] = 'assigned_sources'
            if criterion is None and text == goal and text in criteria:
                criterion = criteria.index(text)
        elif explicit_source_declaration(text):
            row['review_basis'] = 'source_declaration'
        if sentence and text != sentence.strip():
            row['sentence'] = sentence.strip()
        if criterion is not None:
            row['criterion_index'] = criterion
        units.append(row)
    for text in [goal, *(row['content'] for row in human.get('requests', []))]:
        for sentence in _SENTENCE.split(text):
            # Preserve alternative/conditional requirements together. The model may
            # cite several answers for the remaining compound parts of one unit.
            pieces = _COORDINATED.split(sentence) if not re.search(r'\b(?:if|unless|or|either)\b', sentence, re.I) else [sentence]
            for item in pieces:
                add(item, sentence=sentence)
    for index, criterion in enumerate(criteria):
        if criterion != goal:
            add(criterion, index)
    return units


INSTRUCTIONS = """
Check the whole assigned document as a reader would. The authoritative coverage_units
input lists every current assignment unit, in order. Read neighboring units together
when they share a verb or describe one relationship. Review the assigned deliverable;
earlier team context is background. Return one unit_checks row per unit, including the
public criteria. A unit marked review_basis=assigned_sources is a constraint on the
evidence used. Its basis is the independently verified source receipts. For that
unit return an assessment of source use, empty witnesses and no requested edit to
the author's prose. A process constraint also applies when phrased as part of a
larger task: verify the source records and check the substantive answer in the
report. Require a source declaration, inventory, or methodology sentence only
when the assignment expressly asks the author to include it. For content units
first search ALL authored_lines, irrespective of order.
Use short exact excerpts and their integer line numbers. Equivalent wording, an
answer in a title, an attribution, or several paragraphs can supply the requested
information. An evidence appendix or a repetition of the question is not an answer.
A proposal for future work does not establish that work was done. Sources can verify
an author's answer or provide a missing value; they cannot stand in for the author's
answer. Preserve the question's actor, relation, scope, and requested granularity.
An actor can be a group. Participation, authorship and authorization are distinct
roles. Accept a supplied reason at the level of explanation requested. Do not
infer external corroboration from an attributed account.
A publication excerpt and a synthetic fixture can be distinguished by identifying
the type actually supplied. An absent alternative need not be invented.
For answered, supply authored witnesses and explain how each requested detail
is answered. For a compound unit cover EVERY part, across lines where needed.
For an entirely absent detail, use witnesses=[]; the controller will assign an insertion location. An empty witness list never proves an answer.
For missing, supply the applicable public criterion_index, point to the nearest existing authored line, state exactly which
part is missing and give only the concrete edit needed. For an available fact,
name source_claim_id (a report claim ID or an uncited_sources material/N ID)
and an exact passage in its assigned source in source_excerpt. Reuse one identical
source excerpt for a single missing fact also addressed by a public criterion.
For an unavailable detail explicitly request a source or describe the needed
limitation. For a form/structure gap give an executable edit. Use unresolved if
the materials do not decide whether there is an omission. Return null optional
fields when unused. Keep issues for independent citation, source-fact or scope
errors; encode report-wide omissions ONLY in unit_checks. Public criteria evaluate
their stated property: a missing deliverable can coexist with accurate citations.
"""


def _words(text):
    return re.findall(r'\w+', (text or '').casefold())


def _overlaps_authored(text, lines):
    tokens = _words(text)
    if len(tokens) < 4:
        return False
    # Matching any four-word run is a reason to inspect the relation, never
    # approval. Separate wording/attachment can still express a genuine gap.
    windows = {' ' + ' '.join(tokens[i:i + 4]) + ' ' for i in range(len(tokens) - 3)}
    return any(any(part in ' ' + ' '.join(_words(line['text'])) + ' ' for part in windows) for line in lines)


_IDENTIFIER_TYPES = (
    (re.compile(r'\be-?mail address\b|\bcontact e-?mail\b|邮箱|电邮地址', re.I),
     re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")),
    (re.compile(r'\b(?:url|web address|uri)\b|网址', re.I), re.compile(r'https?://[^\s<>\[\]()]+')),
    (re.compile(r'\b(?:code|identifier|id|reference number)\b|编号', re.I),
     re.compile(r'\b(?=[\w-]*[A-Za-z])(?=[\w-]*\d)[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*\b')),
)


def _absent_assigned_identifier(row, unit, lines, sources):
    """Shared topical words do not supply a requested literal identifier."""
    source = sources.get(row.source_claim_id)
    if not source or not row.source_excerpt or not row.correction or not quote_matches(row.source_excerpt, source.text):
        return False
    for requirement, pattern in _IDENTIFIER_TYPES:
        if not requirement.search(unit['text']):
            continue
        values = {m.group().rstrip('.,;:').casefold() for m in pattern.finditer(row.source_excerpt)}
        if len(values) != 1:
            continue
        value, = values
        proposed = {m.group().rstrip('.,;:').casefold() for m in pattern.finditer(row.correction)}
        if (proposed == {value} and
                not any(value in line['text'].casefold() for line in lines)):
            return True
    return False


def disputed_units(rows, units, lines, bindings, extra_sources=None):
    by_line = {line['line']:line['text'] for line in lines}
    owners = {key:[line for line in lines if key in line['claim_ids']] for key in bindings}
    disputed = set()
    requests = {u['id']:u for u in units}
    sources = {**bindings, **(extra_sources or {})}
    for row in rows:
        if (row.assessment == 'missing' and presentation_only(requests[row.unit_id])
                and (row.source_claim_id or META_ATTESTATION.search(row.reason))):
            disputed.add(row.unit_id)
            continue
        if requests[row.unit_id].get('review_basis') == 'assigned_sources':
            continue
        if row.assessment == 'missing' and _absent_assigned_identifier(row, requests[row.unit_id], lines, sources):
            continue
        if row.assessment == 'answered' and (not row.witnesses or any(
                not w.excerpt.strip() or w.excerpt not in by_line.get(w.line, '') for w in row.witnesses)):
            disputed.add(row.unit_id)
        elif (row.assessment == 'answered' and requests[row.unit_id]['text'].strip(' .?').casefold() == 'when'
              and row.witnesses and all(re.search(r'\b(?:published|dated|updated|publication date)\b', w.excerpt, re.I)
                                       for w in row.witnesses)
              and not re.search(r'\b(?:published|publication|updated)\b', requests[row.unit_id].get('sentence',''), re.I)):
            # A publication date can coincide with a requested action date.
            # Reinspect whether the actual report says when that action occurred.
            disputed.add(row.unit_id)
        elif row.assessment == 'missing' and (_overlaps_authored(row.source_excerpt, lines)
                or _overlaps_authored(row.correction, lines)):
            disputed.add(row.unit_id)
        elif row.assessment == 'missing' and not row.witnesses and row.source_claim_id in bindings:
            # A short publisher/byline or quantity can be present in the
            # relevant finding even if it supplies fewer than four words.
            words = set(_words(row.source_excerpt)) - {'source', 'metadata', 'date', 'the', 'and', 'from', 'for'}
            if any(words.intersection(_words(line['text'])) for line in owners[row.source_claim_id]):
                disputed.add(row.unit_id)
    return disputed


def duplicated_coverage_issue(issue, rows, units):
    """Only remove the mirrored document complaint when a specific unit already owns it."""
    gap = issue.coverage_gap
    if issue.kind != 'task_coverage' or not gap:
        return False
    required = ' '.join(_words(gap.required_words))
    for unit, row in ((u, r) for u in units for r in rows if r.unit_id == u['id'] and r.assessment == 'missing'):
        text = ' '.join(_words(unit['text']))
        if (row.criterion_index is None or row.criterion_index == issue.criterion_index) and (
                required and (' ' + required + ' ' in ' ' + text + ' ' or ' ' + text + ' ' in ' ' + required + ' ')):
            return True
    return False


def _unit_evidence_error(row, unit, by_line, source, source_role):
    """An unbound unit is an open check, not an instruction to edit the report."""
    if not row.reason.strip():
        return 'Whole-report review needs a reason for each unit.'
    if any(not w.excerpt.strip() or w.excerpt not in by_line.get(w.line, {}).get('text', '') for w in row.witnesses):
        return 'Whole-report witness does not occur on the identified authored line.'
    if row.assessment == 'answered':
        if (not row.witnesses and unit.get('review_basis') != 'assigned_sources') or row.correction:
            return 'Answered units require actual evidence and no corrective edit.'
        return None
    if row.assessment == 'unresolved':
        return row.reason
    if not row.correction or not row.correction.strip():
        return 'A missing unit needs a concrete correction.'
    if row.source_claim_id is not None or row.source_excerpt is not None:
        if (not source or source_role != 'assigned_source' or not row.source_excerpt
                or not quote_matches(row.source_excerpt, source.text)):
            return 'The proposed new fact needs an exact passage in its assigned source.'
    elif not re.search(r'\b(?:source|evidence|request|acknowledge|clarify|unavailable|not specified|not supplied|'
                       r'format|section|table|list|heading|paragraph|language|translate|group|reorder)\b|来源|说明|格式|分段',
                       row.correction, re.I):
        return 'A factual addition needs a source witness or an explicit missing-source correction.'
    return None


def apply_units(normalized, rows, units, lines, bindings, audits, occurrences, criteria, provenance_guard, extra_sources, extra_origins):
    """Bind each semantic decision to the current text before issuing a verdict."""
    gap_witnesses = set()
    uid = {unit['id']:unit for unit in units}
    if len(rows) != len(units) or {r.unit_id for r in rows} != set(uid):
        raise ValueError('Whole-report review must decide every assigned unit exactly once.')
    by_line = {line['line']:line for line in lines}
    source_lookup = {**bindings, **extra_sources}
    source_roles = {**occurrences, **{key:{'material_role':'assigned_source', 'authenticated_source_origin':extra_origins.get(key)} for key in extra_sources}}
    checks = {row['criterion_index']:row for row in normalized['criteria']}
    open_checks = {}
    for row in rows:
        unit = uid[row.unit_id]
        idx = unit.get('criterion_index', row.criterion_index)
        if idx is None and len(criteria) == 1:
            idx = 0
        source = source_lookup.get(row.source_claim_id)
        error = _unit_evidence_error(row, unit, by_line, source, source_roles.get(row.source_claim_id, {}).get('material_role'))
        if error:
            for index in ([idx] if idx in checks else checks):
                open_checks.setdefault(index, error)
            continue
        if row.assessment == 'answered':
            continue
        if idx not in checks:
            for index in checks:
                open_checks.setdefault(index, 'A whole-report gap needs an applicable public criterion.')
            continue
        check = checks[idx]
        witnesses = [by_line[point.line] for point in row.witnesses]
        nearest = witnesses[0] if witnesses else None
        if not nearest and lines:
            nearest = next((line for line in lines if row.source_claim_id in line['claim_ids']), lines[-1])
        insertion = nearest is not None and not witnesses
        owner = row.source_claim_id or (next(iter(nearest['claim_ids']), None) if nearest else None)
        if owner:
            error = provenance_guard({'reason':row.reason, 'expected':row.correction},
                {'basis':'source_detail' if row.source_excerpt else 'presentation', 'source_excerpt':row.source_excerpt,
                 'remaining_gap':row.correction}, {'claim_id':owner}, source_roles, source_lookup, audits)
            if error:
                open_checks.setdefault(idx, error)
                continue
        if row.source_excerpt:
            words = re.findall(r'\w+', row.source_excerpt.casefold())
            needle = ' ' + ' '.join(words) + ' '
            if len(words) >= 4 and any(needle in ' ' + ' '.join(re.findall(r'\w+', line['text'].casefold())) + ' '
                                        for line in lines):
                open_checks.setdefault(idx, 'The proposed missing passage already appears in the authored document.')
                continue
        correction = row.correction
        if source and row.source_excerpt:
            from .coverage_wording import source_backed_edit
            try:
                correction = source_backed_edit(source.text, row.source_excerpt)
            except ValueError as exc:
                open_checks.setdefault(idx, str(exc))
                continue
        check.update(assessment='contradicted', rationale=row.reason, counterevidence=correction)
        # A deliverable and its rubric often name the same absent fact. One
        # edit suffices when both rows point to the same place and source phrase.
        marker = (idx, source.request_id if source else (nearest['line'] if nearest else None),
                  ' '.join((row.source_excerpt or row.correction).casefold().split()))
        if marker in gap_witnesses:
            continue
        gap_witnesses.add(marker)
        events = set(source.evidence_event_ids) if source else set()
        if unit.get('review_basis') == 'source_declaration':
            # The requested declaration concerns the provenance of every cited claim.
            events.update(event for bound in bindings.values() for event in bound.evidence_event_ids)
        if nearest:
            for claim in nearest['claim_ids']:
                events.update(bindings[claim].evidence_event_ids)
        expected = f"For “{unit['text']}” — {correction}"
        normalized['issues'].append({'kind':'task_coverage','claim_id':None, 'criterion_index':idx,
            'report_excerpt':row.witnesses[0].excerpt if witnesses else (nearest['text'] if nearest else 'No substantive answer in the authored body.'), 'expected':expected,
            'reason':row.reason, 'evidence_quote':row.source_excerpt, 'scope_witness':None,
            '_coverage_source_events':sorted(events),
            '_uncited_repair_events':sorted(source.evidence_event_ids) if row.source_claim_id in extra_sources else [],
            '_location':(f"Report coverage, insert after line {nearest['line']}" if insertion else f"Report coverage, near line {nearest['line']}") if nearest else 'Current report body'})
    actionable = {issue['criterion_index'] for issue in normalized['issues']}
    for index, error in open_checks.items():
        if index not in actionable:
            checks[index].update(assessment='insufficient', rationale='This coverage check remains unresolved.',
                                 counterevidence=error)
    if len(normalized['issues']) > 16:
        raise ValueError('Too many independent corrections for a bounded public review.')

