"""Cache-friendly Reviewer with all v3 independent evidence and repair checks."""

from copy import copy
from pydantic import ValidationError

from evo_ma.agents.prompt_layout import PrefixLayoutModel
from evo_ma.agents.evidence import quote_matches, source_evidence
from evo_ma.agents.design_rules import design_conflict, rendered_design_steps
from evo_ma.agents.local_materials import local_material_context, local_services as without_search, validate_source_mode
from evo_ma.agents.citation_semantics import SEMANTIC_POLICY
from evo_ma.agents.evidence_policy import evidence_policy_binding, evidence_policy_fingerprint, resolve_temporal_policy
from evo_ma.agents.temporal_evidence import temporal_context
from evo_ma.contracts import canonical_json

from .v3 import ReviewerAgentV3, _can_repair_checks
from .missing_support import GAP_ERRORS, guard_missing_support
from .v2 import _read_evidence, _bind_citation, CitationError
from .agent import _ref_key, _blocked, _failure
from evo_ma.agents.requirements import (
    HumanDecisionError, human_decision_repair_data, human_requirement_control, validate_human_decisions,
)
from .source_availability import explain_source_block
from .artifact_citations import artifact_citation_urls
from .evidence_screen import EVIDENCE_ERRORS, bound_sources, source_check_risk, source_time_risk
from .verdict_recovery import VerdictRecoveryMixin, INSTRUCTIONS as VERDICT_INSTRUCTIONS
from .report_registry import CODE as PAIR_CODE, PROMPT as PAIR_PROMPT, prepare_report_review, report_registry, registry_view


REVIEW_FIELD_VALUES = {
    "payload.verdict": ["pass", "changes_requested", "blocked"],
    "resume_state.review_checks[].assessment": ["supported", "contradicted", "insufficient"],
    "resume_state.citation_checks[].assessment": ["supported", "contradicted", "insufficient"],
    "resume_state.missing_support_checks[].assessment": ["insufficient"],
}
FORMAT_ERRORS = {
    "REVIEW_CITATION_FIELDS_INVALID": "Each citation requires an object with assessment supported|contradicted|insufficient and a nonempty reason.",
}


