"""Claim-to-excerpt provenance, with v1 retained as the comparison baseline."""

from html import escape
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from evo_ma.agents.evidence import (
    match_source_evidence, normalize_whitespace, source_evidence,
)
from evo_ma.contracts import AgentContext, AgentReply, AgentServices, TaskInput, ToolResult
from .agent import ResearcherAgent, SYSTEM_PROMPT, URL_PATTERN, _path

PROMPT_VERSION = "researcher-v2-diagnostic-1"
MAX_REPORT_BYTES = 8192
V2_INSTRUCTIONS = """
Version 2 adds claim-level evidence. Before files.write, put claims in resume_state:
[{"claim_id":"C1","statement":"Exact factual statement appearing in the report",
"source_url":"Observed source URL","quote":"Exact excerpt from fetched text",
"evidence_event_id":"The event for that source fetch",
"limitations":"Applicable version/conditions and any uncertainty"}].
First finish arguments.content, then copy each statement as an exact contiguous
substring of that final content. Keep Markdown characters and field labels if
they lie inside the chosen substring; only whitespace normalization is allowed.
For example, plain 'Label: fact' does not match '**Label:** fact'. Choosing just
the unchanged factual sentence after a formatted label is also valid.
Copy quote from the matching Observation.payload.data.text. Copy evidence_event_id
from that Observation.evidence_event_ids array; source_id and request_id are NOT
evidence event IDs. source_url is the observed URL or its verified redirect alias.

Minimal files.write JSON shape (replace ALL angle-bracket placeholders using the
current public task/source, preserve the repeated statement exactly, and use the
task's requested filename; this template contains no factual answer):
{"schema_version":"1","task_id":"<bound task_id>","kind":"tool",
"payload":{"tool_name":"files.write","arguments":{"path":"report.md",
"mode":"create","content":"<exact statement>\\n\\nSource: <observed URL>"}},
"resume_state":{"claims":[{"claim_id":"C1","statement":"<exact statement>",
"source_url":"<observed URL>","quote":"<exact source-body excerpt>",
"evidence_event_id":"<actual Observation event ID>",
"limitations":"<source-supported conditions or explicitly unknown scope>"}]}}
claims is inside resume_state, not arguments or payload. Add further claim records
for further facts. Never return the placeholders or invent an event to fit them.
Use 1..6 concise claims, covering every important factual statement in the report.
Preserve negation, numbers, units, scope, exceptions and conflicts; an excerpt that
merely contains a related word does NOT establish that the statement follows.
Quotes must occur verbatim in the fetched body (whitespace may differ). A search
snippet or a different source's event cannot substitute for that body. Do not
invent claims just to fill the table. Unsupported claims must be removed or the
missing evidence requested. Limit each quote to 600 characters and statement to
600; limitations to 300. For partial text, limit the conclusion to that excerpt
and say what remains unverified. Different contradictory sources need separate
claims and explicit conditions; do not silently combine them into certainty.

Include the claim source URLs in the report. The role attaches an evidence table;
do not create that table yourself. Keep the report and table below 8 KiB UTF-8.
This mechanical table proves provenance, not semantic correctness or independence.
Only successful search.fetch receipts with nonempty text are eligible. Cached or
synthetic source snapshots must retain their actual origin and must not be called
fresh live web retrievals. Once files.write has succeeded, its trusted receipt
retains validated_claims; later resume_state may contain only concise progress.
Export the written Markdown/TXT file. Submission must cite all claim fetch events
and the matching export event. The export receipt binds its paths/file_sha256 to
the actual write receipt and immutable ArtifactRef; do not invent these receipts.
"""

