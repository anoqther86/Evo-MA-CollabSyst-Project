"""Conservative citation risk screening, not an entailment model.

These checks can require better evidence; an empty result never proves support.
They inspect the attached literal excerpt, not the inaccessible whole source.
Numeric derivations should cite their premises separately from the calculation.
No score, task-specific answer, external request, or automatic approval is used.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, localcontext
import re
from urllib.parse import urlsplit

SEMANTIC_SCREEN_VERSION = 'citation-risk-screen-3'
SEMANTIC_POLICY = (
    'Verify each whole claim, including every conjunct, quantity/unit, negation, '
    'scope, condition and time. Topic similarity and exact quotation alone do not '
    'prove support. Separate directly sourced facts from derived calculations, '
    'forecasts and policy choices. Preserve unresolved evidence and contrary '
    'findings. Citation risk checks are conservative warnings, not a truth oracle; '
    'no warning is not an approval. If a quote is insufficient, obtain a better '
    'actual excerpt or qualify the claim; do not invent evidence or merely relabel it.'
)

_WORDS = re.compile(r"[a-z]+(?:'[a-z]+)?", re.I)
_STOP = frozenset('a an the is are was were be been being it its this that these those '
                 'of for to from by with and or as at on in into per than then which '
                 'there their has have had do does did says states statement source '
                 'document documented report evidence supported supports support '
                 'can could will would should may might must not no never only '
                 'all every always'.split())
_NEGATION = re.compile(r"\b(?:not|never|no)\b|n't\b", re.I)
_NOT_ONLY = re.compile(r'\bnot\s+only\b', re.I)
_CONDITION = re.compile(r'\bonly (?:if|when|in|for)\s+([^.;\n]+)|\bprovided that\s+([^.;\n]+)', re.I)
# Consume scientific notation as a whole; never interpret a numeric prefix of
# a version such as 3.2.1 or of 1e3 as an ordinary scalar. Unsupported formats
# are left to semantic review. Dotted versions are deliberately not compared.
_NUMBER = re.compile(r'(?<![\w.])([+-]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?)\s*(%|percent\b|milliseconds?\b|seconds?\b|minutes?\b|hours?\b|milligrams?\b|kilograms?\b|grams?\b|millimeters?\b|centimeters?\b|kilometers?\b|meters?\b|ms\b|kg\b|mg\b|cm\b|km\b|mm\b|g\b|m\b|s\b)?(?!\w|\.\d)', re.I)
_UNITS = {
    '%': ('scalar', '.01'), 'percent': ('scalar', '.01'),
    'ms': ('seconds', '.001'), 'millisecond': ('seconds', '.001'),
    's': ('seconds', '1'), 'second': ('seconds', '1'), 'minute': ('seconds', '60'), 'hour': ('seconds', '3600'),
    'mg': ('grams', '.001'), 'milligram': ('grams', '.001'), 'g': ('grams', '1'), 'gram': ('grams', '1'),
    'kg': ('grams', '1000'), 'kilogram': ('grams', '1000'),
    'mm': ('meters', '.001'), 'millimeter': ('meters', '.001'), 'cm': ('meters', '.01'), 'centimeter': ('meters', '.01'),
    'm': ('meters', '1'), 'meter': ('meters', '1'), 'km': ('meters', '1000'), 'kilometer': ('meters', '1000'),
}


def _tokens(text):
    return {word for word in _WORDS.findall(text.lower()) if len(word) > 2 and word not in _STOP}


def _quantities(text):
    values = set()
    for number, raw_unit in _NUMBER.findall(text):
        # The whole token is consumed even when too large to assess, so a
        # rejected exponent cannot reappear as a different standalone number.
        if len(number) > 128:
            continue
        exponent = re.search(r'e([+-]?\d+)$', number, re.I)
        if exponent is not None and abs(int(exponent.group(1))) > 308:
            continue
        unit = raw_unit.lower()
        if unit not in _UNITS and unit.endswith('s'):
            unit = unit[:-1]
        dimension, factor = _UNITS.get(unit, ('scalar', '1'))
        try:
            # Keep the bounded coefficient exact when normalizing units; the
            # ambient Decimal precision must not collapse distinct quantities.
            with localcontext() as context:
                context.prec = 160
                context.Emax, context.Emin = 999999, -999999
                value = Decimal(number.replace(',', '')) * Decimal(factor)
            values.add((dimension, value))
        except InvalidOperation:
            continue
    return values


_DOC_PREFIX = re.compile(
    r"^(?:(?:in|for)\s+|在\s*)?(?P<product>[A-Za-z][\w+#.-]{0,39})\s+"
    r"(?P<version>\d{1,4}\.\d{1,4}(?:\.\d{1,4})?)(?=\s*(?:的|中|[,，:]|['’]s\b))", re.I)


def _quantity_statement(statement, sources):
    """A versioned documentation header identifies scope, never a measured value."""
    prefix = _DOC_PREFIX.match(statement)
    if not prefix or not sources:
        return statement
    version = prefix["version"]
    title = re.compile(r"(?<![\w.-])" + re.escape(prefix["product"]) + r"\s+"
                       + re.escape(version) + r"(?:\.\d+)*\s+(?:documentation|manual|reference|guide)\b", re.I)
    for source in sources:
        if (not title.search(source.text[:300])
                or not any(segment in (version, "v" + version) for segment in urlsplit(source.url).path.split("/"))):
            return statement
    return statement[:prefix.start("version")] + statement[prefix.end("version"):]


def citation_concerns(statement: str, quote: str, *, sources=()) -> list[dict[str, str]]:
    """Return bounded fixed warnings for a literal claim/excerpt pair.

    Missing/short/non-English text is not guessed to be false. A suspicious
    pair needs source clarification, not a deterministic factual contradiction.
    """
    if not isinstance(statement, str) or not isinstance(quote, str):
        return [{'code': 'INVALID_CITATION_TEXT', 'message': 'Claim and excerpt must be text.'}]
    statement, quote = statement[:16000], quote[:16000]
    claim_words, quote_words = _tokens(statement), _tokens(quote)
    shared = claim_words & quote_words
    concerns = []
    def flag(code, message):
        concerns.append({'code': code, 'message': message})

    claim_numbers, quote_numbers = _quantities(_quantity_statement(statement, sources)), _quantities(quote)
    if shared and claim_numbers and quote_numbers and not claim_numbers <= quote_numbers:
        flag('QUANTITY_NOT_ESTABLISHED', 'The attached excerpt does not establish all stated numeric quantities in matching units. Check the actual value, units and any separately evidenced derivation.')

    # Near-identical wording with flipped polarity is more specific than
    # merely noticing a negative word anywhere in a long document.
    claim_negative = bool(_NEGATION.search(_NOT_ONLY.sub('', statement)))
    quote_negative = bool(_NEGATION.search(_NOT_ONLY.sub('', quote)))
    if len(shared) >= 3 and claim_words == quote_words and claim_negative != quote_negative:
        flag('POLARITY_MISMATCH', 'Near-identical claim and excerpt have different negation. Verify the actual proposition before claiming support.')

    if len(shared) >= 2:
        for match in _CONDITION.finditer(quote):
            condition = _tokens(next(group for group in match.groups() if group is not None))
            if condition and not condition & claim_words:
                flag('CONDITION_NOT_CARRIED', 'The excerpt explicitly limits applicability, but that condition is not visible in the claim. Preserve it or supply evidence for the broader claim.')
                break

    # Abstain for mixed-language/short paraphrases. This is a recall-oriented
    # risk flag, not proof of unrelatedness or a language-neutral NLI system.
    ascii_claim = sum(c.isascii() and c.isalpha() for c in statement)
    ascii_quote = sum(c.isascii() and c.isalpha() for c in quote)
    letters_claim = sum(c.isalpha() for c in statement)
    letters_quote = sum(c.isalpha() for c in quote)
    if (len(claim_words) >= 4 and len(quote_words) >= 4 and not shared
            and ascii_claim >= .9 * max(1, letters_claim) and ascii_quote >= .9 * max(1, letters_quote)):
        flag('DISJOINT_CITATION', 'Claim and excerpt have strongly disjoint English content. Re-check whether the actual excerpt supports this claim; lexical screening alone cannot decide entailment.')
    return concerns
