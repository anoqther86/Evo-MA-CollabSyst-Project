"""Detect a fetched excerpt that starts after the condition its author attributes to it."""
import re

from evo_ma.agents.evidence import normalize_whitespace
from .exclusive_scope import _QUALIFIERS, _restricted_event, missing_exclusive_qualifier


_REFERENCE = re.compile(r"\b(?:in (?:this|that) case|under (?:these|those) conditions)\b|"
                        r"(?:该|这[一个种些]*|上述|此)(?:情形|情况|条件)(?:下|中)?", re.I)
_SETTING = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)\s*"
                      r"(?:==?\s*|\bis\s+|为\s*|是\s*)(true|false|null|none)(?![A-Za-z0-9_])", re.I)
_BREAK = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])\s*")
_GUARANTEE = re.compile(r"\b(?:guarantee[ds]?|assur(?:ed|ance)|ensur(?:e[ds]?))\b|保证|确保|保障", re.I)
_SETTING_LIST = re.compile(_SETTING.pattern + r"(?:\s*(?:\band\b|且|和|与)\s*" + _SETTING.pattern + r")*", re.I)


def _settings(text):
    return {(key.lower(), value.lower()) for key, value in _SETTING.findall(text)}


def _case_qualifies_guarantee(statement, expected):
    """The author may attach the guarantee directly to a case instead of repeating 'in this case'."""
    for clause in re.split(r"[;；。!?！？]|(?<=\.)\s+|\bbut\b|但是", statement, flags=re.I):
        # Ignore parenthetical coverage labels and code arguments.
        clause = re.sub(r"\([^()]*\)|（[^（）]*）", " ", clause)
        for match in _SETTING_LIST.finditer(clause):
            assignments = _SETTING.findall(match[0])
            settings = {name: value.lower() for name, value in assignments}
            if settings != expected or len(settings) != len(assignments):
                continue
            before, after = clause[:match.start()], clause[match.end():]
            if re.search(r"\b(?:or|unless|except|not)\s*$|(?:或|或者|除非|并非)\s*$", before, re.I):
                continue
            temporal = re.match(r"\s*(?:时(?:候)?|(?:的)?情况下|条件下)\s*[,，]?\s*", after)
            if temporal:
                consequence = re.split(r"[,，]", after[temporal.end():], maxsplit=1)[0]
                if _GUARANTEE.search(consequence):
                    return True
            elif re.search(r"(?:\b(?:when|if|with|for)|当|若|如果|对于)\s*$", before, re.I):
                if re.match(r"\s*[,，]", after):
                    consequence = re.split(r"[,，]", after, maxsplit=2)[1]
                    if _GUARANTEE.search(consequence):
                        return True
                elif not after.strip(" .") and _GUARANTEE.search(re.split(r"[,，]", before)[-1]):
                    return True
    return False


def omitted_case_antecedent(claim, source):
    quote = normalize_whitespace(claim["quote"])
    first = _BREAK.split(quote, maxsplit=1)[0]
    if not _REFERENCE.search(first):
        return None
    statement = claim["statement"]
    reference = _REFERENCE.search(statement)
    if not reference and not _GUARANTEE.search(first):
        return None
    text = normalize_whitespace(source.text)
    start = text.find(quote)
    if start < 1 or text.find(quote, start + 1) >= 0:
        return None
    previous = _BREAK.split(text[:start].strip())[-1]
    explicit = False
    if reference:
        # The explicit reference belongs to this assertion, not a different
        # set of parameters in another statement.
        leading = re.split(r"[;；。!?！？]", statement[:reference.start()])[-1]
        attributed = _settings(leading)
        explicit = bool(attributed and not attributed <= _settings(quote) and _IF.match(previous)
                        and _settings(previous) == attributed)
    if not explicit:
        if not _GUARANTEE.search(first):
            return None
        case = _boolean_case(previous)
        if not case or set(case[0].items()) <= {(k, v.lower()) for k, v in _SETTING.findall(quote)}:
            return None
        if not _case_qualifies_guarantee(statement, case[0]):
            return None
    return {"code": "CASE_ANTECEDENT_OMITTED", "claim_id": claim["claim_id"],
            "message": "The attached excerpt refers back to a case defined in the preceding source sentence. "
                       "Include the condition and its consequence in one literal quotation or narrow the claim.",
            "preceding_source_sentence": previous[:600]}


_IF = re.compile(r"^(?:if\b|when\b|当|如果|若)\s*", re.I)
_DEFINITION = re.compile(r"\b(?:means?|defined as|refers? to|specifically)\b|是指|定义为|特指", re.I)


def _boolean_case(sentence):
    """Accept only a complete conjunction of literal positive boolean equalities."""
    prefix = _IF.match(sentence)
    if not prefix:
        return None
    pieces = re.split(r"[,，]", sentence[prefix.end():], maxsplit=1)
    if len(pieces) != 2:
        return None
    condition = re.sub(r"\(the default\)|（默认）", "", pieces[0], flags=re.I).strip().removesuffix("时")
    settings = {}
    for equality in re.split(r"\band\b|且|与|和", condition, flags=re.I):
        match = _SETTING.fullmatch(equality.strip())
        if not match or match[2].lower() not in {"true", "false"} or match[1] in settings:
            return None
        settings[match[1]] = match[2].lower()
    return settings, pieces[1].strip()


def unsupported_case_exclusivity(claim):
    """Return a pre-audit objection only for one unambiguous, explicitly matched branch.

    Other proposals keep their ordinary independent audit. A later definition
    or qualifier may disambiguate the event; leave it for that audit as well.
    """
    sentences = [s.strip() for s in _BREAK.split(normalize_whitespace(claim["quote"])) if s.strip()]
    conditions = [(i, _boolean_case(s)) for i, s in enumerate(sentences) if _IF.match(s)]
    for clause in re.split(r"[;；]|(?<=[。！？!?])\s*|(?<=\.)\s+", normalize_whitespace(claim["statement"])):
        target = _boolean_case(clause.strip())
        if not target:
            continue
        settings, assertion = target
        # An unparsed or overlapping condition could qualify the same outcome.
        # Alternatives with an explicitly different value are separate branches.
        compatible = [(i, case) for i, case in conditions if not case or not any(
            key in settings and settings[key] != value for key, value in case[0].items())]
        if len(compatible) != 1:
            continue
        index, case = compatible[0]
        if not case or case[0] != settings:
            continue
        events = list(_restricted_event(case[1]))
        if len(events) != 1 or re.search(r"\b(?:or|and)\b|或|以及", events[0], re.I):
            continue
        witness = sentences[index]
        end = next((i for i, _ in conditions if i > index), len(sentences))
        following = " ".join(sentences[index + 1:end])
        finding = missing_exclusive_qualifier(assertion, " ".join(sentences[index:end]), witness)
        if not finding:
            continue
        label, term = finding
        if _DEFINITION.search(following) or any(p.search(following) for cls, p in _QUALIFIERS if cls == label):
            continue
        return {"code": "CASE_EXCLUSIVITY_UNSUPPORTED", "claim_id": claim["claim_id"],
                "assertion": assertion, "matched_source_sentence": witness,
                "message": f"The source branch with these same settings restricts the event but does not establish «{term}» "
                           "as a necessary qualifier. Remove that unsupported restriction or cite the full qualifying passage. "
                           "Keep the documented alternatives and guarantee boundaries."}
    return None