_DIAGNOSTIC_RULES = {
    "Researcher v2 requires 1..6 claim evidence records.": ("CLAIMS_REQUIRED", "Put 1..6 six-field claim objects inside resume_state.claims, as in the system template."),
    "Claim identifiers must be unique.": ("CLAIM_ID_DUPLICATE", "Assign a different claim_id to each claim."),
    "Every declared claim statement must occur in the report body.": ("CLAIM_STATEMENT_NOT_IN_REPORT", "Copy statement exactly from arguments.content, retaining any Markdown or labels inside that substring. Only whitespace may differ."),
    "The claim quote, source URL and evidence event do not match a fetched body.": ("SOURCE_QUOTE_EVENT_MISMATCH", "Copy quote from source data.text and evidence_event_id from that same Observation.evidence_event_ids, not source_id/request_id; use its observed URL."),
    "Report citations must belong to its claim evidence records.": ("REPORT_CITATION_UNBOUND", "Cite only URLs or redirect aliases proved by the fetch receipts used in your claim records."),
    "The report cites a URL absent from observed source receipts.": ("REPORT_URL_NOT_OBSERVED", "Use only the URLs in the provided successful source receipts."),
    "Research report must cite at least one observed source URL.": ("REPORT_SOURCE_URL_MISSING", "Include the observed source URL in arguments.content."),
    "A research report requires observed source evidence.": ("SOURCE_RECEIPT_REQUIRED", "Request source evidence or clarification; do not invent a receipt."),
    "Write arguments cannot contain model-authored verification metadata.": ("WRITE_METADATA_FORBIDDEN", "Write arguments contain path/content/mode and optionally expected_sha256 only; put claims inside resume_state."),
    "Report and evidence table exceed the 8 KiB limit; shorten the claims and excerpts.": ("REPORT_TOO_LARGE", "Shorten content, statements, quotes and limitations; the generated evidence table counts toward 8 KiB."),
    "Submission lacks a matching validated write, file hash, export and claim evidence events.": ("SUBMISSION_EVIDENCE_MISSING", "Wait for actual files.write and artifacts.export receipts, then cite their exact artifact and all claim fetch/export events."),
    "The requested research tool is unavailable.": ("TOOL_UNAVAILABLE", "Choose a tool in the supplied tool_catalog."),
    "Research files require a relative Markdown or TXT path.": ("REPORT_PATH_INVALID", "Use the task's relative .md/.txt filename without parent, absolute or private paths."),
}
_SAFE_FIELDS = frozenset({"schema_version", "task_id", "kind", "payload", "resume_state", "claims",
    "claim_id", "statement", "source_url", "quote", "evidence_event_id", "limitations", "tool_name",
    "arguments", "path", "content", "mode", "expected_sha256", "artifact_refs", "evidence_event_ids"})
_SAFE_ERROR_TYPES = frozenset({"missing", "extra_forbidden", "string_type", "string_too_short", "string_too_long",
    "string_pattern_mismatch", "list_type", "dict_type", "literal_error", "value_error", "model_type", "too_long"})


def validation_diagnostic(error: Exception) -> dict[str, str]:
    """Emit only static codes, whitelisted field/type names and fixed hints.

    Do not emit str(ValidationError), input values, context, arbitrary model keys,
    report text, excerpts or provider responses. An unrecognized error is generic.
    """
    if isinstance(error, ValidationError):
        details = error.errors(include_input=False, include_context=False, include_url=False)
        detail = details[0] if details else {}
        field = next((part for part in reversed(detail.get("loc", ()))
                      if isinstance(part, str) and part in _SAFE_FIELDS), "unlisted")
        violation = detail.get("type")
        violation = violation if violation in _SAFE_ERROR_TYPES else "schema_error"
        code = "CLAIM_SCHEMA_INVALID" if error.title == "ClaimEvidence" else "REPLY_SCHEMA_INVALID"
        hint = ("Use exactly the six claim fields in the system template with nonempty text. "
                "statement/quote <=600 characters, limitations <=300; put claims under resume_state."
                if code == "CLAIM_SCHEMA_INVALID" else
                "Return the complete AgentReply shape in the system template with bound task_id, kind, payload and resume_state.")
        return {"code": code, "field": field, "violation": violation, "repair_hint": hint}
    rule = _DIAGNOSTIC_RULES.get(str(error)) if type(error) is ValueError else None
    code, hint = rule or ("ACTION_VALIDATION_FAILED", "Follow the complete action schema and evidence rules; no untrusted error detail is retained.")
    return {"code": code, "field": "unlisted", "violation": "guard_check", "repair_hint": hint}


class ClaimEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")

    claim_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
    statement: str = Field(min_length=1, max_length=600)
    source_url: str = Field(min_length=1, max_length=2048)
    quote: str = Field(min_length=1, max_length=600)
    evidence_event_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")
    limitations: str = Field(min_length=1, max_length=300)

    @field_validator("statement", "quote", "limitations")
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Claim fields cannot be blank.")
        return value


def _claims(raw: object, context: AgentContext) -> list[ClaimEvidence]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 6:
        raise ValueError("Researcher v2 requires 1..6 claim evidence records.")
    claims = [ClaimEvidence.model_validate(item) for item in raw]
    if len({claim.claim_id for claim in claims}) != len(claims):
        raise ValueError("Claim identifiers must be unique.")
    sources = source_evidence(context)
    for claim in claims:
        match_source_evidence(sources, source_url=claim.source_url, quote=claim.quote,
                              evidence_event_id=claim.evidence_event_id)
    return claims


def validate_claims(raw: object, content: str, context: AgentContext) -> list[dict]:
    """Bind six-field claims to report text and real fetch receipts, not meaning.

    A trusted file gateway may use this before returning validated_claims. It
    must hash/write the exact final content and never copy model-supplied receipt
    metadata without validation. Runtime/evaluation origin stays in observations.
    """
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Claims need an actual nonempty report.")
    claims = _claims(raw, context)
    normalized = normalize_whitespace(content)
    if any(normalize_whitespace(claim.statement) not in normalized for claim in claims):
        raise ValueError("Every declared claim statement must occur in the report body.")
    citations = {url.rstrip(".,;") for url in URL_PATTERN.findall(content)}
    sources = source_evidence(context)
    allowed_citations = set()
    for claim in claims:
        source = match_source_evidence(sources, source_url=claim.source_url, quote=claim.quote,
                                       evidence_event_id=claim.evidence_event_id)
        # Authorize only aliases in this matching URL/quote/event receipt, not
        # every historical fetch of the same requested URL or another source.
        allowed_citations.update(source.urls)
    if citations - allowed_citations:
        raise ValueError("Report citations must belong to its claim evidence records.")
    return [claim.model_dump() for claim in claims]


