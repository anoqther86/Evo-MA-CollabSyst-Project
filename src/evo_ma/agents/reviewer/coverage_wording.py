"""Render verified missing details from assigned evidence without strengthening their wording."""
import re

from evo_ma.agents.evidence import normalize_whitespace


_PUNCT = re.compile(r"[.!?。！？][’”\"]?(?:\s+|(?=[\u3400-\u9fff]))")
_ABBREVIATION = re.compile(r"(?:\b[A-Za-z]|\b(?:Mr|Ms|Mrs|Dr|Prof|St|No|Fig|Dept|approx|etc)|(?:\b\w\.)+\w)\.$", re.I)
_SCOPE = re.compile(r"\b(?:except\w*|unless|however|only|instead|provided|otherwise|subject to|does not apply|applies to|"
                    r"following|propos\w*|rejected|former|obsolete|hypothetical|illustrative|counterexample|"
                    r"for example|for instance)\b|但|仅|除非|以下|例外", re.I)
_CONNECTION = re.compile(r"^(?:if|when|after|before|for|during|while|this|that|these|those|it|they|"
                         r"but|yet|according to|said|says|wrote|in (?:this|that) case)\b", re.I)


def _sentence_offsets(text):
    offsets = [0]
    for match in _PUNCT.finditer(text):
        if not _ABBREVIATION.search(text[max(0, match.start()-24):match.start()+1]):
            offsets.append(match.end())
    offsets.append(len(text))
    return offsets


def source_backed_edit(source_text: str, excerpt: str) -> str:
    """Quote the source in context; do not publish an unchecked model paraphrase.

    A matching substring can leave out a negative, a permission, an actor or an
    exception. Use its enclosing paragraph, retaining any heading introducing
    it. Constrain long paragraphs to complete neighboring sentences. An
    ambiguous or unbounded selection needs a better source witness.
    """
    witness = normalize_whitespace(excerpt)
    if not witness:
        raise ValueError("A source-based edit needs a nonempty passage.")
    paragraphs = re.split(r"\n\s*\n", source_text.strip())
    raw = normalize_whitespace(source_text)
    start = raw.find(witness)
    if start == -1 or raw.find(witness, start + 1) != -1:
        raise ValueError("Select a unique source passage together with its qualifiers.")

    heading = ""
    for paragraph in paragraphs:
        context = normalize_whitespace(paragraph)
        if witness in context:
            break
        if context.startswith("#") or context.endswith((":", "：")):
            heading = context
    else:
        raise ValueError("Select a passage within one source paragraph.")

    # A complete source sentence can supply a narrow answer without repeating
    # neighboring independent instructions. Keep qualifying sentences attached.
    start = context.index(witness)
    end = start + len(witness)
    boundaries = _sentence_offsets(context)
    first = max(i for i, offset in enumerate(boundaries) if offset <= start)
    last = next(i for i, offset in enumerate(boundaries) if offset >= end)
    literal = context[boundaries[first]:boundaries[last]].strip()
    if literal == witness or len(context) > 900:
        if literal == witness:
            while first:
                prev = context[boundaries[first-1]:boundaries[first]].strip()
                if not _SCOPE.search(prev) and not _CONNECTION.match(literal):
                    break
                first -= 1
                literal = prev
            while last < len(boundaries)-1:
                following = context[boundaries[last]:boundaries[last+1]].strip()
                if not _SCOPE.search(following) and not _CONNECTION.match(following):
                    break
                last += 1
        else:
            first, last = max(0, first - 1), min(len(boundaries) - 1, last + 1)
        context = context[boundaries[first]:boundaries[last]].strip()
    if heading:
        context = heading + " " + context
    if len(context) > 1200:
        raise ValueError("Select a bounded source passage that preserves the conditions on this detail.")
    return f"Add the missing detail and cite the assigned passage: “{context}”"
