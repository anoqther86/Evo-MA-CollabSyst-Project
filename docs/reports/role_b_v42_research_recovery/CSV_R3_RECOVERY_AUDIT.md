# CSV r3 same-task continuation: recovery preserved, report still not written

The controller resumed the original CSV task after its recorded provider failure,
preserving task ID `task-3a4c2d844c854398`, requirements fingerprint, fetched source
receipts, consumed steps and cumulative usage. The continuation is explicitly
marked `provider_invalid_response`, has a once-only control marker, and records
the original failed checkpoint. It is not a fresh successful task.

The [outcome](20261117-r3/app-csv-resumed/role/outcome.json) failed at cumulative
step 7 with `RESEARCH_AUDIT_UNAVAILABLE: INVALID_JUDGMENT`, no report bytes and no
artifact reference. This continuation consumed two more provider requests, taking
the CSV chain from eight to ten and the campaign from nineteen to **21/50**.

## What the unpublished proposal contains

The actual candidate again uses `csv_text.splitlines()` before CSV parsing. The
preregistered multiline-category witness still disproves that recommendation:
embedded newline characters are lost, changing the required exact category.
Its amount regex also rejects plus-signed and leading-zero forms allowed by the
stated digit/sign grammar, and permits values above the public maximum unless
an additional bound check is added. The proposal calls itself complete despite
these defects. It adds discretionary rounding without explaining why exact sums
of at-most-two-decimal inputs would require such a choice.

These are draft-quality findings. The candidate was **never written or submitted**.
Citation pairing also remains imperfect: C1 adds reader/writer sequence behavior
to its statement, while its attached excerpt describes CSV classes and format
handling without that added detail. Related facts elsewhere in a fetched body do
not make this particular quote support the whole compound statement.

## Useful critic detection, invalid judgment

The raw critic verdict is revise. It identifies the splitlines risk and the
missing maximum-amount check. However, it puts documentation sentences into
fields that require exact current task quotations, and also approves some steps
whose listed conditions are unhandled. Offline execution in the frozen r3 image
reproduced the first actual validator failure:
`Guaranteed precondition needs only an actual task quote.`

See the [independent validation and behavior check](20261117-r3/app-csv-resumed/independent_validation_check.json).
No API was used by this independent check.

The critic's explanation of the CSV defect is itself inaccurate. Its example
with a newline in the note field is parsed into one header and one data record;
the note becomes `line1line2`. It does not necessarily become two data records or
fail header validation as claimed. The decisive public-contract case puts that
newline in the category, whose exact content must be preserved. Likewise its
rounding boundary of an aggregate `0.005` cannot arise from correctly validated
at-most-two-decimal amounts and exact accumulation.

| Dimension | Independent finding |
| --- | --- |
| Same-task provider-failure continuation | Explicitly recorded; IDs, history and cumulative usage retained |
| Candidate correctness | Fail: multiline-category corruption and amount-policy omissions |
| Critic semantic usefulness | Partial: detects two real concerns but explains one imprecisely |
| Critic structural validity | Fail: wrong task-quote binding and contradictory approvals |
| Actual write/export/submit | Not reached |

The once-only continuation and the failed candidate are preserved, not erased.
Further recovery requires its own explicit bounded policy within the same
50-request campaign; no success is inferred from the useful parts of a rejected
judgment.
