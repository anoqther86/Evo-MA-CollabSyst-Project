# Role B v4.3 release and integration handoff

Release date: 2026-11-20. Target branch: `feat/research-review`. Commit message:
`v4.3- researcher & reviewer`.

This release collects the Role B work since published v4.2: review-format and
document acceptance hardening, citation/date checks, complete-claim evidence
screening, actionable report correction and the recorded acceptance-recovery
experiments. The latest HTTP experiment completed actual feedback, revision,
fresh internal acceptance, a guarded write and fresh Reviewer approval.

## Integration entry points

- [Detailed English handoff](../handoffs/role_b_quote_loop_en.md): current quote
  review, rework, human-update handling and accepted-write recovery.
- [Brief Chinese handoff](../handoffs/role_b_quote_loop_cn.md): teammate overview.
- [Framework integration handoff](../handoffs/role_b_offline_hardening_en.md):
  actor mapping, real workers/tools, temporal policy, human provenance and task
  continuity. Its dated verification results remain historical.
- [Latest results and actual-output index](../reports/role_b_closed_loop_20261119d/README.md).
- [Initial campaign outputs](../reports/role_b_closed_loop_20261119c/ACTUAL_OUTPUTS.md):
  original Python, Java and JavaScript reports, reviews and failed runs.

### Public interfaces and startup

`v4.3` is the release label. Runtime selection remains `agent_version="v4"`
(`--agent-version v4`), with the existing `researcher` and `reviewer` identities.
Public `TaskInput`, `AgentContext`, `AgentReply`, tool contracts and
`Agent.step(task, context, services) -> AgentReply` remain unchanged.

| Entry point | Current behavior |
| --- | --- |
| `evo_ma.agents.researcher.ResearcherAgentV4` | Trusted startup options include `cache_layout`, `semantic_screen`, `temporal_policy` and `proposal_audit`. Independent proposal auditing is enabled explicitly with `proposal_audit=True`; the constructor default remains `False`. The existing `research-recovery-v42` CLI profile enables it for Researcher. |
| `evo_ma.agents.reviewer.ReviewerAgentV4` | `quote_preflight=True` is the default for canonical research reports. Code reviews and ordinary documents retain their corresponding routes. |
| `TemporalPolicy` | Supply one trusted, reproducible policy to both agents. A changed cutoff, source, report or requirement invalidates prior approval. |
| `apply_human_update` | The controller applies authenticated, scope-bound human amendments and forwards the effective requirements to both roles. |

The Researcher internal critic uses schema version 5. This is an internal audit
schema, separate from the unchanged public role contracts. The controller still
owns tool execution, immutable artifact versions, actual read/write/test
receipts, shared accounting and delivery of review feedback.

## Production changes since v4.2

1. **Review format and document acceptance.** Reviewer keeps verdicts distinct
   from check assessments, supplies bounded repair diagnostics and checks every
   current acceptance criterion. An empty acceptance list uses the exact task
   goal. Document work does not acquire an invented implementation/test mandate;
   explicitly requested execution still needs actual evidence.
2. **Citation and date policy.** Both roles screen already-bound evidence for
   semantic risks and date eligibility. Retrieval time does not establish
   publication time. Source, requirement and evidence-policy fingerprints bind
   approvals to their current inputs.
3. **Complete-claim support.** The controller enumerates statement fragments while
   preserving the whole statement's conditions and negation. Researcher must
   cover every fragment and retain grounded adverse findings through format
   repair. The exact critic vocabulary alias `supported` can normalize to `pass`
   only after all current coverage, witness, condition and issue checks validate.
4. **Independent quotation review.** Canonical Reviewer uses at most two model
   requests: an isolated statement/own-quotation check, then whole-report and
   requirement review. The first receives neither full pages nor old judgments.
   Valid negative findings survive later contradictions; invalid batches can
   retain independently validated negatives while leaving other claims unknown.
5. **Grounded method attribution and rework.** Source ownership uses actual quote
   occurrences, offsets and recognizable signatures. Ambiguous or cross-method
   quotes cannot justify an exclusive wrong-method objection. Rework identifies
   the current claim, criterion, evidence gap and concrete correction. Supported
   optional research suggestions remain permitted unless current requirements
   prohibit them.
6. **Bounded recovery and human changes.** Malformed main judgments can preserve
   actionable own-quote gaps under an applicable public evidence criterion.
   Controller-applied human changes can be acknowledged without asserting their
   fulfillment. Unresolved changes remain unresolved. Empty counterevidence on
   an otherwise supported criterion is reported as not supplied, not fabricated.

