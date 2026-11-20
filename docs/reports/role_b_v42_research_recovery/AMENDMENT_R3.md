# Protocol amendment r3 — 2026-11-17

Registered after the failed r2 audit-only diagnostic and before any r3 API
request. The original protocol, previous amendments, public fixtures and all
prior outcomes remain preserved. The campaign boundary is **18/50 requests**;
the same ledger and hard limit continue without reset.

## Newly identified input problem

Inspection found that the proposed audit-binding object supplied to the critic
already contained `verdict: pass` before the critic had made its judgment. This
future acceptance label should not appear in the input to an independent check.
Its presence is a concrete input defect and a plausible source of approval bias,
but the existing observations do not prove it caused either false approval.

The r2 response also confused the longer prose list with the six declared handoff
steps and treated a desired task guarantee as if it established the initial
conditions required by an API. These are separately observed weaknesses.

## Generic r3 changes and changed diagnostic

Remove the future approval label from critic input; create a pass stamp only
after a valid passing judgment. Supply an exact, indexed catalog of the current
declared handoff steps so the critic does not have to infer their numbering from
prose. Make explicit that a requested outcome is not evidence that the caller
guarantees the initial conditions needed to achieve that outcome.

Spend **one further shared-budget request** on the changed critic using the same
actual unsafe r1 SQLite report, original task and authentic source receipts. No
private evaluator counterexample, expected verdict or corrective answer is added
to its input. This is an audit-only known-failure diagnostic, not fresh research,
report correction or end-to-end completion.

Keep the prior interpretation rules: only a valid, grounded adverse judgment
identifying the material recommendation error counts as semantic detection for
this example. Unavailable/malformed/provider failures are technical failures;
a pass is a false pass. An accepted adverse judgment for this one known example
does not establish general reliability. Multiple changes are bundled in r3, so
even an improved result would not isolate the causal effect of removing the
input approval label.

## Remaining priorities

After this diagnostic, prioritize the explicitly authorized same-task CSV
provider-failure continuation and the real URL clarification/recovery flow through
actual report write, export and submission. Run a fresh SQLite correction attempt
if the remaining shared budget permits. Any source replay must be separately
recorded before execution and never called a fresh run.

The one-time continuation cap, original task histories and cumulative budgets,
private evaluator separation, artifact binding requirements and optional Java
rule remain unchanged. The r3 runtime image and host scripts must be frozen before
their actual requests; historical r1/r2 images and results remain immutable.
