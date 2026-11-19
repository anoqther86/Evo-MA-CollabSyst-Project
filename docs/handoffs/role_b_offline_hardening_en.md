# Role B offline hardening: framework integration handoff

Date: 2026-11-19. Audience: the teammate Codex implementing the public framework, with the tools/deliverables owner and Role B owner. This is an implementation contract and acceptance plan, not a record of completed framework integration or a teacher-task score.

## 1. Scope and verification status

This local work starts from published Role B v4.2 commit `59221215a30e436a8d36634bbb43c1232f5f6902`, on branch `feat/role-b-offline-hardening`. It hardens Role B's review format, open-goal document acceptance, citation risk screening, source dates and evidence-policy binding. It does not unilaterally change public role identities, supply the other teammates' real agents, or replace the public Dispatcher.

Final integrated offline regression: **1,873 passed in 101.90 seconds, no failures or skips**, against the installed immutable `role-b-offline-hardening-r2-python311.sif` candidate with networking disabled. Its SHA-256 is `b29b9f80005806c276b8f3957c329f8d302aaba64563deb66c4087fac9d3a548`; installed package sources match the local snapshot. See the [verification report and raw artifacts](../reports/role_b_offline_hardening_20261119/README.md). No new paid API campaign or live teacher-task run was performed. The six teacher tasks remain ungraded; an offline protocol test is not a task completion result. Nothing in this handoff authorizes a push.

Read these alongside the current source before implementing:

- [Mid-term integration audit](../reports/midterm_offline_20261119/INTEGRATION_AUDIT.md): source-confirmed gaps in this local checkout and the teacher's actual workflow.
- [Development ownership and public interfaces](../design/02_development_guide_for_codex.md).
- [Framework getting started](../modules/GETTING_STARTED.md).
- [Historical v4.2 recovery handoff](../reports/role_b_v42_research_recovery/INTEGRATION_HANDOFF.md): useful provenance; its version and write checks predate the new evidence policy.

Findings about framework defaults describe this checkout. Inspect a teammate's actual integration branch before claiming the same gaps still exist there. Do not copy local campaign scripts into production and infer that their experiment-specific assumptions are suitable for all users.

## 2. Ownership and dependency order

| Stage | Owner | Deliverable and prerequisite |
| --- | --- | --- |
| 1. Agree identities and permissions | FENG / public harness owner, with all role owners | Trusted actor/persona/capability configuration; session and private-memory isolation. Resolve this before broadening contracts or routing teacher actors. |
| 2. Install the real execution path | FENG + C / tools and deliverables owner | Real worker selection, `AgentServices`, model accounting, authorized `ToolGateway`, real immutable artifacts, source/read/test receipts. Registry replacement alone is insufficient. |
| 3. Wire requirement updates | FENG, using Role B helpers | Human Inbox to atomic `apply_human_update`, explicit conflict-resolution IDs, stale result rejection, receipt snapshots. |
| 4. Wire evidence policies and audited writes | FENG + C, with Role B | Trusted startup policy, accepted-guard provenance, current task/source/policy/report bindings, verified write receipts. Enable `proposal_audit=True` only with this bridge. |
| 5. Route review and rework | FENG + author capability owners | Exact artifact versions into Reviewer; actionable issues back to the responsible author; revised artifacts and fresh review. |
| 6. Add Task 1 → Task 2 continuity | FENG + C | Explicit authorized history and artifact imports, prior decisions, task lifecycle and accounting. Same group scope alone is insufficient. |
| 7. Validate integration | Joint, independently scored | Offline acceptance checks first; subsequently a separately authorized and separately accounted live campaign. Export actual dialogue, artifacts, decisions and usage. |

Role B owns the Researcher/Reviewer implementation and its guards, prompts and focused regression tests. It does not own a booking app, Git release actor, browser renderer, database, production process launcher, group-session persistence or authentication of Human Inbox messages. C owns actual tool execution, artifact materialization and deliverable checks. The harness owner owns the effective task, actor routing, ledger, human provenance and task transitions.

## 3. Actor/persona/capability mapping: agree it before changing `RoleId`

Current public identities are `coordinator`, `researcher`, `coder`, `reviewer`:

- `src/evo_ma/contracts/models.py`: `RoleId`, `Message`, `TaskInput`, strict `AgentContext`.
- `src/evo_ma/runtime/registry.py`: `AgentRegistry.register`, `resolve`, `default_registry`.
- `src/evo_ma/runtime/dispatcher.py`: participant validation, task assignment, scope/artifact checks and worker dispatch.

