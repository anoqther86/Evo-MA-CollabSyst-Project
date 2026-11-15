"""Explain actual missing/partial source inputs without a semantic verdict.

This only normalizes an already blocked document review. It does not certify
claims, invent quotations, or replace validated changes requested.
"""
from html import unescape

from evo_ma.agents.evidence import source_evidence
from evo_ma.contracts import AgentReply, canonical_json
from .agent import _ref_key
from .v2 import URL_PATTERN, _read_evidence


def explain_source_block(reply, guarded, task, context, services):
    if (guarded.kind != "submit" or guarded.payload.result_type != "review"
            or guarded.payload.verdict != "blocked" or reply.payload.reviewed_artifacts != task.inputs
            or not task.inputs or any(ref.media_type not in {"text/markdown", "text/plain"} for ref in task.inputs)):
        return guarded
    expected = {_ref_key(ref) for ref in task.inputs}
    if not {_ref_key(ref) for ref in reply.payload.artifact_refs} <= expected:
        return guarded
    reads, fully_read = _read_evidence(task.inputs, context)
    if not reads or fully_read != expected:
        return guarded
    urls = sorted({unescape(url.rstrip(".,;")).rstrip(".,;")
                   for receipt, _ in reads for url in URL_PATTERN.findall(receipt.data["text"])})
    sources = source_evidence(context)
    gaps, events = [], {event for _, ids in reads for event in ids}
    for url in urls:
        matches = [source for source in sources if url in source.urls]
        if not matches:
            gaps.append({"url": url, "status": "missing"})
        elif any(source.partial for source in matches):
            gaps.append({"url": url, "status": "partial"})
            events.update(event for source in matches for event in source.evidence_event_ids)
    if not gaps:
        return guarded
    raw_diagnostic = guarded.resume_state.get("review_validation")
    prior = ({"code": raw_diagnostic["code"][:64]}
             if isinstance(raw_diagnostic, dict) and isinstance(raw_diagnostic.get("code"), str) else None)
    evidence = sorted(events)
    reason = "Source verification is blocked: cited source bodies are missing or partial/truncated. Report claims remain unverified."
    issues = [{"criterion": task.acceptance[0] if task.acceptance else "review evidence",
               "location": "Cited source: " + gap["url"],
               "observed": ("No successful fetched source body is available for this cited URL."
                            if gap["status"] == "missing" else
                            "The actual fetched source body is partial/truncated; unseen text cannot establish support or absence of support."),
               "expected": "Fetch and provide the complete readable source body for " + gap["url"]
                           + ", then re-review the current report and its source-dependent claims.",
               "severity": "blocking", "evidence_event_ids": evidence}
              for gap in gaps[:16]]
    state = {
        "review_checks": [{"criterion": criterion, "assessment": "insufficient",
                           "rationale": "Complete independent source verification is unavailable for this report.",
                           "counterevidence": "This availability check does not establish whether the report's claims are true or false.",
                           "evidence_event_ids": evidence} for criterion in task.acceptance],
        "citation_checks": [], "missing_support_checks": [],
        "source_availability_check": {"origin": "deterministic_current_receipts", "gaps": gaps[:16],
                                      "gap_count": len(gaps),
                                      "prior_validation": prior},
    }
    if len(canonical_json(state).encode()) > 8192:
        state = {"source_availability_check": {"origin": "deterministic_current_receipts",
                                              "gap_count": len(gaps), "prior_validation": prior}}
    services.log("reviewer_source_availability_block", {
        "missing_count": sum(gap["status"] == "missing" for gap in gaps),
        "partial_count": sum(gap["status"] == "partial" for gap in gaps),
        "superseded_validation_code": prior["code"] if prior else None,
    })
    return AgentReply(task_id=task.task_id, kind="submit", payload={
        "result_type": "review", "summary": reason, "artifact_refs": [],
        "evidence_event_ids": evidence, "verdict": "blocked", "reviewed_artifacts": task.inputs,
        "issues": issues}, resume_state=state)
