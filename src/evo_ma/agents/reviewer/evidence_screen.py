"""Risk checks on already bound current citations; never an automatic grade."""
from evo_ma.agents.citation_semantics import citation_concerns
from evo_ma.agents.evidence import quote_matches
from evo_ma.agents.temporal_evidence import assess_source_time


EVIDENCE_ERRORS = {
    "SEMANTIC_SUPPORT_UNVERIFIED": "The attached excerpt has a support risk. Re-check the whole assertion using actual evidence; this warning does not prove it false.",
    "SOURCE_TIME_UNVERIFIED": "The source does not satisfy the controller's date policy. Obtain eligible evidence or preserve the unresolved requirement; do not treat this as factual contradiction.",
}


def bound_sources(check, sources):
    """All receipts matching the already validated selector, not a favored one."""
    return [source for source in sources
            if ("source_request_id" not in check or source.request_id == check["source_request_id"])
            and check["source_url"] in source.urls
            and check["evidence_event_id"] in source.evidence_event_ids
            and quote_matches(check["quote"], source.text)]


def source_time_risk(sources, temporal_policy):
    """A single citation/request cannot pick favorable conflicting date metadata."""
    if len({source.date_metadata for source in sources}) > 1:
        return "SOURCE_TIME_UNVERIFIED", {"time_check": {
            "status": "ambiguous", "blocks_completion": True,
            "reasons": ["CONFLICTING_BOUND_SOURCE_DATE_METADATA"],
            "source_request_ids": sorted({source.request_id for source in sources})[:16],
            "date_truth_verified": False}}
    for source in sources:
        time_check = assess_source_time(source, temporal_policy)
        if not time_check["blocks_completion"]:
            continue
        # The concrete policy and date status belong in trusted diagnostics,
        # without mirroring source content or invented model control fields.
        return "SOURCE_TIME_UNVERIFIED", {"time_check": time_check}
    return None


def source_check_risk(statement, quote, assessment, source, *, semantic_screen, temporal_policy,
                      matching_sources=None, calculated=False):
    risk = source_time_risk([source] if matching_sources is None else matching_sources, temporal_policy)
    if risk:
        return risk
    if semantic_screen and assessment == "supported":
        concerns = citation_concerns(statement, quote, sources=[source] if matching_sources is None else matching_sources)
        if calculated:
            concerns = [item for item in concerns if item['code'] != 'QUANTITY_NOT_ESTABLISHED']
        if concerns:
            return "SEMANTIC_SUPPORT_UNVERIFIED", {"concerns": concerns}
    return None