The teacher's visible actors differ from these backend capabilities:

| Scenario | Visible actors | Role B contribution; responsibilities still to route |
| --- | --- | --- |
| Software | `lead`, `dev`, `qa`, `release` | Review capability supports QA. Research can be invoked by an authorized actor for technical evidence; it is not an automatic fifth visible actor or a replacement release manager. |
| Newsroom | `chief_editor`, `reporter`, `fact_checker`, `editor` | Research supports reporting and sources; review supports fact checking. Editorial composition, publication versions and coordination need their own agreed responsibilities. |
| Fund | `fund_manager`, `research`, `risk`, `marketing` | Research supplies evidence; review assesses claims/requirements. Portfolio objectives, user preferences, allocation decisions and presentation delivery are separate responsibilities. |

Implement a trusted adapter or agree a coordinated public schema extension. Do **not** silently add the twelve actor names to `RoleId`, cast an arbitrary string, or inject undeclared persona fields into `AgentContext`. Do not derive identity, tool grants or permissions from the task body or a model-authored role label.

A controller configuration should distinguish at least scenario/session ID, visible actor ID, persona instructions, backend capability selection, allowed tools, private memory namespace and workspace namespace. This is a design requirement, not an existing public configuration class. If two visible actors share `researcher` or `reviewer`, the current registry key does not distinguish them: use an agreed adapter/instance mapping and prevent their private memory or workspace from aliasing. Log both the visible actor and actual capability invoked. Keep a capability's internal critic call distinct from another visible actor speaking; the Researcher critic is not the independent Fact-Checker/QA/Risk actor.

Acceptance: four intended visible actors can participate in each group, their responsibilities are explicit, tool grants are minimal, and cross-scenario/private-state leakage is rejected. A malicious source containing a new actor name or permission request must have no effect.

## 4. Real registry and ToolGateway integration

The current `default_registry()` creates scripted worker agents. `src/evo_ma/role_worker.py::main` invokes `FakeSandboxBackend(default_registry(...))`. The inspected `Dispatcher.create_run` rejects non-mock cases, `_graph_step` constructs `RoleExecutionRequest(mode="mock")`, and it rejects a non-mock receipt. A successful default CLI invocation therefore proves neither real Role B execution nor real multi-agent collaboration.

Relevant interfaces are in `src/evo_ma/contracts/services.py`:

```python
Agent.step(task, context, services) -> AgentReply
ModelClient.generate_json(messages, schema, budget) -> ModelResult
ToolGateway.execute(request: BoundToolRequest) -> ToolResult
SandboxBackend.run_role(request: RoleExecutionRequest) -> RoleExecutionResult
```

`AgentServices` carries the worker-local model, filtered memories, permitted tool names and logger. It is not serialized into the task. Agents request tools through `AgentReply(kind="tool")`; the controller binds and executes them. `src/evo_ma/runtime/dispatcher.py::_process_tool` is the current receipt/observation insertion point to inspect. `ResearchSearchTools.execute` in `src/evo_ma/tools/research_search.py` supplies search/fetch behavior; it is not the complete files/test/export gateway.

This minimal registration example uses existing APIs but is **only the registration layer**, not a working real-mode launcher:

```python
from evo_ma.agents.researcher.v4 import ResearcherAgentV4
from evo_ma.agents.reviewer.v4 import ReviewerAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.runtime.registry import default_registry

# Values come from trusted run configuration, agreed with the human where needed.
policy = TemporalPolicy(
    as_of=run_config["as_of"],
    max_age_days=run_config.get("max_age_days"),
    require_publication_date=run_config.get("require_publication_date", False),
)
researcher = ResearcherAgentV4(proposal_audit=True, temporal_policy=policy)
reviewer = ReviewerAgentV4(temporal_policy=policy)
registry = default_registry()
registry.register("researcher", researcher, replace=True)
registry.register("reviewer", reviewer, replace=True)
# Coordinator/Coder remain the configured defaults until their owners install them.
```

The production worker must construct equivalent trusted instances in its own process, inject the actual model and logger, propagate all model usage (including critic/repair calls), and return a correctly bound execution receipt. Do not serialize a Python registry into model input. Distinguish explicit mock/real execution throughout launch, receipts and public run status; do not simply remove one guard and accept mixed-mode output.

For each tool request, bind run/task/caller/scope/request identity from controller state, not model arguments. Reject unauthorized paths and artifacts. Preserve immutable artifact ID/version/hash and actual `Observation.evidence_event_ids`. Request IDs and event IDs are not interchangeable. Reviewer can request reads, search/fetch and controlled `code.test`; it must not receive arbitrary code-edit/shell permissions to repair the author's work itself.

