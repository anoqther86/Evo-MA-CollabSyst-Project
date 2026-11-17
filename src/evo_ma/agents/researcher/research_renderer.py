"""Optional literal claim references; rendering is not factual verification."""
from collections import Counter
import re


_ID = r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}"
_TOKEN = re.compile(r"\{\{claim:(" + _ID + r")\}\}")
_RESERVED = re.compile(r"\{\{\s*claim\b")
_ERRORS = {
    "CLAIM_TEMPLATE_SCHEMA": "Claim placeholders require a bounded list of unique claim IDs and nonempty statements.",
    "CLAIM_TEMPLATE_MALFORMED": "Use exactly {{claim:C1}} with a valid declared claim ID; incomplete or altered placeholder syntax is invalid.",
    "CLAIM_TEMPLATE_DUPLICATE": "Declare each claim ID once and use its placeholder exactly once.",
    "CLAIM_TEMPLATE_UNKNOWN": "Every placeholder must reference a declared claim ID.",
    "CLAIM_TEMPLATE_MISSING": "In placeholder mode, include exactly one placeholder for every declared claim.",
    "REPORT_TEMPLATE_SCHEMA": "The whole-report sentinel requires 1..6 unique fully formed claims with statements and source URLs.",
}

REPORT_SENTINEL = "{{research_report}}"


class ClaimRenderError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(_ERRORS[code])


def render_research_report(content, claims, *, enabled=False):
    """Render only an explicit whole-content sentinel, with no recursive parsing.

The caller still verifies each exact statement/quote/event/URL against original
receipts and performs the independent semantic audit. No advice is invented.
"""
    if type(enabled) is not bool:
        raise TypeError("Report rendering must use a trusted boolean option.")
    if not enabled or content != REPORT_SENTINEL:
        return render_claim_placeholders(content, claims)
    from .v2 import ClaimEvidence
    if not isinstance(claims, list) or not 1 <= len(claims) <= 6:
        raise ClaimRenderError("REPORT_TEMPLATE_SCHEMA")
    validated = [ClaimEvidence.model_validate(row) for row in claims]
    if len({row.claim_id for row in validated}) != len(validated):
        raise ClaimRenderError("REPORT_TEMPLATE_SCHEMA")
    lines = ["## Research findings", ""]
    for row in validated:
        lines.extend([row.statement, "Source: " + row.source_url, ""])
    return "\n".join(lines)


def render_claim_placeholders(content, claims):
    """Expand one literal pass, without modifying claims, quotes, sources or scope.

    Ordinary literal bodies are unchanged. A template must reference every claim
    exactly once. The existing caller's full schema, provenance, quote, content
    size and semantic review checks still apply to the expanded body.
    """
    if not isinstance(content, str) or not _RESERVED.search(content):
        return content
    if _RESERVED.search(_TOKEN.sub("", content)):
        raise ClaimRenderError("CLAIM_TEMPLATE_MALFORMED")
    if not isinstance(claims, list) or not 1 <= len(claims) <= 6:
        raise ClaimRenderError("CLAIM_TEMPLATE_SCHEMA")
    statements = {}
    for claim in claims:
        if (not isinstance(claim, dict) or not isinstance(claim.get("claim_id"), str)
                or re.fullmatch(_ID, claim["claim_id"]) is None
                or not isinstance(claim.get("statement"), str) or not claim["statement"].strip()):
            raise ClaimRenderError("CLAIM_TEMPLATE_SCHEMA")
        if claim["claim_id"] in statements:
            raise ClaimRenderError("CLAIM_TEMPLATE_DUPLICATE")
        statements[claim["claim_id"]] = claim["statement"]
    counts = Counter(_TOKEN.findall(content))
    if any(count != 1 for count in counts.values()):
        raise ClaimRenderError("CLAIM_TEMPLATE_DUPLICATE")
    if set(counts) - statements.keys():
        raise ClaimRenderError("CLAIM_TEMPLATE_UNKNOWN")
    if statements.keys() - set(counts):
        raise ClaimRenderError("CLAIM_TEMPLATE_MISSING")
    return _TOKEN.sub(lambda match: statements[match.group(1)], content)