class ReviewerAgentV4(VerdictRecoveryMixin, ReviewerAgentV3):
    """No output caching: every verdict still reviews current complete evidence."""

    # A multi-file team gateway executes the whole submitted program as one versioned unit.
    snapshot_tests = False

    system_prompt = ReviewerAgentV3.system_prompt.replace(
        "Missing\ninputs, required tools or evidence: blocked or request the missing information.",
        "Unavailable or partial inputs, tools or sources: blocked or request them. "
        "When complete inspected sources do not support advice required to be evidenced, "
        "use the missing-support procedure below and request removal or substantiation.") + """
Version 4 keeps independent verification for every current report. Shared prompt
prefixes are a provider optimization only, never evidence that a previous verdict
applies. Reinspect changed source bodies, artifact versions, conditions and public
criteria. Discovery now includes broader web and programming documentation; judge
actual origin, requested language/API version, freshness and scope. Search snippets
and topic-index entries are discovery hints, not fetched evidence. A search failure
does not demonstrate a factual contradiction. Do not relax pass checks to save calls.

Before a pass, audit every material assertion across the whole report, including
guidance, recommendations and limitations outside the author's evidence appendix.
One supported check per URL does not establish that all assertions are supported.
Check additional APIs, comparisons, performance claims and inferred advice against
actual fetched evidence and the task's constraints: input restrictions, version,
concurrency, exceptions and compatibility. A recommendation's wording does not
exempt its factual premises. An inference must identify supported premises and
valid reasoning; its label cannot justify a new unsupported API property.
Use review_checks.counterevidence to record the actual extra-advice and scope checks,
and citation_checks for the material source comparisons. Do not copy the author's
claim list as the full inventory. Preserve supported core facts when an extra claim
fails. For unavailable or partial sources, fetch or request the needed source, or block;
do not invent an alternative API's behavior from memory. Once actual source evidence
demonstrates a defect, request a precise removal, correction or missing condition.
Vague or hedged optional advice (for example, considering a different implementation)
still needs evidence for its factual premises and task compatibility. Do not exempt
it because no API is named or because the author calls it an inference.
For why/failure-mechanism questions, check that the actual source supports a cause
or failure path. Silence about a guarantee is not causal evidence; an Inference
label does not supply the missing mechanism. Mark that required part insufficient
when evidence is absent, while preserving narrower supported findings. Check the
affected objects and conditions in negative claims; one failure or counterexample
does not justify a universal negative. Request removal or qualification of an
unsupported optional generalization rather than endorsing it as helpful guidance.
"""
    system_prompt += """
V4 missing-support procedure (distinct from a factual contradiction):
When complete supplied sources were inspected but a material recommendation or
assertion lacks support required by a public criterion, request changes to that
evidence requirement. Do NOT pretend the assertion is factually disproven. State
the bounded finding: the inspected sources do not establish the advice/premise.
Preserve the supported core facts. Name the exact unsupported sentence and report
section in the issue; require its removal or actual supporting source evidence
and applicable conditions. Do not invent properties of an alternative from memory.
Decide the type before constructing checks: actual supporting/contradicting source
passage -> citation_checks; absence of supporting evidence in complete sources ->
missing_support_checks ONLY. Never create a citation entry with an empty quote.

Do not put an empty/fabricated quote for absence in citation_checks. Keep actual
supported comparisons and demonstrated contradictions there with literal quotes.
For each absence finding use resume_state.missing_support_checks (at most 16):
{criterion:exact public evidence requirement, statement:exact report excerpt,
 read_event_id:actual current artifact-read event,
 examined_source_request_ids:[actual complete fetch Observation.request_id],
 assessment:"insufficient", reason:what the inspected sources fail to establish}.
Only these six fields. Include all cited sources and distinct visible versions in
the examined list; no snippet, partial source or failed fetch can prove absence.
The matching review_checks criterion is contradicted because the REPORT violates
the evidence requirement; the proposition itself remains insufficiently supported.
Return changes_requested with a matching actionable issue whose observed includes
the exact statement; its evidence_event_ids, the criterion check and payload must
contain the current read plus the examined fetch events. Requests are not events.
Copy the SAME full statement string into the matching issue's observed, followed
by your explanation. Do not merely paraphrase it there. Use the SAME exact public
criterion string in that issue, its review_check and the missing_support_check.
Missing-support checks can never justify pass. If sources or complete current
artifact reads are unavailable, fetch them or return blocked naming exactly what
is missing. Mere unavailable evidence is not a demonstrated authoring defect.
Keep all state below 8KiB, using brief reasoning and short report/source excerpts.
For changes_requested, include actual supported citation checks for the unaffected
core claims as well as the defect. Do not omit all positive checks after finding
one contradiction; explicitly preserve the valid remainder for the revising agent.
For unavailable sources, report blocked with a specific request for the missing
body and keep the public criterion checks, marking unverified criteria insufficient.
Source/event identifiers printed INSIDE the report are merely the author's claims.
Only actual Observation.evidence_event_ids exist for this review; a cited URL or
an Evidence appendix does not create a fetched-source observation or event.
Distinguish supported individual claims from an overall criterion about EVERY
assertion: one actual counterexample contradicts that overall criterion. Preserve
valid individual citation checks without marking a failed universal criterion supported.
"""
    system_prompt += """
Document coverage policy: use every exact task.acceptance string if supplied.
If acceptance is empty, use the exact unchanged task.goal as the sole criterion
for review_checks, issues and missing_support_checks. Do not invent, truncate,
split or paraphrase criteria merely to fit the format. This fallback does not
resolve unclear business policy: ask a human about material ambiguity and block
unsupported completion. Human updates retain their original task fingerprints.
For HTML, declared script/image/media src and stylesheet href are runtime assets,
not automatic factual citations. Visible URLs and anchor href remain references;
alt/title statements and inline data still need normal scrutiny. A document pass
does not demonstrate rendering, browser interaction or runtime resource availability.
Those requirements need actual trusted execution evidence or an explicit block.
All assessment fields use supported|contradicted|insufficient; only
missing_support_checks.assessment is restricted to insufficient. Verdict is a
separate pass|changes_requested|blocked field. Never map a wrong value to pass.
"""
    system_prompt += "\n" + SEMANTIC_POLICY + """
The trusted operational tail supplies the controller's concrete date policy.
Check publication and update dates separately from retrieval and event dates.
A future scheduled event is not proof it occurred. Missing metadata is unknown;
apply the explicit date/freshness policy without inventing a publication date.
An ineligible source cannot establish either support or contradiction for a
completed verdict. Do not treat a temporal or lexical warning as a proven defect.
"""
    system_prompt += """
Research handoff scope: unrequested does not mean forbidden. Factually grounded
optional implementation suggestions and explicitly unexecuted test ideas need not
be removed simply because the task does not require implementation or testing.
A proposal is not a claim of execution. Block actual unsupported premises, unsafe
or incompatible constraints, and explicit public prohibitions; never invent either
a mandatory deliverable or a ban on useful optional research advice.
"""
    system_prompt += VERDICT_INSTRUCTIONS
    system_prompt += PAIR_PROMPT
    prompt_version = "reviewer-v4-quote-review6-source-scope-calculations"

    def _effective_criteria(self, task):
        return list(task.acceptance) if task.acceptance else [task.goal]

    def _cited_urls(self, task, context):
        return artifact_citation_urls(task, context)

    def _review_contract(self, task):
        criteria = self._effective_criteria(task)
        view = {"criteria_origin": "task.acceptance" if task.acceptance else "task.goal",
                "current_criteria": criteria, "allowed_values": REVIEW_FIELD_VALUES}
        if len(canonical_json(view).encode()) > 6144:
            view["current_criteria"] = []
            view["criteria_omitted"] = len(criteria)
            view["criteria_note"] = "Use exact original task.acceptance, or task.goal when empty; no criterion is waived."
        return view

    def __init__(self, *, cache_layout=True, semantic_screen=True, temporal_policy=None, quote_preflight=True,
                 source_mode="web"):
        self.source_mode = validate_source_mode(source_mode)
        if source_mode == "local_only":
            self.system_prompt += "\nLocal-only assignment. Inspect the authorized local materials and current report. Use their actual identifiers and events. No web retrieval is available. Evaluate fictional or stipulated facts within the given scenario."
            self.prompt_version += "-local"
        if type(cache_layout) is not bool:
            raise TypeError("cache_layout must be a trusted boolean startup option")
        self.cache_layout = cache_layout
        self.temporal_policy = resolve_temporal_policy(temporal_policy, source_mode=self.source_mode)
        self.evidence_policy = evidence_policy_binding(semantic_screen, self.temporal_policy)
        self.semantic_screen = semantic_screen
        if type(quote_preflight) is not bool:
            raise TypeError("quote_preflight must be a trusted boolean startup option")
        self.quote_preflight = quote_preflight

    def step(self, task, context, services):
        from evo_ma.agents.requirements import prepare_role_context, stamp_requirement_reply
        if self.source_mode == "local_only":
            context = local_material_context(task, context)
            services = without_search(services)
        context = prepare_role_context(task, context)
        local_services = copy(services)
        local_services.model = PrefixLayoutModel(services.model, enabled=self.cache_layout,
            trusted_state={"human_requirements": human_requirement_control(task, context),
                           "review_contract": self._review_contract(task),
                           "report_claim_registry": registry_view(report_registry(task, context)),
                           "evidence_policy": self.evidence_policy,
                           "source_time": temporal_context(self.temporal_policy, context)})
        from .code_review import CodeReviewer, code_task
        registry = report_registry(task, context)
        if code_task(task):
            result = CodeReviewer(semantic_screen=self.semantic_screen, temporal_policy=self.temporal_policy,
                                  snapshot_tests=self.snapshot_tests, release_model=services.model).step(task, context, local_services)
        elif (self.quote_preflight and context.phase == "work" and task.task_kind == "review"
              and registry['status'] != 'not_applicable'):
            from .quote_review import review_current_report
            # Raw model is essential: the isolated first audit must not receive
            # report/full-page/prior-judgment text from PrefixLayoutModel.
            result = review_current_report(self, task, context, services, registry)
        else:
            result = super().step(task, context, local_services)
        policy_fingerprint = evidence_policy_fingerprint(self.evidence_policy)
        state = {**result.resume_state, "evidence_policy_fingerprint": policy_fingerprint}
        if len(canonical_json(state).encode("utf-8")) > 8192:
            result = _failure(task, "INVALID_REPLY", "Role state plus evidence-policy binding exceeds 8 KiB.")
            state = {"evidence_policy_fingerprint": policy_fingerprint}
        result = result.model_copy(update={"resume_state": state}, deep=True)
        return stamp_requirement_reply(result, task, context)

    def _guard(self, reply, task, context, services):
        # Reconciliation wraps ordinary and missing-support validation alike.
        return self._recover_guard(reply, task, context, services, self._guard_current)

    def _guard_current(self, reply, task, context, services, *, verified_calculations=frozenset(),
                       verified_metadata=None, verified_source_edits=frozenset()):
        try:
            validate_human_decisions(reply, task, context)
        except HumanDecisionError as error:
            blocked = _blocked(task, str(error))
            blocked.resume_state = {"review_validation": {"code": error.code, "check_index": -1, "repairable": True,
                                                         **error.diagnostic()}}
            self._human_repair_data = human_decision_repair_data(task, context)
            return blocked
        if reply.kind == "submit" and reply.payload.result_type == "review":
            if self.source_mode == "local_only" and reply.payload.verdict == "pass":
                reply = self._check_proposed_design(reply, task, context)
            reply, pair_error = prepare_report_review(reply, task, context)
            if pair_error is not None:
                return pair_error
            if reply.resume_state.get("missing_support_checks", []) != []:
                guarded = guard_missing_support(self, reply, task, context, services)
            else:
                guarded = ReviewerAgentV3._guard(self, reply, task, context, services, verified_source_edits=verified_source_edits)
            if (guarded.kind == "submit" and guarded.payload.result_type == "review"
                    and guarded.payload.verdict == "blocked" and reply.payload.verdict != "blocked"
                    and guarded.payload.summary == "Each citation needs an explicit assessment and reason."):
                checks = reply.resume_state.get("citation_checks", [])
                for index, check in enumerate(checks):
                    if (not isinstance(check, dict) or check.get("assessment") not in ["supported", "contradicted", "insufficient"]
                            or not isinstance(check.get("reason"), str) or not check["reason"].strip()):
                        guarded.resume_state = {"review_validation": {
                            "code": "REVIEW_CITATION_FIELDS_INVALID", "check_index": index,
                            "repairable": _can_repair_checks(reply, task, context, cited_urls=self._cited_urls(task, context))}}
                        break
            guarded = explain_source_block(reply, guarded, task, context, services,
                                           criteria=self._effective_criteria(task))
            return self._screen_evidence(guarded, task, context, verified_calculations=verified_calculations,
                                         verified_metadata=verified_metadata)
        return ReviewerAgentV3._guard(self, reply, task, context, services)

    def _check_proposed_design(self, reply, task, context):
        import re
        reads, _ = _read_evidence(task.inputs, context)
        for receipt, events in reads:
            conflict = design_conflict(task, rendered_design_steps(receipt.data["text"]))
            if not conflict:
                continue
            step, rule = conflict
            events = set(events).union(*(source.evidence_event_ids for source in source_evidence(context)
                                         if quote_matches(rule, source.text)))
            criteria = self._effective_criteria(task)
            owners = [criterion for criterion in criteria if re.search(
                r"\b(?:procedure|algorithm|design|eligibility|allocation|decision rules?)\b", criterion, re.I)]
            owner = owners[0] if len(owners) == 1 else criteria[0] if len(criteria) == 1 else None
            reason = f"The proposed step opens an exception to the assignment's rule: {rule}."
            if owner is None:
                return _blocked(task, f"{reason} Reinspect this step: {step}", sorted(events))
            changed = reply.model_dump(mode="json")
            changed["payload"]["verdict"] = "changes_requested"
            changed["payload"]["summary"] = "Revise the proposed assignment branch to enforce the stated eligibility restriction."
            changed["payload"]["evidence_event_ids"] = sorted(events | set(changed["payload"]["evidence_event_ids"]))
            changed["payload"]["issues"].append(dict(criterion=owner, location="Proposed implementation steps",
                observed=step, expected=reason, severity="error", evidence_event_ids=sorted(events)))
            for check in changed["resume_state"].get("review_checks", []):
                if isinstance(check, dict) and check.get("criterion") == owner:
                    check.update(assessment="contradicted", rationale=reason, counterevidence=step,
                                 evidence_event_ids=sorted(events))
            return type(reply).model_validate(changed)
        return reply

    def _screen_evidence(self, guarded, task, context, *, verified_calculations=frozenset(), verified_metadata=None):
        if (guarded.kind != "submit" or guarded.payload.result_type != "review"
                or guarded.payload.verdict == "blocked"):
            return guarded
        sources = source_evidence(context)
        for index, check in enumerate(guarded.resume_state.get("citation_checks", [])):
            # Earlier guards establish selectors, exact quotes and report anchors.
            try:
                bound, source = _bind_citation(check, sources)
            except CitationError:
                return self._citation_block(task, "SOURCE_URL_INVALID", index, sources)
            identity = (bound["statement"], bound["quote"], source.request_id)
            proposition = (verified_metadata or {}).get(identity, bound["statement"])
            risk = source_check_risk(proposition, bound["quote"], bound["assessment"], source,
                                     semantic_screen=self.semantic_screen and bool(proposition), temporal_policy=self.temporal_policy,
                                     matching_sources=bound_sources(bound, sources),
                                     calculated=identity in verified_calculations)
            if risk:
                return self._evidence_block(task, risk[0], index, "citation_checks", risk[1])
        for index, check in enumerate(guarded.resume_state.get("missing_support_checks", [])):
            examined = set(check["examined_source_request_ids"])
            for request_id in sorted(examined):
                risk = source_time_risk([source for source in sources if source.request_id == request_id], self.temporal_policy)
                if risk:
                    return self._evidence_block(task, risk[0], index, "missing_support_checks", risk[1])
        return guarded

    def _evidence_block(self, task, code, index, field, details):
        blocked = _blocked(task, EVIDENCE_ERRORS[code])
        blocked.resume_state = {"review_validation": {"code": code, "check_index": index,
            "check_field": field, "repairable": True, "details": details}}
        return blocked

    def _diagnostic(self, guarded):
        data = guarded.resume_state.get("review_validation", {})
        if (isinstance(data, dict) and isinstance(data.get("code"), str)
                and data["code"] in {*GAP_ERRORS, *EVIDENCE_ERRORS, *FORMAT_ERRORS, "HUMAN_DECISION_REQUIRED", PAIR_CODE}
                and type(data.get("check_index")) is int and -1 <= data["check_index"] < 16
                and type(data.get("repairable")) is bool):
            return {key: data[key] for key in ("code", "check_index", "repairable")}
        return super()._diagnostic(guarded)

    def _review_event_block(self, reply, task, context):
        blocked = super()._review_event_block(reply, task, context)
        if blocked is not None:
            reads, fully_read = _read_evidence(task.inputs, context)
            expected = {_ref_key(ref) for ref in task.inputs}
            # A missing source prevents pass, but must not prevent repairing an
            # invented event into a truthful, actionable blocked verdict.
            blocked.resume_state["review_validation"]["repairable"] = (
                bool(reads) and fully_read == expected and reply.payload.reviewed_artifacts == task.inputs
                and {_ref_key(ref) for ref in reply.payload.artifact_refs} <= expected)
        return blocked

    def _json_repair_feedback(self, error, task, context, services):
        # Do not echo rejected output/input or ValidationError context values.
        trusted_fields = {"schema_version", "task_id", "kind", "payload", "resume_state", "result_type", "summary",
                          "artifact_refs", "evidence_event_ids", "verdict", "reviewed_artifacts", "issues", "criterion",
                          "location", "expected", "observed", "severity", "artifact_id", "version", "sha256", "media_type",
                          "error_code", "message", "recoverable", "tool_name", "arguments", "review_checks",
                          "citation_checks", "missing_support_checks", "assessment", "reason", "statement", "quote",
                          "rationale", "counterevidence", "source_url", "source_request_id", "evidence_event_id",
                          "read_event_id", "examined_source_request_ids", "applied_memory_ids"}
        failures = ([{"field": [(part if type(part) is int and 0 <= part <= 1000 else
                                 part if isinstance(part, str) and part in trusted_fields else "<unknown_field>")
                                for part in item["loc"][:8]],
                      "type": str(item["type"])[:64]}
                     for item in error.errors(include_input=False, include_context=False, include_url=False)[:12]]
                    if isinstance(error, ValidationError) else [{"type": type(error).__name__}])
        reads, _ = _read_evidence(task.inputs, context)
        references = {"current_read_event_ids": sorted({event for _, events in reads for event in events})[:64],
                      "sources": [{"source_request_id": source.request_id,
                                   "evidence_event_ids": sorted(source.evidence_event_ids), "partial": source.partial}
                                  for source in source_evidence(context)[:16]]}
        services.log("reviewer_contract_failure", {"prompt_version": self.prompt_version, "errors": failures})
        return ("One repair remains within the same two-call limit. The previous proposal failed the public JSON contract, "
                "not a semantic grade. Return a complete AgentReply for the original task and phase. "
                "Keep resume_state below 8192 UTF-8 bytes: concise reasons and short literal excerpts; "
                "preserve exact public criteria and real evidence. Review each statement as actually written; "
                "do not invent an unsupported assertion or copy a paraphrase as an exact report excerpt. "
                "Use missing_support_checks only when a specific actual report statement lacks required support. "
                "Its read_event_id must be an actual current-read EVENT from the list below; source_request_id "
                "is a different identifier. Preserve a valid supported assessment rather than treating formatting "
                "failure as evidence that the report is wrong. Diagnostic DATA: " + canonical_json({
                    "contract_errors": failures, "actual_identifiers": references,
                    "review_contract": self._review_contract(task)}))

    def _guard_repair_feedback(self, reply, guarded, context, services, attempt):
        raw = guarded.resume_state.get("review_validation", {})
        if raw.get("code") == PAIR_CODE:
            if not raw.get("repairable"):
                return None
            return ("One bounded repair remains within the same two-call total. Review EVERY current report pair below, "
                    "using its own attached quote, not a substitute found elsewhere. report_claim_id can fill exact current "
                    "statement/quote/source fields; supply assessment and reason yourself. Every external clause needs support. "
                    "If a quote is insufficient, request a specific replacement or narrower assertion under a real evidence "
                    "criterion; keep unaffected pairs supported. issues[].observed may use {{report_claim:C1}} for its exact "
                    "anchor. Do not invent semantic truth or demand implementation/tests. Diagnostic DATA: "+canonical_json(raw))
        if raw.get("code") == "HUMAN_DECISION_REQUIRED":
            services.log("reviewer_validation_failure", {"prompt_version": self.prompt_version,
                "attempt": attempt, "code": "HUMAN_DECISION_REQUIRED", "reason": raw.get("reason"),
                "row_index": raw.get("row_index")})
            return ("One bounded repair remains. Reconcile the actual active human requests shown in the trusted control tail. "
                    "Return human_decisions with each listed message_id once, disposition, rationale and effect. "
                    "A material conflict requires ask_human with question_type=clarification, not a blocked review. "
                    "Clear controller-applied changes need no unnecessary clarification. Diagnostic DATA: " + canonical_json({
                        "reason": raw.get("reason"), "row_index": raw.get("row_index"),
                        "human_decision_contract": self._human_repair_data}))
        diagnostic = self._diagnostic(guarded)
        if diagnostic and diagnostic["code"] in FORMAT_ERRORS:
            if not diagnostic["repairable"]:
                return None
            services.log("reviewer_validation_failure", {"prompt_version": self.prompt_version,
                "attempt": attempt, **diagnostic})
            return ("One bounded repair remains within the same two-call total. Correct the citation field format "
                    "using actual evidence and preserve the factual judgment; formatting failure is not evidence "
                    "of correctness or error. Do not promote any claim to supported merely to satisfy validation. "
                    "Use exact task.acceptance, or exact unchanged task.goal when acceptance is empty. Diagnostic DATA: "
                    + canonical_json({**diagnostic, "check_field": "citation_checks",
                        "explanation": FORMAT_ERRORS[diagnostic["code"]], "allowed_values": REVIEW_FIELD_VALUES}))
        if diagnostic and diagnostic["code"] in EVIDENCE_ERRORS:
            if (reply.kind != "submit" or reply.payload.result_type != "review"
                    or reply.payload.verdict == "blocked"):
                return None
            services.log("reviewer_validation_failure", {"prompt_version": self.prompt_version,
                "attempt": attempt, **diagnostic})
            return ("One bounded review repair remains within the same two-call total. "
                    "A support-risk or date-policy warning is not proof that the report is false. "
                    "Compare the whole assertion and conditions with actual eligible evidence; use a better literal "
                    "excerpt only if it is present. Preserve valid facts and genuine defects. If support remains "
                    "unresolved, return blocked or request evidence; never invent a contradiction or relabel to pass. "
                    "Diagnostic DATA: " + canonical_json({**diagnostic,
                        "check_field": raw["check_field"], "details": raw["details"],
                        "allowed_values": REVIEW_FIELD_VALUES,
                        "criteria_rule": "Use exact original task.acceptance, or task.goal when empty."}))
        if diagnostic and diagnostic["code"] in GAP_ERRORS:
            if (reply.kind != "submit" or reply.payload.result_type != "review" or reply.payload.verdict == "blocked"
                    or guarded.kind != "submit" or guarded.payload.result_type != "review"
                    or guarded.payload.verdict != "blocked"):
                return None
            services.log("reviewer_validation_failure", {"prompt_version": self.prompt_version, "attempt": attempt, **diagnostic})
            if not diagnostic["repairable"]:
                return None
            return ("One bounded review repair remains; all repairs share the two-call limit. "
                    "Use the original task, actual complete report and source observations. "
                    "Preserve supported facts and concrete findings; never manufacture a quote, "
                    "silently edit the report, or change an unsupported finding to pass to satisfy validation. "
                    "Use missing_support_checks only for an evidence-requirement violation, "
                    "not a claim that absent evidence disproves the proposition. Return a complete AgentReply "
                    "For SUPPORT_GAP_REPORT, copy an exact original report assertion into statement, not your diagnostic prose. "
                    "If the defect concerns the report ATTACHED QUOTE while the complete source supports the fact, "
                    "use citation_checks with that original attached excerpt assessed insufficient and a matching issue "
                    "that identifies its uncovered clause. Do not claim the complete source lacks the fact. "
                    "A better source excerpt may be proposed as a correction, never silently substituted to justify pass. "
                    "with specific removal or substantiation feedback. Diagnostic DATA: " + canonical_json({
                        **diagnostic, "explanation": GAP_ERRORS[diagnostic["code"]],
                        "details": guarded.resume_state["review_validation"].get("details", {}),
                        "retained_findings": guarded.resume_state.get("pending_review_conflict")}))
        feedback = super()._guard_repair_feedback(reply, guarded, context, services, attempt)
        if feedback is not None:
            feedback = ("For a renderer-backed report you may use citation_checks rows with report_claim_id, assessment, reason "
                        "to copy the exact CURRENT statement and OWN attached quote from the trusted registry. "
                        "Use {{report_claim:C1}} in issue.observed for its exact anchor. This does not judge support for you. "
                        "A defective attached quote is not missing support from a full page that supports the fact; "
                        "remove that inappropriate gap record and request a precise citation correction. " + feedback)
        if feedback is not None and diagnostic and diagnostic["code"] == "REVIEW_EVENT_INVALID":
            feedback += (" A source/event identifier written inside the report is not an actual tool observation. "
                         "If no source body is available, return blocked with a specific request for that body; "
                         "retain exact public criterion checks as insufficient, cite only the actual current read, "
                         "and do not claim a factual contradiction or pass based on the report's own citations.")
        if feedback is not None and diagnostic and diagnostic["code"] in {"QUOTE_INVALID", "QUOTE_NOT_EXACT"}:
            reads, _ = _read_evidence(guarded.payload.reviewed_artifacts, context)
            feedback += (" If this check describes absent support in complete inspected sources, do not create a quotation "
                         "for words that are not present. Move that finding into missing_support_checks using the six-field "
                         "schema in the system procedure and keep real positive/contradiction quotes in citation_checks. "
                         "Request precise removal or substantiation under the public evidence criterion, preserving core facts. "
                         "Copy the SAME exact report statement into the gap and matching issue.observed, then explain its missing support. "
                         "Use the SAME public criterion across that issue, review_check and gap. All three evidence arrays "
                         "(issue, review_check, payload) must include current-read and examined-source EVENT IDs. "
                         "If the source itself is unavailable or partial, return a specific blocked explanation instead. "
                         "Actual identifiers (DATA): " + canonical_json({
                             "current_read_event_ids": sorted({e for _, events in reads for e in events})[:64],
                             "sources": [{"source_request_id": s.request_id,
                                          "evidence_event_ids": sorted(s.evidence_event_ids), "partial": s.partial}
                                         for s in source_evidence(context)[:16]]}))
        if feedback is not None:
            feedback += (" If task.acceptance is empty, copy the exact unchanged task.goal as the sole criterion. "
                         "Allowed field values (trusted DATA): " + canonical_json(REVIEW_FIELD_VALUES))
        return feedback