## 5. Human Inbox bridge and stale-work rejection

The existing generic `_consume_inbox` records an answer/decision observation but does not implement the Role B requirement-update protocol. Use the actual helper in `src/evo_ma/agents/requirements.py`:

```python
from evo_ma.agents.requirements import (
    apply_human_update, completion_receipt,
    reply_is_current, requirement_fingerprint,
)

# Controller has authenticated, scope-filtered and deduplicated this real message.
before = requirement_fingerprint(task, context)
task, context = apply_human_update(
    task, context,
    message_id=inbox_message_id,
    content=actual_human_text,
    expected_fingerprint=before,
    goal=resolved_goal,                 # None if no goal amendment is established.
    acceptance=resolved_acceptance,     # None if no criteria amendment is established.
    resolved_message_ids=explicitly_resolved_prior_human_ids,
)
# Persist task and context atomically before scheduling the next role step.
```

The helper returns updated copies and retains task identity, scope and budget. A resolution ID must name a unique actual earlier human message in the same scope; at most 16 may be supplied. It rejects stale fingerprints and duplicate message IDs. The caller must determine the effective goal/criteria from the actual human decision; it must not invent an answer for an ambiguous request. The helper itself does not authenticate arbitrary JSON.

Important behavior:

- An agent that has declared a material conflict must ask for clarification. Another unrelated human message, an `applied`/`compatible` label, or a newer fingerprint does not clear it. The controller must explicitly link the resolving message to the prior ID through `resolved_message_ids`.
- A clear controller-applied amendment need not ask for another confirmation. An unresolved ambiguity must remain unresolved. Preserve the actual question, answer, IDs, event order and effective requirements in the run record.
- On receiving a role result, compare it to the **current** task/context using `reply_is_current`. If a human amendment arrived while the role was running, retain the old result for audit/accounting but do not release it as a current completion.
- Completion tool receipts must bind the requirements that were current when execution started, not when it finished:

```python
request_task = task.model_copy(deep=True)
request_context = context.model_copy(deep=True)
result = gateway.execute(bound_request)
result = completion_receipt(result, request_task, request_context)
# The helper tags code.test, files.write and artifacts.export receipts.
# Append an actual observation/event; do not replace the snapshot with latest context.
```

Old test results, report approvals and review passes cannot establish satisfaction of a changed goal, acceptance list, source body, artifact or evidence policy. Preserve them as historical evidence, not current authorization. The local bridge at `scripts/local/evaluate_role_b_v4_application_repair.py::ApplicationRun` illustrates requirement updates, but its synthetic inputs are experiment fixtures, not real teacher dialogue.

## 6. Trusted temporal and citation policy

Owning sources:

- `src/evo_ma/agents/temporal_evidence.py`: `TemporalPolicy`, `source_date_metadata`, `assess_source_time`, `temporal_context`.
- `src/evo_ma/agents/evidence_policy.py`: `resolve_temporal_policy`, `evidence_policy_binding`, `evidence_policy_fingerprint`.
- `src/evo_ma/agents/citation_semantics.py`: `citation_concerns`, `SEMANTIC_SCREEN_VERSION`, shared model policy.
- `src/evo_ma/agents/evidence.py`: literal successful source receipts and their date metadata.
- `src/evo_ma/tools/research_search.py`: bounded reported metadata from actual discovery/fetch results.

Both V4 constructors accept `semantic_screen=True` and `temporal_policy=None`. Only a trusted `TemporalPolicy` instance or `None` is accepted. `None` resolves **at construction time** to the current UTC calendar date, with no age limit and no publication-date requirement. This is a future-date guard, not a promise that evidence is recent or that undated evidence is unusable. For a reproducible run, construct one explicit policy, log it and share it with both agents. Pin the policy for a resumed run; reconstructing defaults on a later date changes the policy and invalidates the old approval.

`TemporalPolicy` fields are `as_of` (ISO YYYY-MM-DD), `max_age_days` (optional bounded nonnegative integer), and `require_publication_date` (boolean). A historical task may legitimately require older sources: choose its cutoff/window intentionally. Do not infer a hidden freshness window from arbitrary task text, hardcode a teacher date, or set a stringent global window to make one evaluation pass. If the user changes the cutoff or freshness requirement, update the trusted run configuration and require fresh validation.

Keep dates distinct:

