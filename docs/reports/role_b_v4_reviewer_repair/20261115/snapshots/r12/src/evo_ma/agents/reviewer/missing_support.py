"""Validate bounded evidence-omission findings without inventing source quotes.

This checks provenance and scope, not entailment. Absence from inspected sources
does not prove that a proposition is false.
"""
from html import unescape

from evo_ma.agents.evidence import normalize_whitespace, source_evidence
from evo_ma.contracts import canonical_json
from .agent import ReviewerAgent, _blocked, _ref_key
from .v2 import ASSESSMENTS, CitationError, URL_PATTERN, _bind_citation, _nonempty, _read_evidence, _source_key
from .v3 import _check_failure

GAP_ERRORS = {
    "SUPPORT_GAP_INVALID": "Use at most 16 complete missing_support_checks; no fabricated or empty source quotation is needed.",
    "SUPPORT_GAP_VERDICT": "A missing-support finding cannot support pass. Request changes for the evidence requirement, not a claim that the fact is false.",
    "SUPPORT_GAP_REPORT": "Bind the exact report statement to a complete current artifact-read event.",
    "SUPPORT_GAP_SOURCE": "Name actual unambiguous complete fetched source requests. Missing/partial sources require blocked or further fetching, not an absence finding.",
    "SUPPORT_GAP_COVERAGE": "Inspect all cited URLs and distinct visible fetched bodies before claiming a support gap in the supplied evidence.",
    "SUPPORT_GAP_CRITERION": "Bind the finding to an exact public evidence requirement assessed contradicted; assess the proposition's support as insufficient.",
    "SUPPORT_GAP_ISSUE": "Give a matching issue: precise location, exact statement in observed, concrete remove-or-substantiate action in expected, current read and examined source events.",
}


def gap_block(task, code, index=-1, *, repairable=True, details=None):
    blocked = _blocked(task, GAP_ERRORS[code])
    blocked.resume_state = {"review_validation": {"code": code, "check_index": index, "repairable": repairable}}
    if details is not None:
        blocked.resume_state["review_validation"]["details"] = details
    return blocked