def _cell(value: str) -> str:
    return escape(normalize_whitespace(value), quote=False).replace("|", "\\|")


def _evidence_table(claims: list[dict], context: AgentContext) -> str:
    sources = source_evidence(context)
    rows = ["## Claim evidence", "",
            "| Claim | Statement | Source excerpt | Source URL | Event | Conditions / limitations | Retrieval |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    for raw in claims:
        claim = ClaimEvidence.model_validate(raw)
        source = match_source_evidence(sources, source_url=claim.source_url, quote=claim.quote,
                                       evidence_event_id=claim.evidence_event_id)
        retrieval = "partial; full source not verified" if source.partial else "complete returned text"
        values = (claim.claim_id, claim.statement, claim.quote, claim.source_url,
                  claim.evidence_event_id, claim.limitations, retrieval)
        rows.append("| " + " | ".join(_cell(value) for value in values) + " |")
    rows.extend(["", "Excerpt matching verifies provenance only; semantic support still requires review."])
    return "\n".join(rows)


def _receipts(context: AgentContext):
    for index, observation in enumerate(context.observations):
        if (observation.type != "tool" or observation.status not in {"ok", "success"}
                or not observation.evidence_event_ids):
            continue
        try:
            result = ToolResult.model_validate(observation.payload)
        except ValueError:
            continue
        if (result.ok and not result.truncated and result.data.get("truncated", False) is False
                and result.request_id == observation.request_id):
            yield index, result, set(observation.evidence_event_ids)


def _validate_submission(reply: AgentReply, context: AgentContext) -> None:
    """Bind submission to acknowledged writes and exports, never resume_state."""
    writes = []
    receipts = list(_receipts(context))
    for index, receipt, _ in receipts:
        data = receipt.data
        if data.get("tool_name") != "files.write":
            continue
        try:
            path = _path(data.get("path"))
            digest = data.get("sha256")
            if not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                continue
            claims = _claims(data.get("validated_claims"), context)
        except (ValueError, TypeError):
            continue
        writes.append((index, path, digest, {claim.evidence_event_id for claim in claims}))
    cited = set(reply.payload.evidence_event_ids)
    for ref in reply.payload.artifact_refs:
        authorized = False
        for export_index, receipt, export_events in receipts:
            data = receipt.data
            if data.get("tool_name") != "artifacts.export" or ref not in receipt.artifact_refs:
                continue
            paths, hashes = data.get("paths"), data.get("file_sha256")
            if not isinstance(paths, list) or not isinstance(hashes, dict):
                continue
            for write_index, path, digest, claim_events in writes:
                if (write_index < export_index and path in paths and hashes.get(path) == digest
                        and ref.sha256 == digest and claim_events <= cited and export_events & cited):
                    authorized = True
                    break
            if authorized:
                break
        if not authorized:
            raise ValueError("Submission lacks a matching validated write, file hash, export and claim evidence events.")


class ResearcherAgentV2(ResearcherAgent):
    """Opt-in claim provenance checks; v1 remains separately constructible."""

    system_prompt = SYSTEM_PROMPT + V2_INSTRUCTIONS
    prompt_version = PROMPT_VERSION
    validation_diagnostic = staticmethod(validation_diagnostic)

    def invalid_reply_message(self, diagnostics: list[dict]) -> str:
        classifications = [f"attempt-{index + 1}={item['code']}({item['field']},{item['violation']})"
                           for index, item in enumerate(diagnostics)]
        return "Researcher v2 validation failed after one repair attempt: " + "; ".join(classifications)

    def guard(self, reply: AgentReply, task: TaskInput, context: AgentContext,
              services: AgentServices) -> AgentReply:
        is_write = reply.kind == "tool" and reply.payload.tool_name == "files.write"
        content = reply.payload.arguments.get("content") if is_write else None
        if is_write and set(reply.payload.arguments) - {"path", "content", "mode", "expected_sha256"}:
            raise ValueError("Write arguments cannot contain model-authored verification metadata.")
        reply = super().guard(reply, task, context, services)
        if is_write:
            claims = validate_claims(reply.resume_state.get("claims"), content, context)
            final = content.rstrip() + "\n\n" + _evidence_table(claims, context) + "\n"
            if len(final.encode("utf-8")) > MAX_REPORT_BYTES:
                raise ValueError("Report and evidence table exceed the 8 KiB limit; shorten the claims and excerpts.")
            reply.payload.arguments["content"] = final
            reply.resume_state["claims"] = claims
        elif reply.kind == "submit":
            _validate_submission(reply, context)
        return reply