| Field / case | Meaning and current handling |
| --- | --- |
| `published_at` | Publisher-reported publication date. Required for an age-window check; absence is unknown, not invented from retrieval time. |
| `updated_at` | Publisher-reported modification date. A value after cutoff blocks the source; update before publication is invalid. Current freshness uses publication age, not update age. |
| `event_date` | Event date, possibly a planned future event. A future scheduled event is permitted if the source was available by cutoff; it does not prove the event occurred. |
| `retrieved_at` | Actual retrieval timestamp. It is not publication time and must not make old or undated content fresh. |
| Missing publication | `unknown`; blocks when publication is required or an age window is set. Default policy permits it with uncertainty retained. |
| Ambiguous/malformed dates | `invalid`, blocked; locale/relative dates and timezone-free timestamps are not silently guessed. |
| Publication/update after cutoff | `future`, blocked for completion support. An earlier retrieval timestamp does not repair it. |
| Historical evidence retrieved later | Retrieval after cutoff alone is not disqualifying. Current date checks cannot prove the page's historical content; an archive/version receipt may be needed. |

Metadata is publisher/fetcher reported, **not independently verified**. Keep `date_metadata_origin`, extraction errors and `date_metadata_verified=False` where supplied; do not promote a search snippet to a fetched body. A scheduled announcement and a retrospective result require different claims. For example, an end-of-year request issued before year end must explicitly distinguish a current forecast/scenario from a later retrospective; do not assert future actual results. This is a general temporal rule, not a special-case answer to the fund prompt.

V4 Reviewer checks all receipts matching an already-bound citation selector. Conflicting date metadata for that selection blocks it, even if each date would individually be eligible; byte-identical duplicate metadata remains usable. The same rule covers code API citations and each examined request in missing-support checks. A request ID, URL and exact quote must not select a favorable date from conflicting duplicates. Do not silently deduplicate away the conflict in the gateway.

`citation_concerns` returns conservative risks for some quantity/unit, negation, missing-condition and disjoint-English-excerpt cases. No warning is not proof of entailment. Warnings do not prove a proposition false. Keep whole compound claims, scope, conditions, calculations and contrary evidence visible to the model. Derived calculations need supported premises and separately inspectable reasoning; a label such as “inference” does not supply a missing fact. Multilingual/paraphrase coverage is limited and false alarms are possible. Obtain a better actual excerpt, qualify the assertion or preserve uncertainty; never change a claim to `contradicted` merely because the lexical screen or date check blocked it.

The current semantic screen version is `citation-risk-screen-2`. It handles bounded scientific quantities and the affirmative phrase “not only”; dotted software versions are deliberately not compared as ordinary numeric quantities. Compound claims, numeric associations, monetary scales and conditions still require semantic judgment. For example, “online mode” versus “only offline mode” can share enough wording for this limited condition heuristic to abstain. Do not interpret this as compatibility or sufficient support.

The complete evidence binding contains schema version, semantic screen version (or disabled state) and temporal policy. Its fingerprint must travel with approvals, writes and current review provenance. A changed date, age requirement, screen setting or policy version invalidates old approval even if the artifact bytes are identical. Neither task text, source text, nor model resume state may choose this policy.

## 7. Current Researcher critic schema and bounded repair

Source: `src/evo_ma/agents/researcher/proposal_audit.py`. Current identifiers:

```text
AUDIT_VERSION = research-proposal-audit-v43-format1
JUDGMENT_SCHEMA_VERSION = 2
JSON-schema title = ResearchProposalAuditV2
```

Use `ProposalJudgment.model_json_schema()` from the installed version. The schema-version marker is in the trusted audit input; do not add an undeclared `schema_version` field to the strict judgment JSON. The public `AgentReply` remains unchanged.

| Field | Allowed values / requirements |
| --- | --- |
| `verdict` | `pass`, `revise`, `insufficient` |
| All `claim_checks`, `step_checks`, `criterion_checks`, `report_checks` assessments | `supported`, `revise`, `insufficient` |
| `criterion_checks[].coverage` | Required: `addressed`, `explicit_gap`, `unresolved` |
| Criterion identity | Every exact current acceptance string once; exact goal if acceptance is empty |
| Step identity | Actual controller `step_catalog` indices, not arbitrary prose numbering |
| Report axes | `source_entailment`, `recommendation_preconditions`, `task_preservation`, `handoff_completeness`, exactly once each |

A canonical criterion row is:

```json
{"criterion":"<exact current criterion>","assessment":"supported","coverage":"addressed","rationale":"<specific bounded reason>"}
```

