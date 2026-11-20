# Fresh CSV r5 independent audit

This is a **new attempt**, not a successful recovery of the exhausted original
CSV task. The original chain remains failed after 15 calls. This fresh task used
7 additional calls, reached step 4, and failed with `RESEARCH_AUDIT_UNAVAILABLE`
before any report write/export/submission. Campaign usage became 45/50.

The agent searched independently, discovered the Python **3.11** file-format
index, followed an observed link and fetched the full 3.11 CSV page. This is a
useful source/version improvement over the URL case. It did not fetch Decimal
documentation before proposing a partial report.

## Exact operational blocker

Both critic attempts returned raw `revise`, but both failed `TASK_BASIS_BINDING`:
step 3 concatenated two nonadjacent task sentences into one purported exact
quote. The same bad quote survived the bounded format repair. These are invalid
judgments, not valid semantic rejections; no automatic author rework followed.

The exact quote was: “Group by the exact nonempty category, preserving first-seen
category order. Return totals as strings with exactly two fractional digits.”
Both sentences exist individually, but the complete string is absent from the
actual goal. The logged diagnostic accurately describes that mismatch.

## Independent semantic result: deficient proposal and critique

The proposal still recommends `csv.reader(csv_text.splitlines(), ...)`. Removing
line endings corrupts a quoted multiline **category**, violating exact grouping.
The critique notices the risk, but incorrectly says the note-field example must
become two data records. Offline reproduction instead yields one data record
whose note is `line1line2`; the decisive category example becomes `FoodTravel`
instead of `Food\nTravel`.

The critic's replacement advice is itself invalid: passing `newline=''` directly
to `csv.reader` raises `TypeError`; passing a list containing a whole multi-line
CSV document raises `csv.Error` for the tested ordinary header-plus-record case.
A newline-preserving text stream is demonstrated only as a limited evaluator
witness, not injected into the Researcher or offered as a complete application.

The partial label and Decimal next action are honest, but the handoff still marks
the criterion covering exact monetary arithmetic addressed, cites CSV claims for
Decimal behavior, and prescribes quantize/dict ordering without fetched support.
The missing source should remain a gap on the relevant criterion. This does not
mean the application must already be executed to produce useful research.

C2's introduction quote and C6's dialect-parameter quote do not support their
claims. C1's quote omits the asserted conversion exception; C4's quote stops
before the list example; C5's quote describes a heuristic but omits its claimed
false-positive/negative warning. Relevant material may exist elsewhere in the
fetched page; the problem is whole-claim attachment, not necessarily false facts
or unavailable source material. The critic detected C2/C6 but missed those other
attachment gaps.

Evidence: [immutable outcome](20261117-r5/app-csv-fresh/role/outcome.json),
[raw audits](20261117-r5/app-csv-fresh/role/step-04-result.json), and
[offline reproduction](20261117-r5/app-csv-fresh/independent_diagnostics.json).
The reproduction used Python 3.11.18 and zero API requests.
