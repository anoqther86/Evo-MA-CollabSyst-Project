# Protocol amendment r4 — 2026-11-17

Registered after the r3 CSV continuation failure and before any r4 API request.
All previous artifacts and protocol versions remain preserved. The same campaign
ledger stands at **21/50 requests**; 29 remain. There is no reset or new allowance.

## Observed blocker

CSV's actual same-task continuation generated a draft and a critic response,
but the critic mixed source quotations into task-bound fields and contradicted
its own obligation checks. It detected some real concerns yet failed validation,
so no report was written. This is both a format/binding recovery problem and an
incomplete semantic result, not a corrected Researcher handoff.

## Generic bounded recovery changes

Permit one additional critic request to repair an invalid structured judgment
for the same candidate, making **at most two critic requests per candidate**.
Supply bounded diagnostic feedback and the actual prior judgment; do not insert
evaluator answers or silently convert an invalid response into acceptance. The
second judgment must pass the same full binding/coverage/consistency validation.
Retain the first rejected response and both request usages. A failed provider
transport is not automatically retried by this format-repair mechanism.

This limit is per candidate, not a new independent budget. If the author proposes
another report under its existing bounded repair policy, every author request
and every critic request still consumes the shared 50-request allowance. An
unavailable or structurally invalid result remains unavailable after the bounded
repair is exhausted.

Permit one explicit same-task continuation of the CSV **audit-unavailable**
checkpoint after migration to the frozen r4 image. Preserve the original task
and requirement identities, source receipts, steps, elapsed-work accounting,
cumulative ten CSV calls, original failure records and the previous once-only
provider-retry marker. This is a separate typed audit-failure continuation,
recorded as the second of the controller's maximum three action recoveries.
It does not replenish the provider retry or allow unlimited restoration.

## Evaluation and priorities

No further SQLite audit-only probe is planned. Prioritize actual CSV completion
and the real URL ambiguity/ask/clarification/recovery flow; attempt a fresh SQLite
run if the remaining shared budget permits. Optional Java remains subordinate to
the original remaining-budget rule.

A valid judgment is not automatically correct: independently audit final advice,
conditions, amount policy, citation entailment and actual write/export/submit
receipts. Keep an honest partial result distinct from complete research. The
known SQLite atomicity defect is not declared fixed by these recovery changes.

The generic repair and checkpoint changes must be tested offline and frozen
before live execution. Public tasks and evaluator-private fixtures remain unchanged.
