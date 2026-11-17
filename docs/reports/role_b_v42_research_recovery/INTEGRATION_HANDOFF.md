# v4.2 integration handoff

This is an opt-in Researcher audit and recovery implementation plus a local
evaluation controller. It is **not yet a fully wired production Dispatcher
workflow**. Read the independent outcome audits before treating a saved report
or a critic's pass as a reliable implementation guide.

## Entry points and unchanged public interface

`ResearcherAgentV4` still exposes `step(task, context, services)` and returns the
existing `AgentReply` variants. Trusted startup can enable the new gate with
`ResearcherAgentV4(proposal_audit=True)`. The default remains off to avoid silently
changing old profiles. The role CLI enables it for Researcher when startup selects
agent version `v4` and budget profile `research-recovery-v42`.

The new profile is official DeepSeek only and uses the existing
`deepseek-v4-pro` route. Its author, internal critic, format repairs and failures
share the same `BudgetedModelClient` and the same 50-request ledger. It does not
create a free critic budget or use HKUST in this campaign. Do not start another
ledger to evade the campaign cap.

The internal critic is an extra model request within Researcher. It is **not**
the separate `ReviewerAgentV4`, and its approval does not establish that Reviewer
has reviewed code or executed tests. Shared human-requirement helpers can support
both roles; the live cases in this report concern Researcher.

Implementation references:

- `src/evo_ma/agents/researcher/v4.py`: trusted opt-in, author repair and completion
  gate integration.
- `src/evo_ma/agents/researcher/proposal_audit.py`: bounded critic request, judgment
  validation, exact report/source/requirement binding and fail-closed completion.
- `src/evo_ma/agents/requirements.py`: current human requirements and explicit
  decision/resolution lifecycle.
- `src/evo_ma/role_b.py` and `src/evo_ma/providers/profiles.py`: trusted role startup,
  diagnostic logging and shared-budget selection.
- `scripts/local/evaluate_research_recovery_v42.py` and
  `scripts/local/provider_recovery_v42.py`: local controller receipt handling,
  immutable checkpoint validation and explicit typed continuation.

## Trusted receipt boundary

After the role has validated a proposed report and obtained an accepted critic
judgment, its reply carries a `resume_state.proposal_audit` stamp. The role removes
any model-supplied version of this stamp before generating its own accepted one.
The stamp binds:

| Field | Meaning |
| --- | --- |
| `report_sha256` | Exact UTF-8 report bytes that were audited |
| `source_fingerprint` | Actual eligible fetched-source observations used for the audit |
| `requirements_fingerprint` | Current task and human-requirement state |
| `critic_version` | Frozen critic policy/schema version; final local r6 uses `research-proposal-audit-v42-6` |
| `verdict` | `pass`, added only after a valid passing judgment; it is absent from pre-judgment input |

The controller must validate the stamp against the accepted role output, execute
the actual `files.write`, and verify the written bytes. Only after a successful
write may it place the stamp in the trusted tool receipt as
`data.validated_proposal_audit`. A model-authored state value alone is not evidence
that a write succeeded. Failed writes, stale expected hashes and changed bytes
must not acquire an accepted receipt.

The actual write receipt also retains `sha256`, current
`requirements_fingerprint`, validated claims and validated handoff metadata.
Export/submission then require a current matching audited write, actual export
references and the correct artifact hash. A changed requirement invalidates an
old approval; copying old metadata onto a new report is not a valid recovery.

The local evaluation wrapper implements this bridge. A production file/tool
gateway must implement the same authenticated receipt behavior before enabling
the gated agent. Otherwise the agent should refuse completion rather than accept
model state as a substitute.

## Formatting and pending rework through final local r6

The opt-in model view supplies compact criterion IDs derived from the complete
goal and ordered current criteria. The role expands selected IDs back to exact
criterion strings before the existing coverage checks. IDs do not select whether
a criterion is addressed or a gap; that remains the author's judgment. Literal
current criterion strings still work, while unknown/stale IDs and duplicate
alias coverage fail validation.

The exact whole-content marker `{{research_report}}` renders the author's own
declared claim statements and source URLs, then adds the existing handoff/evidence
sections. It is optional, does not recursively interpret markers inside source
or claim text, and supplies no new facts or recommendations. Ordinary literal
reports and prior claim placeholders remain supported. The rendered bytes still
undergo the unchanged source and semantic checks before writing.

When a valid critic rejection exhausts the author's bounded attempts, r5 can
preserve `pending_research_revision` for a subsequent step. It contains the actual
grounded issues and an optional bounded prior proposal, bound to task identity,
requirements, sources, report hash and critic version. It is advisory model
feedback, never source evidence, approval or completed work. Requirement/source
changes invalidate it, and model-injected versions are stripped or replaced.
Newly validated human decisions are also retained for continued work.

