# Protocol amendment r2 — 2026-11-17

Registered after the first CSV and SQLite runs and before r2 live execution.
The original [protocol](PROTOCOL.md), frozen inputs and all r1 records remain
unchanged. This amendment responds to observed failures, so r2 is development
following feedback, not an untouched confirmatory evaluation.

## Observed reasons

- CSV r1 stopped before a report was written: a handoff-format rejection was
  followed by a provider response failure. Its exact handoff constraint was not
  recorded in the bounded diagnostic. Eight requests were consumed.
- SQLite r1 completed its artifact chain, but the internal critic falsely
  approved an implementation guarantee that drops a documented precondition.
  Nine requests were consumed. See the independent [false-pass audit](SQL_R1_AUDIT.md).

At this boundary the same campaign ledger records **17/50 requests used**.
There is no new budget, no ledger reset and no exemption for failed requests.

## Permitted generic changes

1. Improve fixed, source-free diagnostic categories and bounded repair guidance
   for handoff/schema/provider failures. Preserve the actual failure record;
   do not manufacture the missing original response or infer its exact cause.
2. Strengthen the critic's structured obligation checks: each recommendation
   must identify its actual supported premises, required conditions and where
   the current task establishes them or the report handles them explicitly.
   Require a concrete allowed-boundary scenario and effect reasoning, and flag
   unresolved contradictions or unhandled conditions. Conditions are not waived
   by a design/inference/partial label. This is still fallible model evaluation,
   not deterministic semantic proof.
3. Permit **one explicit continuation of the failed CSV provider step** after
   migration from the frozen r1 image to the frozen r2 image. Preserve task IDs,
   prior successful tool observations, all consumed steps/time/calls and the
   original failed checkpoint. Log the image migration and continuation once;
   do not turn this into unlimited retries or silently create a fresh task.

The critic and diagnostics remain generic; do not encode CSV/SQLite/URL expected
answers, library-specific keyword exceptions or evaluator-private counterexamples
into production prompts. Frozen public tasks and amendments remain unchanged.

## Revised scheduling and interpretation

Prioritize the real URL ambiguity → ask → scripted clarification → same-task
full write/export/submit flow, the explicitly labeled CSV continuation, and a
SQLite correction experiment. All share the remaining 33 requests at the r1
boundary; reservations, failures, author repairs and critic requests all count.

The SQLite correction may be a fresh task or a source-checkpoint replay,
depending on remaining budget. The actual chosen mode must be recorded before
execution and reported accurately. A replay may reuse only authentic immutable
source receipts; it must not inject an evaluator answer or be called fresh search.
Historical r1's quality failure remains in the results either way.

The optional Java transfer probe is now unlikely to fit. Run it only under the
original budget/priority rule; otherwise report **not run** and make no transfer
or Java-runtime-success claim. Do not spend the core recovery reserve simply to
produce an additional favorable example.

## Additional preregistered diagnostic — 2026-11-17, revision 2

Before any full r2 run, spend **one shared-budget provider request** on the new
critic alone, using the actual accepted r1 SQLite report, its original task and
authentic original source receipts. The input must not include the evaluator's
private counterexamples, expected verdict or corrective answer. Record the
returned judgment and source/report/requirement bindings. This is a known-failure
diagnostic after a generic critic change, not a new Researcher task or fresh
end-to-end research result.

For this diagnostic, a valid adverse judgment must identify the material unsafe
recommendation and return an anchored actionable issue. A malformed judgment,
provider failure or audit unavailability is an inconclusive technical failure,
not evidence that the critic detected the semantic problem. A pass is another
false pass. In all outcomes the request consumes one of the same 50 calls.

Then prioritize the explicit CSV same-task continuation, the full URL human
recovery, and a fresh SQLite task if the remaining budget permits. If any later
SQLite source replay is chosen instead, record that choice before execution and
keep it distinct from the fresh case. Do not present audit-only rejection as
completed report correction.

The initial amendment text is preserved byte-for-byte as
`AMENDMENT_R2_INITIAL.md`, matching the original registration hash. Revision 2
has a separate timestamp/hash record; the first registration is not overwritten.
