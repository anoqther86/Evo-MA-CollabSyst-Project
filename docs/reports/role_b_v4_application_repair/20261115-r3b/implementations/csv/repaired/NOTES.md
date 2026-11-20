# CSV feedback-driven repair

## Inputs and boundary

This repair uses the public `app-csv` requirements, the submitted CSV v2 solution, and only `final_reply.payload` from the actual `20261115-r3b/csv-seeded-review/role/outcome.json`. No private fixtures, test implementations, independent audit results, or baseline implementation were read. No CSV Researcher report was supplied or treated as complete. No tests were run by this coding step; the review's historical smoke-test claims are not validation of this repaired file.

## Reviewer issue 1: addressed

The submitted `splitlines()` / `split(",")` parser breaks quoted commas, doubled quotes, and embedded newlines. It can also discard blank physical lines that belong inside a quoted field.

The repaired implementation uses `csv.reader` with `strict=True` over `StringIO(..., newline="")`. It skips only empty parsed rows, preserving quoted field contents and exact category text. Header, three-field and nonempty-category checks remain in place. CSV parsing errors become `ValueError` through the existing handler. Category encounter order is retained by the totals dictionary.

## Reviewer issue 2: rebutted

The proposed range change is unsupported and its observation is internally contradictory. The existing maximum of `100_000_000_000` cents equals exactly `1000000000.00`. The review's example `1000000000.01` becomes `100000000001` cents and is correctly rejected because it is one cent above that maximum. The comparison happens on unsigned magnitude before the sign is applied, so it also enforces the negative boundary.

The existing integer-cent representation and bound are preserved. Conversion to integer cents is exact; it does not require a Decimal conversion or a pre-conversion numerical comparison. Signed refunds and two-decimal output formatting are also unchanged.

## Validation status

Static reasoning only. Suggested independent checks are quoted commas and doubled quotes, embedded CR/LF content, malformed quoted records, blank physical lines outside records, both signs at the maximum, and one cent beyond the maximum. This note does not claim those checks were executed.

## Public regression artifact added

`public_regression.py` is newly authored, visible unittest coverage derived only from the actual Reviewer payload and the public specification. It imports the adjacent `solution.py`. These tests have not been run by this coding step; they are intended for the parent's executor and subsequent Reviewer inspection, not presented as a hidden benchmark.

- `test_quoted_fields_and_category_order` directly exercises the valid quoted commas, doubled quotes and multiline fields missed by the submitted split-based parser. A blank physical line inside a quoted category verifies that filtering blank records does not alter field contents.
- The two signed-boundary tests accept `1000000000.00` and reject `1000000000.01` for both signs. They protect the existing correct bound and concretely rebut the Reviewer's incorrect monetary complaint.
- The cents/refund/category test checks exact arithmetic, two fractional digits, signed refunds and preservation of category whitespace as required publicly.
- Header-only and blank-line behavior, malformed headers/records/quotes and invalid monetary syntax follow the public validation requirements; they also guard against weakening validation while replacing the parser.