Final r6 additionally trims optional prior-proposal text before losing the smaller
advice packet when state space is tight. It can retain a previously validated
rejection across a later recoverable MODEL_ERROR, BUDGET_EXCEEDED or TIMEOUT,
still bound to the original rejected candidate. A newer unaudited draft is not
relabeled approved, and its omission is explicit. The old r5 URL checkpoint did
not contain this packet and cannot be retroactively changed.

These changes address observed information-loss boundaries. Offline tests cover
the behavior; the final live URL continuation did not exercise a valid-rejection
then failure packet path. Retaining useful feedback is not successful rework.

## Human updates and bounded restoration

A controller should apply a human update through the shared requirement helpers,
with a current expected fingerprint and correctly scoped message identity.
Unresolved contradictions require an actual `ask_human`. A clarification must
explicitly resolve the original message ID; do not merely append answer text
while leaving the old conflict active. Continue under the updated task while
preserving the task/run IDs, prior tool history and cumulative usage.

The evaluation's URL clarification is simulated controller input supplied only
after a real agent clarification request. It is not a user answer preloaded into
the model and not a production UI integration.

For provider-invalid-output or audit-invalid-judgment failures, the local recovery
module validates the immutable checkpoint, original result, exact prior request
records and matching ledger. It permits each typed continuation once and counts
it toward the existing maximum of three action recoveries. The new image hash
and controller-origin message are recorded. Steps, elapsed work and call usage
are retained, not replenished; a recovery marker is never erased to retry again.

Restoration also rehydrates source-ID lookup from actual saved source receipts.
This does not invent fetched bodies or make an old receipt a new network fetch.
The final live continuation made no new search/fetch call, so that registry path
has offline evidence only.

Critic format repair is separately bounded to at most two critic requests per
candidate. Provider/transport failures do not trigger this automatic format
retry. Every actual request counts, including failed or unusable responses.
In r6 a raw negative verdict alone no longer forces repair to invent an issue
when all substantive checks support the report. Actual negative checks, issues
and unhandled conditions remain protected; acceptance still requires a new valid
passing judgment. The final live attempt had substantive adverse issues and did
not demonstrate the lone-verdict correction branch.

## What the production team still needs to connect

The repository's default registry still installs scripted role fixtures, and the
production Dispatcher does not currently create these new audited-write receipts
or the evaluation controller's typed-recovery metadata. Registering a real role
alone does not complete that integration.

The production owner needs to connect trusted real-role startup and the shared
provider budget; implement the audited-write receipt bridge in the real gateway;
carry current human requirements and explicit resolutions through pause/resume;
and persist recovery markers and cumulative task budgets. Then test a full
Coordinator → Researcher → Coder → Reviewer workflow with actual artifacts and
executable tests. This campaign does not claim that workflow has already run.

Keep evaluator-private rubrics/counterexamples outside role prompts, source
search hints, runtime images and critic inputs. Runtime logs used for this local
public evaluation contain bounded task/report/source data; a production logging
policy must deliberately choose what to retain rather than blindly copying all
evaluation diagnostics.

## Current quality limits

Structural binding is stronger than before, but semantic judgments remain
fallible. The known SQLite atomicity error survived the r1 critic and remained
undetected by the r2/r3 audit-only probes; r3's valid rejection concerned other
evidence issues. CSV's critics identified real risks but also gave an inaccurate
failure explanation and invalid replacement advice. Final r6 URL retained an
incorrect claim about percent decoding and failed both critic attempts because
of an invalid criterion-assessment enum. See the independent case audits.

The campaign stopped at **48/50 requests**. The original CSV chain and fresh CSV
attempt failed; URL performed a real ask/clarify/resume sequence but never wrote
or exported a report. SQLite alone completed write/export/submit, with unsafe
advice. The final r6 installed image passed **1689 offline tests**; this is not
evidence of successful full recovery. No separate live Reviewer or production
Dispatcher end-to-end run is claimed.

The next priorities are a compact, consistent critic assessment vocabulary with
targeted repair of an identified field, and independent executable checks of
high-impact recommendation premises/effect traces. Preserve source/version gaps
and validate a critic's own suggested repairs. Avoid loosening semantic gates
or injecting answers merely to obtain completion.

The structured per-step obligations cover declared handoff steps. Additional
prose advice still depends on the critic's whole-report assessment. Exact quote
matching, a well-formed judgment, successful artifact export and `DONE` are
separate from correctness. Do not present a useful partial handoff as complete
research or an internal critic as an independent external correctness oracle.
