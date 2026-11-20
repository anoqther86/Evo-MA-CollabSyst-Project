# Final URL r6 continuation: independent audit

The final local candidate failed before writing a report. It used **3 additional
requests**, bringing the URL chain to 15 and the campaign to **48/50**. Testing
stopped with two requests unused. The original clarification, task identity,
current requirement fingerprint and cumulative work were preserved. This is a
real same-task continuation, but not a completed write/export/submit recovery.

## Exact blocker

Both critic attempts produced `criterion_checks[2].assessment = "supported"`.
That value is valid for some other check categories but invalid here, whose
allowed values are `addressed`, `explicit_gap`, `revise`, and `insufficient`.
Both attempts failed `AUDIT_SCHEMA_INVALID` at that exact path. The second was
the bounded schema repair and repeated the same invalid value.

The raw judgments contain concrete rework issues, but neither is a validated
semantic rejection. The worker correctly refused to write an unapproved report;
the author did not get a further valid-rejection repair turn. This is continued
review-format fragility, not successful recovery or proven semantic detection.

## Independent proposal quality

The proposed ordered-pair merge broadly implements the clarified policy: retain
old pairs only for keys absent from params, then append every new pair in order.
It preserves the fragment in the reassembly plan and includes useful repeated
key, blank, delimiter, plus/space and Unicode test ideas, clearly unexecuted.

However, the new report again marks every criterion addressed and says COMPLETE:

- C3 attaches `unquote_plus` text to a `parse_qsl/keep_blank_values` claim. This
  repeats the defect identified and repaired inside r5, whose rework advice was
  absent from the restored checkpoint.
- C4's attached quote omits its tuple-order claim. C2's table quote omits its
  added percent-decoding assertion. The recommended `urlunsplit` has no bound
  claim. These are statement/quotation attachment gaps, even if supporting text
  can be found elsewhere in the actual fetched page.
- C6 falsely says `unquote_plus` replaces percent escapes **and** plus signs with
  spaces. Percent escapes decode their represented characters; only literal plus
  signs become spaces. Offline Python 3.11 yields `a+b c/d` from `a%2Bb+c%2Fd`.
  Neither raw critic flags this overstatement.
- Sources remain current `/3/` documentation rather than target Python 3.11.
  Repeated assertions that they apply to 3.11 are not version evidence. This
  applicability gap should remain explicit.

The raw critic's first three issues catch C3, C4 and missing urlunsplit support,
but its `counterexample_found=true` flags sometimes mean “evidence is missing,”
not that an executed or reasoned allowed input disproves the algorithm. It also
overstates “no fetched evidence” where the actual page may contain the material.
Future premise checks must distinguish a missing citation from a failing effect.

## What this run did and did not exercise

It exercised explicit audit-failure checkpoint restoration into r6 and retained
the human clarification without resetting the budget. It made no new source
fetch, write or export. The restored source registry's new behavior therefore
has offline evidence only. No valid semantic rejection occurred in this r6
attempt; incoming and outgoing pending-advice packets are both absent. The new
packet retention and lone-negative-verdict repair branches are not live-proven
by this run. The immutable r5 checkpoint cannot gain advice retroactively.

The exact installed r6 image passed **1689 offline tests** in 113.45 seconds.
That supports regression safety of tested code paths; it does not overturn this
live failure or establish research correctness.

Evidence: [outcome](20261117-r6/app-url-human-audit-resumed/role/outcome.json),
[raw worker/audits](20261117-r6/app-url-human-audit-resumed/role/step-06-result.json),
[offline identity and decoder checks](20261117-r6/app-url-human-audit-resumed/independent_diagnostics.json),
and [installed-image suite](verification/offline-suite-r6.txt).