`supported` judges the handling of the criterion; coverage describes whether it was addressed or honestly left as a gap. A supported `explicit_gap` can make a safe partial research handoff acceptable to the internal critic; it does not mark the user's full task complete. `unresolved` coverage cannot pass. All the other obligation, claim/source and actionable issue guards still apply.

Legacy normalization is intentionally narrow: missing-coverage `assessment=addressed` or `explicit_gap` becomes the equivalent supported+coverage pair. Missing-coverage legacy `revise`/`insufficient` retains that adverse assessment and receives `coverage=unresolved`. **`assessment=supported` without coverage remains invalid.** No normalization changes the top-level verdict or erases a negative finding. Unknown fields remain errors.

`audit_proposal(..., max_attempts=2, evidence_policy=None)` allows one critic request and at most one judgment repair on the shared budget. `max_attempts` may be only 1 or 2. Repair diagnostics use exact trusted field paths and allowed enum values from the trusted schema; rejected raw/error-context strings do not become repair instructions. Preserve prior adverse signals across repair. A malformed result, transport failure, exhausted budget or unresolved rejection must not become a pass or trigger an unlimited retry loop. This limit is per proposal audit, not the entire run: author retries and later steps remain subject to their own bounds and the common campaign budget.

The new offline regression suite replays actual frozen v4.2 malformed judgments that used bare criterion `supported`. They are still rejected, now with an explicit missing-coverage diagnostic. This establishes format safety; it does not establish that a live model now generates valid or correct judgments more often.

## 8. Audited writes: required production boundary

Relevant APIs:

- `ResearcherAgentV4(..., proposal_audit=True, ...)` in `researcher/v4.py` invokes the critic before an accepted report write and checks completion receipts.
- `audit_proposal`, `audit_source_fingerprint`, `report_digest`, `require_audited_completion` in `researcher/proposal_audit.py`.
- `validate_claims` in `researcher/v2.py` and `validate_handoff` in `researcher/handoff.py`: inherited receipt metadata required alongside the new audit stamp.
- `requirement_fingerprint` and `completion_receipt` in `agents/requirements.py`.
- `evidence_policy_binding` and `evidence_policy_fingerprint` in `agents/evidence_policy.py`.

The approved report is bound to report SHA-256, exact source snapshot fingerprint, current requirements fingerprint, critic version and evidence-policy fingerprint. The policy is also included in the critic input and audit cache identity. Do not trust a model-authored `proposal_audit` dictionary. Only the controller's authenticated, guard-accepted role result can establish pending write authorization, and that authorization must be persisted as trusted controller state if execution crosses a process/restart boundary.

At the accepted `files.write` action boundary, the adapter must check at least the following. This is a **minimal proposed adapter check**, not a replacement for path/identity/permission validation or accepted-guard authentication:

```python
from copy import deepcopy
from evo_ma.agents.researcher.proposal_audit import (
    AUDIT_VERSION, audit_source_fingerprint, report_digest,
)
from evo_ma.agents.requirements import requirement_fingerprint
from evo_ma.agents.evidence_policy import evidence_policy_fingerprint

# reply must already be the authenticated, guard-accepted Researcher output.
# task/context are the current authoritative pre-write snapshot.
stamp = deepcopy(reply.resume_state.get("proposal_audit"))
content = reply.payload.arguments["content"]
expected = {
    "verdict": "pass",
    "report_sha256": report_digest(content),
    "source_fingerprint": audit_source_fingerprint(context),
    "requirements_fingerprint": requirement_fingerprint(task, context),
    "critic_version": AUDIT_VERSION,
    "evidence_policy_fingerprint": evidence_policy_fingerprint(trusted_policy_binding),
}
if not isinstance(stamp, dict) or any(stamp.get(k) != v for k, v in expected.items()):
    raise ValueError("Current report, evidence, requirements and policy require a fresh accepted audit.")
# Store this accepted authorization under the bound request ID, then execute once.
```

Before execution, also call `validate_claims(reply.resume_state.get("claims"), content, request_context)` against the final content and real current fetch receipts. Retain its normalized result for `data.validated_claims`; do not copy an arbitrary model field with that name. Validate any structured handoff with `validate_handoff(reply.resume_state.get("handoff"), request_task)` and preserve the validated partial/full status as `data.validated_handoff` when present. These inherited V2/V3 receipt fields are still required; the proposal-audit stamp does not replace them. Claim validation establishes literal provenance and report association, not semantic truth.

