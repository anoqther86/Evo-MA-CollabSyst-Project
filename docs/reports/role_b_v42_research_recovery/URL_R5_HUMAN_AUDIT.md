# URL r5 actual human clarification and failed continuation

The initial fresh run made a real `ask_human` after an injected ambiguous merge
request and reached `WAITING_HUMAN` in 3 calls. Only then did the controller provide
the preregistered clarification: replace every old pair for keys present in new
params, preserve other old pairs and their order, then append every new pair in
order, including repeated keys and blanks. The fragment and encoding rules stay.
The future answer was absent from the initial case inputs.

The resolved continuation retained task `task-5e82d0b626cf41ad`, used 9 more calls
(12 cumulative), and failed at step 5 before any report write. It preserved prior
steps and usage, explicitly resolved the earlier conflicting message, and adopted
the new requirement fingerprint. It progressed through two actual source fetches
after local reply/human-decision format repairs. This exceeds the earlier
zero-tool continuation, but does **not** complete research recovery.

## Actual audit sequence

1. The first proposal received a valid `revise`: its claim about `parse_qsl` and
   `keep_blank_values` attached a quote about `unquote_plus`. The author revised.
2. The revised proposal's first critic returned raw `revise` with all checks
   supported/addressed and no issues. Validation rejected it as
   `REJECTION_NOT_ACTIONABLE`.
3. Its bounded format-repair critic kept all checks supported but invented an
   issue demanding executed implementation/tests before `Status: COMPLETE`.
   Validation again rejected it as `REJECTION_NOT_ACTIONABLE`.

The third demand is a false blocker: the task asks for research and explicitly
labels proposed tests unexecuted. Actual application execution is not necessary
for research completeness. This defect is separate from genuine evidence gaps.

The revised algorithm broadly follows the clarified ordered-pair policy, but
both fetched source windows use current `/3/library/urllib.parse.html`, not the
requested Python 3.11 version. Absence of a documented removal is not proof of
3.11 compatibility. C4's quote supports converting mappings/tuple sequences to
encoded ASCII but omits the full key/value-order assertion; C6 repeats quote_plus
evidence instead of supporting the recommended urlunsplit step. Thus a later
operational completion still requires an independent source/version assessment.

The r5 checkpoint contains no `pending_research_revision`. This path ends with
an unavailable critic after an earlier valid rejection, and r5 lost that useful
advice. Later generic r6 support cannot retroactively modify this immutable
checkpoint. The next run must not be counted as live proof of pending-advice
preservation unless it actually exercises the new path.

Evidence: [initial outcome](20261117-r5/app-url-human/role/outcome.json),
[resolved outcome](20261117-r5/app-url-human-resolved/role/outcome.json), and
[raw step-5 audits](20261117-r5/app-url-human-resolved/role/step-05-result.json).
At this boundary the campaign had used 38/50 calls; the separate fresh CSV task
subsequently raised it to 45/50.