These changes use shared protocols and guards. Provider prefix caching remains
separate from approval: no old verdict authorizes changed evidence or artifacts.

## Verification and observed outcomes

| Verification | Recorded result |
| --- | --- |
| v4.3 staged Git export, complete offline regression | **2,232 passed** in 23.85 seconds, including the recovery tests; [publication verification](../reports/role_b_v43_release/README.md). |
| Installed final r2 package, complete offline regression | **2,212 passed**, installed source bytes matched the frozen local package. |
| Subsequent recovery harness checks | **20 passed separately**: 4 timeout continuation, 7 exact-draft replay, 7 accepted-write/ledger and 2 final-review checks. Production code remained unchanged during recovery. |
| Java historical adequate report | Fresh r2 Reviewer correctly returned `pass` for unchanged bytes, without wrong-method or optional-advice objections. |
| Python reports | Both historical material citation gaps were detected. The newly revised report improved from 2/4 to 3/4 adequately quoted claims; final review requested correction of the remaining gap. An initial-review semantic miss remains recorded. |
| JavaScript report loop | Original live recovery remained incomplete. The later r2 recovery has offline coverage; a successful fresh live loop is still unverified. |
| HTTP report loop | Actual feedback led to changed report bytes. Fresh internal auditing and a real expected-hash write produced accepted `research-brief` version 3, followed by a fresh Reviewer `pass`. Independent grading supports all six complete statements against their own full quotations. |

The successful HTTP result is a **posthoc recovery under an explicitly extended
budget**. The original ten-call experiment remains recorded as unsuccessful.
Recovery replayed the exact two historical author responses locally through the
unchanged guards, made a new critic request, and wrote into a separate staging
branch initialized from verified version 1. The original diagnostic version 2
was preserved. Artifact version 3 is independent of this v4.3 release label.

Exact evidence: [accepted report and lineage](../reports/role_b_closed_loop_20261119d/acceptance-recovery/results/version-3/lineage.json),
[actual report text](../reports/role_b_closed_loop_20261119d/acceptance-recovery/results/version-3/research.md),
[fresh final review](../reports/role_b_closed_loop_20261119d/acceptance-recovery/review-followup/results/final.json)
and [independent final assessment](../reports/role_b_closed_loop_20261119d/private_eval/assessment-http-final-review.json).

## Latest campaign accounting

The latest campaign and its continuations used **42 DeepSeek official API
requests**: Python 10, Java 9, JavaScript 9 and HTTP 14. HTTP used all four
explicitly authorized additional requests. The original ledger entries and
approval were preserved; the final two-call Reviewer allocation is recorded as
a root execution decision within that allowance.

Known usage is 385,989 input and 102,656 output tokens, totaling 488,645; input
cache hit/miss counts are 166,272 / 219,717. Two early timeout attempts have
unknown token usage and charges, but count toward the request limits. See
[final accounting](../reports/role_b_closed_loop_20261119d/acceptance-recovery/review-followup/final-accounting.json).
These totals describe this latest campaign, **not all local development or API
usage since v4.2**. Earlier campaigns retain their separate reports and ledgers.
The release creates no new API allowance.

HTTP recovery used experiment-specific thinking-enabled, low-effort inference,
with 16,384 output tokens for successful acceptance/final review and a 300-second
final Reviewer timeout. Java retained its prior nonthinking configuration.
Topic and inference changes therefore accompany the HTTP result; these settings
do not replace global production defaults.

## Remaining limits and framework handoff

Python's residual semantic miss and HTTP fragment-to-witness alignment remain
open quality issues. The final HTTP C4 full quotation supports its full statement,
but some fragment explanations point to a condition or neighboring consequence.
Literal membership and complete fragment coverage alone cannot establish semantic
entailment. Java's observed correct pass is an unchanged-report regression result.

The public resume state remains bounded at 8 KiB. Oversized complete evidence
produces an explicit block instead of silent truncation. The JavaScript live loop
and unseen-task generalization need further evaluation.

The accepted recovery currently runs through a local experimental controller.
Production integration must persist the pending proposal and exact bindings,
resolve its expected predecessor hash, execute the accepted write, record its
artifact version, and provide a fresh read for Reviewer. There is no new public
audit-only Researcher resume API. The latest campaign uses supplied source
snapshots and evaluates report correction; autonomous search, a running Coder
application, export and full framework submission have separate acceptance work.

Historical reports retain their original local/unpublished status statements and
failed outcomes as run-time evidence. Build/test scripts and verified reports
support this release; credentials, decrypted keys and local image binaries stay
outside the repository. See the detailed handoffs for integration and reproduction.