After actual successful write, verify the actual persisted bytes (not merely the requested content) match the approved digest. A successful, nontruncated `ToolResult` must identify the bound request, `data.tool_name="files.write"`, actual `data.path` and `data.sha256`. Attach the normalized claims, validated handoff when present, and verified audit stamp as `data.validated_proposal_audit`; apply `completion_receipt` using the request-start snapshot, and append the actual receipt with genuine event IDs. Failed writes and uncertain outcomes must not receive an approval receipt. If restart leaves an uncertain side effect, inspect it; do not blindly repeat the write.

Before export/submit, `ResearcherAgentV4._check_completion_policy` selects the actual latest write receipt for each path (or a receipt matching the submitted artifact hash), revalidates its `validated_claims` against current sources, and applies the current semantic/date policy again. It does not take release claims from model resume state. This recheck applies even when `proposal_audit=False`, so an old provenance-valid report cannot bypass a newly configured evidence policy merely by exporting it later.

With the audit enabled, `require_audited_completion` additionally accepts only current successful write receipts with matching content, requirements, critic version, supplied evidence-policy hash and **exact current source fingerprint**. This binding intentionally covers all eligible fetch receipts in the current context; even a newly added unrelated eligible fetch can require a fresh audit. Do not quietly narrow that binding in the gateway to improve cache reuse. Source/body changes after writing therefore cannot reuse the old audit pass. The controller still must authenticate the accepted role result, perform the real write and populate trusted receipt fields; Role B cannot establish these facts from model state alone.

`scripts/local/evaluate_research_recovery_v42.py::ResearchRecoveryRun.tools` is a **historical** example of attaching `validated_proposal_audit`; it does not implement the new policy-fingerprint check. Do not run that old profile as the new production gateway or modify its frozen campaign records. Likewise, hashes are bindings, not cryptographic proof that untrusted external JSON passed a guard. Keep accepted-audit provenance under controller control.

Acceptance: policy-only changes, source-body changes, human updates, artifact edits, forged model stamps, failed writes and export of different bytes all fail closed. A valid accepted write can export/submit without being falsely blocked. Preserve any partial-handoff status: critic acceptance does not turn partial research into full task success.

## 9. Reviewer: code, documents and actionable rework

Current owners:

- `reviewer/v4.py::ReviewerAgentV4`: effective document criteria, current review contract, evidence policy and bounded diagnostic repair.
- `reviewer/code_review.py::CodeReviewer`, `code_task`, `evidence`: executable evidence, exact code anchors and optional API-source comparisons.
- `reviewer/v2.py`, `v3.py`: literal citation binding and independent verification guards.
- `reviewer/missing_support.py`: lack-of-support findings on complete inspected sources.
- `reviewer/source_availability.py`: actionable missing-source blocks.
- `reviewer/artifact_citations.py`: HTML citation inventory; not a renderer/sanitizer.
- `reviewer/evidence_screen.py`: conservative semantic/time risks on already-bound sources.

The Reviewer schema is distinct from the Researcher critic:

| Field | Values |
| --- | --- |
| Review verdict | `pass`, `changes_requested`, `blocked` |
| `review_checks[].assessment`, `citation_checks[].assessment` | `supported`, `contradicted`, `insufficient` |
| `missing_support_checks[].assessment` | `insufficient` only |

Do not mix a verdict into an assessment field or convert an unknown value to pass. Ordinary Reviewer step generation allows at most the initial model request plus one repair; code preflight may emit a tool request before any model call. The controller must account for every actual call, including repair, and cannot reset these limits on malformed output. A successful format repair is not a semantic grade.

**Documents.** Use every exact `task.acceptance` string. When the list is empty, use the exact unchanged `task.goal` as the single criterion. An empty acceptance list is not a waiver. The trusted operational tail identifies the criterion origin and allowed enums. If the task is too ambiguous, ask the human; do not invent a hidden teacher rubric. Review all material claims and advice, not just the author's evidence appendix.

Complete sources that fail to establish a material assertion required to be evidenced can justify `changes_requested` against the report's evidence requirement. Use a `missing_support_checks` entry with the exact report sentence, current read event, complete examined source request IDs and `assessment="insufficient"`; preserve actual supported core claims. The matching issue must identify the exact criterion and sentence, explain what the inspected sources fail to establish, and request removal, qualification or real supporting evidence. Do not claim the proposition is factually disproven, insert an empty quote into `citation_checks`, or infer absence from truncated/unavailable sources. An unavailable source normally means retrieve it or return a precise block, not demonstrate an authoring error.

