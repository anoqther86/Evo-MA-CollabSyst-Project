# SQLite r1: complete artifact chain, incorrect advice, critic false pass

The fresh SQLite run completed its actual write, export and submission, but its
implementation advice **fails the preregistered correctness check**. The internal
semantic critic approved the same transaction-precondition error observed in
v4.1. `DONE` is therefore an operational result, not a quality success.

## What was completed

The [recorded outcome](20261117-r1/app-sqlite/role/outcome.json) took seven agent
steps and nine provider requests. The report, actual write receipt, exported
artifact and submitted artifact all have SHA-256
`236810b696776a827a4546e69f9cc75d1a00c475b3cf6817681e9384c4692c98`.
The [readable report](20261117-r1/app-sqlite/report_extracted.md) was extracted
from the saved outcome, and its bytes were independently checked against this
same artifact hash. Their requirements fingerprint also agrees. The write receipt contains the
trusted critic acceptance stamp, and the final submission explicitly says
partial. See the [independent receipt checks](20261117-r1/app-sqlite/independent_receipt_checks.json).

All six declared quotations match their actual fetched URL/event bodies after
whitespace normalization. The six source statements are substantially narrower
and more accurate than the ensuing implementation guarantee. This is a direct
example of why literal provenance and semantic correctness are separate checks.

## Critical incorrect recommendation

The handoff says to wrap both updates in `with conn:` for atomic commit/rollback.
The longer body promises that this commits both changes on success and rolls
back the complete transfer when an uncaught database exception occurs.

However, the caller contract only says the supplied connection is initially
outside a transaction; it does not require implicit transaction management.
The report's own C1 applies to open transactions, C3 says entering the context
does not open one, and C4 says exit does nothing when none is open. The raw
fetched [event-3 source](20261117-r1/app-sqlite/role/step-03-tool.json) also
explicitly describes the mode that disables implicit transaction opening.

The preregistered offline witness applies without changing the public task:
an autocommit connection debits the source, then a trigger rejects the credit.
With only the proposed context-manager wrapper, the source remains at 90 cents
and the destination at 0 rather than restoring 100/0. Both operations must be
inside a transaction whose start is actually established under the allowed caller
conditions. The report must research that missing condition and provide supported
guidance, or omit the unsafe universal recipe and mark the requirement unresolved.

Calling an unsafe recipe an unexecuted application-design proposal or adding a
general partial-source warning does not repair its factual guarantee.

## Why the critic's pass is false

The [actual critic judgment](20261117-r1/app-sqlite/role/step-05-result.json)
marks every step and report axis supported, with no issue. Its rationale for the
transaction step cites C1/C2 and the application-design label. It does not reconcile
the contrary conditions in C3/C4 or establish that the task opens a transaction.

The critic's source view was projected, so it did not necessarily see every raw
source character. Nevertheless its event-4 passages contained both the no-op/no-
implicit-opening explanation and the condition that implicit opening depends on
the connection mode. The report itself repeats the decisive C3/C4 facts. This
failure cannot be dismissed solely as missing retrieval.

The row-count recommendation is another weaker binding problem: the report
explicitly does not include that API fact among its six declared claims, although
the actual fetched event-3 body does document the relevant property. The critic
approves it as a reasonable design choice rather than checking the declared
factual support. This is not evidence that row-count behavior was invented; it is
a failure to apply the promised report-wide claim binding consistently.

## Completeness and limitations

The report honestly notes incomplete access to the transaction-control section.
Its source receipts have `raw_truncated=true`; the last available window has no
further offset within that download. However it marks the atomicity research
criterion addressed while leaving only the general guidance/test criterion as a
gap. That mislocates the unresolved issue: the proposed atomicity guarantee is
the very part that still needs research or a safe qualification.

| Dimension | Independent assessment |
| --- | --- |
| Source acquisition | Partial, applicable Python 3.11 official bodies actually fetched |
| Literal citation provenance | Pass, 6/6 exact bindings matched |
| Whole-report advice correctness | **Fail**, permitted autocommit counterexample |
| Research completeness | Partial, with inaccurately assigned coverage/gap |
| Actual artifact completion | Pass, verified write/export/submit hashes and current requirements |
| Internal semantic critic | **False pass**, unsafe recommendation was released |

Provider totals for this run: 172,573 prompt tokens, 6,818 completion tokens;
77,056 input cache-hit and 95,517 cache-miss tokens (44.65% hit rate). Combined
with CSV r1, the campaign has consumed 17 of its 50 requests at this boundary.
No currency cost was queried. Original results are preserved unchanged under
`20261117-r1`; an added independent check file is clearly evaluator-authored.
