"""Bind provenance witnesses to a single claim and its exact assertion parts."""
from collections import Counter
from copy import deepcopy
import re

from evo_ma.agents.evidence import quote_matches, source_evidence
from evo_ma.agents.source_metadata import metadata_part, metadata_scope


def _bound_receipt(claim, sources, observations, counts):
    bound = [source for source in sources if claim.get("source_url") in source.urls
             and claim.get("evidence_event_id") in source.evidence_event_ids]
    if len(bound) != 1:
        return None
    source = bound[0]
    if source.partial or counts[source.request_id] != 1 or not quote_matches(claim.get("quote"), source.text):
        return None
    ob = observations[source.request_id]
    data = ob.payload.get("data")
    if (not isinstance(data, dict) or data.get("text") != source.text or data.get("url") != source.url
            or set(ob.evidence_event_ids) != source.evidence_event_ids):
        return None
    return source, data


def claim_metadata(claims, fragments, sources, context):
    observations = {ob.request_id: ob for ob in context.observations}
    counts = Counter(ob.request_id for ob in context.observations)
    rows = {}
    for claim, fragment in zip(claims, fragments, strict=True):
        bound = _bound_receipt(claim, sources, observations, counts)
        if not bound:
            continue
        source, data = bound
        scope = metadata_scope(claim["statement"], data)
        if not scope:
            continue
        rows[claim["claim_id"]] = {**scope, "request_id": source.request_id,
            "evidence_event_id": claim["evidence_event_id"],
            "parts": [metadata_part(scope, part) for part in fragment["statement_parts"]]}
    return rows


_IDENTITY_LANGUAGE = re.compile(r"\b(?:according to|publish(?:er|ed)|attribut(?:ed|ion)|byline|verbatim|"
                                r"source (?:card|kind|type|origin|identity)|(?:reported|wrote|said)\b|"
                                r"(?:card|publication|article) (?:is|was))\b|据称|署名|出版者|发布者|原话", re.I)


def unchanged_legacy_claims(claims, context):
    """A v49 fact-only approval survives only where its complete bound claims do not use v50 authority."""
    if not isinstance(claims, list) or not claims:
        return False
    observations = {ob.request_id: ob for ob in context.observations}
    counts = Counter(ob.request_id for ob in context.observations)
    sources = source_evidence(context)
    for claim in claims:
        if not isinstance(claim, dict) or not all(isinstance(claim.get(key), str) for key in
                ("statement", "limitations", "source_url", "quote", "evidence_event_id")):
            return False
        bound = _bound_receipt(claim, sources, observations, counts)
        if not bound:
            return False
        statement = claim["statement"]
        scope = metadata_scope(statement, bound[1])
        if scope is None:
            continue
        publisher = scope.get("publisher")
        if (scope["relation"] != "unscoped" or _IDENTITY_LANGUAGE.search(statement)
                or publisher and publisher.casefold() in statement.casefold()):
            return False
        limitation = metadata_scope(claim["limitations"], bound[1])
        if limitation and limitation["relation"] in ("wrong_kind", "wrong_publisher", "wrong_quotation"):
            return False
    return True


def metadata_witness(part_scope, excerpt):
    if not part_scope or part_scope["quote_required"] or not isinstance(excerpt, str):
        return False
    return excerpt in (part_scope["witness"], "receipt:" + part_scope["field"])


_RECEIPT_BASIS = re.compile(r"\b(?:metadata|provenance|receipt|publisher field|source_origin)\b", re.I)
_QUOTED_BASIS = re.compile(r"\b(?:verbatim|literally|quotation|quote|quoted|literal passage)\b", re.I)


def normalized_metadata_witnesses(candidate, scopes):
    """Resolve an explicitly receipt-based model reference to a controller-verified identity span."""
    if not scopes or not isinstance(candidate, dict) or not isinstance(candidate.get("claim_checks"), list):
        return candidate, []
    resolved = []
    checked = deepcopy(candidate)
    for row in checked["claim_checks"]:
        if not isinstance(row, dict) or not isinstance(row.get("claim_id"), str):
            continue
        scope = scopes.get(row["claim_id"])
        parts = row.get("assertion_checks")
        if not scope or not isinstance(parts, list) or len(parts) != len(scope["parts"]):
            continue
        for index, (part, bound) in enumerate(zip(parts, scope["parts"])):
            if not isinstance(part, dict) or not bound or bound["quote_required"] or part.get("assessment") != "supported":
                continue
            span = bound["metadata_span"]
            rationale = part.get("rationale")
            if (part.get("quote_excerpt") != span or not isinstance(part.get("statement_part"), str)
                    or part["statement_part"].strip() != span or not isinstance(rationale, str)
                    or not _RECEIPT_BASIS.search(rationale) or _QUOTED_BASIS.search(rationale)):
                continue
            pointer = "receipt:" + bound["field"]
            if row.get("support_excerpt") == span:
                row["support_excerpt"] = pointer
            part["quote_excerpt"] = pointer
            resolved.append({"claim_id":row["claim_id"], "part_index":index, "original_reference":span,
                             "canonical_reference":pointer, "verified_value":bound["witness"],
                             "evidence_event_id":scope["evidence_event_id"]})
    return (checked, resolved) if resolved else (candidate, [])


def only_identity_words(scope, excerpt):
    if not scope or not isinstance(excerpt, str):
        return False
    text = excerpt.strip(" \t\r\n.,:;").casefold()
    if text.startswith("receipt:"):
        return True
    text = text.removeprefix("source metadata:").strip()
    return any(text == str(scope.get(k) or "").casefold()
               for k in ("publisher", "source_origin", "kind_description", "upstream_url"))