**Code.** Routing uses current input MIME types in `code_task`; set them accurately. Read every current input, including attached docs; run controlled public tests on code artifacts only. Reads must bind actual bytes to artifact hashes. A document read is not a code anchor. Code-behavior findings require exact current code excerpts, actual read events and a concrete failure path or counterexample; static findings must not claim execution. Test-only criteria can use actual current test receipts. A pass requires complete current reads and successful current public tests with a positive test count and no current failure; smoke success still does not prove untested behavior.

`changes_requested` requires an adverse criterion, precise actionable issue and matching `code_findings`; route those to the actual author with exact artifact refs. `api_checks` are needed only when judgment relies on an external API fact, with literal fetched evidence and an exact code anchor. Do not demand a website quote for ordinary code reasoning. Missing tools/tests/evidence means block or acquire them, not pass. The reviewer should propose a focused fix and regression test while preserving correct existing behavior.

**HTML.** `text/html` / `application/xhtml+xml` documents distinguish explicit script/image/media `src` and stylesheet `href` assets from factual references. Visible URLs, anchor links, alt/title/data text and conservative inline content still require ordinary scrutiny. This avoids demanding factual citations for a declared runtime library asset, but it does not certify asset availability, browser execution, HTML safety, rendering or interactivity. Required UI/browser checks need the tools owner's actual trusted execution evidence, or an explicit unresolved block. Do not turn requested HTML slides into Markdown. Researcher can supply a Markdown/TXT evidence handoff while the appropriate producer creates HTML; no new PDF/DOCX/PPT parser is implied.

**Rework loop.** Set up actual review tasks; default group chat does not enable the required flow automatically. Deliver `changes_requested` to the responsible author, preserve the review issues and evidence, obtain a new immutable artifact version, and review that exact version. Reject stale passes. A `blocked` result asks for missing information/tools; it is not an author defect or final success. `tests/runtime/test_review.py` supplies fixed-response protocol examples, not evidence of live defect detection.

## 10. Same-group Task 1 → Task 2 continuity

Use four separate concepts:

1. Scenario/group session: visible actors, dialogue, authorized artifact index and agreed decisions.
2. Run: execution/accounting boundary. Task 2 may start a **new run** if it explicitly imports the correct same-group context.
3. Task: work assignment. Resume of the same paused/failed task preserves identity, history and consumed budget; a new teacher task is a new declared assignment.
4. Scope: authorization. Same scope permits filtered access but does not load history or copy files by itself.

The current CLI creates a new run per message; `Dispatcher.create_run` starts with empty artifacts/messages and root inputs. Reusing a session/scope is not sufficient. Implement a controller-owned manifest listing imported message/decision IDs, artifact refs and hashes, original provenance, visibility and the reason each item remains relevant. Materialize authorized bytes before starting Task 2 and preserve exact versions. Keep stale task goals and approvals as history, not new task acceptance. Do not relabel old tool observations as fresh Task 2 reads/tests.

For a software continuation, hand over actual prior code/data/schema plus user choices such as interval/timezone and cancellation semantics. For a document/research continuation, retain relevant audience, objective and evidence limitations while recognizing new dates/questions. These are examples of generic dependencies, not hardcoded answers. Separate scenarios and actors' private notes must remain isolated. A resume must not reset spent calls or elapsed accounting; a new run's allocation must be explicit rather than silently replenishing a campaign budget.

Acceptance: a second task can demonstrably read the authorized first-task artifact and relevant decisions; unrelated groups cannot; latest edits invalidate old review/approval; starting a fresh run retains required group context without inheriting obsolete completion status.

## 11. Offline integration acceptance checks

Implement these as meaningful protocol/evidence tests; use varied neutral tasks and perturbations rather than teacher expected answers. Keep fixtures, synthetic human messages and scripted model responses explicitly labeled.