def guard_missing_support(agent, reply, task, context, services):
    """Keep base authorization and v2 evidence checks on the new non-pass path.

All ordinary reviews (especially passes) still use the unchanged v3 guard.
"""
    guarded = ReviewerAgent._guard(agent, reply, task, context, services)
    if (reply.payload.verdict != "blocked" and guarded.kind == "fail"
            and guarded.payload.error_code == "INVALID_REPLY"
            and guarded.payload.message == "Reviewer cited evidence absent from its tool observations."):
        event_block = agent._review_event_block(reply, task, context)
        if event_block is not None:
            return event_block
    if guarded.kind != "submit" or guarded.payload.verdict == "blocked":
        return guarded
    gaps = reply.resume_state.get("missing_support_checks")
    if not isinstance(gaps, list) or not 0 < len(gaps) <= 16:
        return gap_block(task, "SUPPORT_GAP_INVALID")
    if reply.payload.verdict != "changes_requested":
        return gap_block(task, "SUPPORT_GAP_VERDICT")
    reads, fully_read = _read_evidence(task.inputs, context)
    if not reads or fully_read != {_ref_key(ref) for ref in task.inputs}:
        return gap_block(task, "SUPPORT_GAP_REPORT", repairable=False)
    failure = _check_failure(reply, task, context)
    if failure:
        code, index = failure
        blocked = _blocked(task, "Complete the structured public criterion checks.")
        blocked.resume_state = {"review_validation": {"code": code, "check_index": index, "repairable": True}}
        return blocked
    checks = {check["criterion"]: check for check in reply.resume_state["review_checks"]}
    texts = [normalize_whitespace(receipt.data["text"]) for receipt, _ in reads]
    read_events = {event for _, events in reads for event in events}
    cited_urls = {unescape(url.rstrip(".,;")).rstrip(".,;")
                  for receipt, _ in reads for url in URL_PATTERN.findall(receipt.data["text"])}
    sources = source_evidence(context)
    bound_citations, citation_events = [], set()
    citations = reply.resume_state.get("citation_checks", [])
    if not isinstance(citations, list) or len(citations) > 16:
        return _blocked(task, "Malformed or excessive citation checks.")
    for index, check in enumerate(citations):
        if (not isinstance(check, dict) or not isinstance(check.get("assessment"), str)
                or check["assessment"] not in ASSESSMENTS or not _nonempty(check.get("reason"))):
            return _blocked(task, "Each citation needs an explicit assessment and reason.")
        statement = check.get("statement")
        if not _nonempty(statement) or not any(normalize_whitespace(statement) in text for text in texts):
            return agent._citation_block(task, "REPORT_STATEMENT_INVALID", index, sources)
        try:
            bound, _ = _bind_citation(check, sources)
        except CitationError as error:
            return agent._citation_block(task, error.code, index, sources)
        bound_citations.append(bound)
        citation_events.add(bound["evidence_event_id"])

    fields = {"criterion", "statement", "read_event_id", "examined_source_request_ids", "assessment", "reason"}
    for index, gap in enumerate(gaps):
        if (not isinstance(gap, dict) or set(gap) != fields or gap.get("assessment") != "insufficient"
                or not _nonempty(gap.get("reason"))):
            return gap_block(task, "SUPPORT_GAP_INVALID", index)
        statement, event = gap.get("statement"), gap.get("read_event_id")
        if (not _nonempty(statement) or not isinstance(event, str)
                or not any(event in events and normalize_whitespace(statement) in normalize_whitespace(receipt.data["text"])
                           for receipt, events in reads)):
            return gap_block(task, "SUPPORT_GAP_REPORT", index, details={
                "statement_preview": statement[:1200] if isinstance(statement, str) else "invalid type",
                "read_event_id": event[:128] if isinstance(event, str) else "invalid type",
                "current_read_event_ids": sorted(read_events)[:64],
                "statement_found_in_current_report": isinstance(statement, str)
                    and bool(statement.strip()) and any(normalize_whitespace(statement) in text for text in texts)})
        criterion = gap.get("criterion")
        if not isinstance(criterion, str) or criterion not in checks or checks[criterion]["assessment"] != "contradicted":
            return gap_block(task, "SUPPORT_GAP_CRITERION", index)
        request_ids = gap.get("examined_source_request_ids")
        if (not isinstance(request_ids, list) or not 0 < len(request_ids) <= 16
                or not all(isinstance(value, str) and value for value in request_ids)
                or len(set(request_ids)) != len(request_ids)):
            return gap_block(task, "SUPPORT_GAP_SOURCE", index)
        selected = []
        for request_id in request_ids:
            matches = [source for source in sources if source.request_id == request_id]
            identities = {(source.url, source.text, source.evidence_event_ids, source.partial) for source in matches}
            if len(identities) != 1 or any(source.partial for source in matches):
                return gap_block(task, "SUPPORT_GAP_SOURCE", index,
                                 repairable=bool(sources) and not any(source.partial for source in matches))
            selected.append(matches[0])
        urls = set().union(*(source.urls for source in selected))
        relevant = [source for source in sources if source.urls & (cited_urls | urls)]
        if (not cited_urls <= urls or any(source.partial for source in relevant)
                or not {_source_key(source) for source in relevant} <= {_source_key(source) for source in selected}):
            return gap_block(task, "SUPPORT_GAP_COVERAGE", index, repairable=False)
        needed_events = {event} | set().union(*(set(source.evidence_event_ids) for source in selected))
        issue_bindings = [{"same_criterion": issue.criterion == criterion,
                           "has_location": _nonempty(issue.location), "has_fix": _nonempty(issue.expected),
                           "statement_in_observed": normalize_whitespace(statement) in normalize_whitespace(issue.observed),
                           "source_read_events_complete": needed_events <= set(issue.evidence_event_ids)}
                          for issue in reply.payload.issues]
        payload_events_ok = needed_events <= set(reply.payload.evidence_event_ids)
        criterion_events_ok = needed_events <= set(checks[criterion]["evidence_event_ids"])
        if not payload_events_ok or not criterion_events_ok or not any(all(binding.values()) for binding in issue_bindings):
            return gap_block(task, "SUPPORT_GAP_ISSUE", index, details={
                "payload_events_complete": payload_events_ok, "criterion_events_complete": criterion_events_ok,
                "issue_bindings": issue_bindings[:16], "required_evidence_event_ids": sorted(needed_events)[:64],
                "statement": statement[:1200], "criterion": criterion[:1200]})
    for issue in reply.payload.issues:
        check = checks.get(issue.criterion)
        if check is None or check["assessment"] != "contradicted" or not set(issue.evidence_event_ids) & read_events:
            return _blocked(task, "Each defect must identify its contradicted criterion and current report evidence.")
    if citation_events and not any(set(issue.evidence_event_ids) & citation_events for issue in reply.payload.issues):
        return _blocked(task, "Source-backed defects need their actual source event in the issue evidence.")
    state = {**reply.resume_state, "citation_checks": bound_citations}
    if len(canonical_json(state).encode()) > 8192:
        return agent._citation_block(task, "BOUND_STATE_TOO_LARGE", -1, sources)
    completed = reply.model_copy(deep=True)
    completed.resume_state = state
    return completed