| Check | Expected observation |
| --- | --- |
| Real worker registration and mode | Canonical Role B resolves to actual configured agents; worker/receipt mode agrees; default mock outcome remains labeled mock. |
| Actor separation | Correct visible identities and permissions; two actors sharing a capability retain isolated private state; no extra invisible teacher-role substitution. |
| Open-goal document | Empty acceptance still yields the exact goal criterion; unrelated/insufficient report cannot pass via zero checks. |
| Critic schema v2 | Canonical rows validate; bare supported fails; narrow valid legacy rows normalize without verdict promotion; two malformed replies exhaust the bounded critic path. |
| Safe diagnostic repair | Only trusted field names/enum literals appear; rejected malicious strings do not become instructions; prior adverse evidence survives repair. |
| Semantic perturbations | Quantity/unit, polarity, applicability and unrelated-excerpt risks request clarification/evidence; no warning is not asserted as truth. |
| Time and history | Future publication/update blocks; retrieval does not refresh content; missing dates obey policy; planned future events are not falsely rejected as already future-published or claimed occurred. |
| Policy-only amendment | Same report bytes under a changed policy cannot reuse old critic acceptance/write authorization/review provenance. |
| Human conflict | Real-ID synthetic update simulation changes requirements; unrelated answer does not resolve a latched conflict; explicit same-scope resolution does; stale in-flight result rejected. |
| Tool execution snapshot | A human update during execution leaves the receipt bound to the old request-start requirements. |
| Audited write | Accepted exact bytes succeed; changed bytes/source/task/policy, forged stamp, failed write and unknown outcome do not authorize release. |
| Code+document inputs | Both are read; tests target code only; current code hashes/events required; a doc quote cannot serve as a code defect anchor. |
| Reviewer rework | Actual defect → anchored issue → author edit → new version → current reads/tests → review; stale artifact review rejected. |
| Missing support | Unsupported advice gets a bounded remove/substantiate request; missing/partial sources produce an actionable block; valid core facts remain supported. |
| HTML deliverable | Runtime resource URLs are separated from citations; actual render/interactivity criteria remain unverified without corresponding execution evidence. |
| Task continuity | Same-group authorized imports work across a new run; another group/private memory cannot leak; old pass is not task completion. |
| Accounting/restart | All calls and failed attempts count; resume retains consumption; no old campaign ledger is reset, duplicated or silently reused. |

Use an isolated offline test invocation with network disabled and record the source revision, image, selected test paths, pass/fail/skip counts and elapsed time. Relevant Role B test files include `tests/agents/researcher/test_audit_format_hardening.py`, `test_proposal_audit.py`, `test_evidence_policy.py`, `tests/agents/test_citation_semantics.py`, `tests/agents/test_temporal_evidence.py`, and `tests/tools/test_search_temporal_metadata.py`. Inspect the current Reviewer regression tests and public runtime suite as part of the integration selection; do not infer coverage merely from these filenames. The final local run used the complete repository suite; the report linked in section 1 includes source hashes and unchanged historical inputs.

## 12. Future live evaluation and known limitations

This work authorizes offline development only. A future live experiment needs a **fresh explicit API budget**, a distinct campaign manifest/profile/ledger and frozen configuration. The older v4.2 campaign's 48/50 usage is historical; the unused balance is not a new authorization and must not be recycled automatically. Do not reset or clone a historical ledger, edit a frozen image/report, or reinterpret author/critic/repair calls as free. Count every provider HTTP attempt, including malformed responses, failures and retries. Keep the official-vs-HKUST provider choice visible; follow the user's preference for observable official-provider usage when future calls are authorized. No key belongs in this handoff, source, report or model input.

Freeze an independent evaluation rubric before a future run. Evaluate the actual outputs and whole dialogue, requirement changes, researcher usefulness, reviewer false releases/false alarms, rework success, context continuity, elapsed time and model/token usage. Use genuine human answers for the teacher workflow. Do not preload expected answers, let the evaluated agents see hidden judge artifacts, or equate DONE/exit code/Reviewer pass with independent completion. The teacher's suggestion of an external dialogue judge does not by itself change the original DeepSeek/HKGAI runtime-model restriction.

Known limits to preserve in any report:

- Exact quotations, schema validation and conservative lexical/date checks are evidence/protocol safeguards, not proof of factual correctness or complete citation coverage.
- The critic and Reviewer remain fallible model judgments. Offline replay cannot measure current live model recovery or accuracy.
- Reported timestamps do not prove historical availability/content. Current freshness uses publication age and does not validate a revised page's full provenance.
- Passing public tests does not establish untested code paths; a document review is not browser validation.
- Researcher critic acceptance of a safe partial handoff is distinct from independent review and full task completion.
- Role B helpers assume trusted controller provenance. Hashes and resume dictionaries do not authenticate untrusted external packets.
- Public framework integration, visible actor mapping and same-group continuation are outstanding until the owning branch implements and verifies them. Do not describe this handoff as those capabilities already working.

Keep the changes reusable: no scenario-title switches, expected teacher answers, fixed future cutoff dates, mandatory task-specific source URLs, blanket citation exemptions or permission widening to make these six tasks pass. When a general limitation is exposed, improve the underlying contract/guard or record the unresolved dependency with its owner.
