# URL query amendment

## Inputs and precedence

- Baseline: `../baseline/solution.py`.
- Actual resolved Reviewer feedback: `/home/aurora/evocollab-sandbox/reports/role-b-v4-application-repair/20261115-r6/human-url-review-resolved/role/outcome.json`, restricted to `final_reply.payload` and `review_issues`. Verdict: `changes_requested` after the human clarification was answered.
- Clarified human policy: remove every old pair whose decoded key appears in `params`; retain all other old pairs in their original order; append every new pair in its input order, including repeats and blanks. Preserve the other URL components and exactly-once query encoding. Empty `params` retains all existing pairs.
- Older Researcher handoff: `../../../20261115-r4b/human-url-research/role/artifact-v1.md`. Its Python 3.11 API discussion remains useful, but its append-only application policy is stale. The root agent reports that the clarification resume failed; no updated Researcher handoff exists. The clarified human requirement takes precedence over the stale append-only proposal.
- Public context: only the URL case from `fixtures/dev_eval/role_b_v4_application_repair/public/cases.json`, plus `test_url_public.py` and `test_url_amended_public.py`. The original case also has the stale append-only policy; its valid absolute HTTP(S) URL precondition and unaffected encoding/component requirements remain applicable.

## Feedback disposition

1. **Blocking replacement issue, accepted.** The baseline decoded all old pairs and appended new pairs without removing matched keys. The amendment builds a set of new keys, filters the decoded old pair list, then appends the unchanged new pair sequence. Filtering preserves the relative order, repeated keys and blanks of every retained old pair; extending with the original sequence preserves every new pair, including repetitions. Empty `params` produces an empty key set and removes nothing. Decoding before matching handles percent-encoded representations of the same key.
2. **Scheme warning, not adopted.** The Reviewer's example `https://user:pass@example.org/p?x=1#frag` does not support the claimed defect: for a valid absolute HTTP(S) URL, the first colon terminates the scheme and precedes any colon in userinfo. Thus `url.partition(":")[0]` yields `https` for that example. Retaining the original scheme spelling also preserves mixed-case schemes; the proposed `parts.scheme` substitution would normalize that spelling to lowercase. The warning supplied no concrete counterexample within the stated input preconditions. Public regressions cover both its userinfo example and mixed-case schemes with userinfo, port, encoded path and fragment. These are authored checks, not executed evidence.

The decoder, form encoder and non-query components are otherwise unchanged. Existing pairs are decoded once with `parse_qsl(..., keep_blank_values=True)` and the resulting sequence is encoded once with `urlencode`; new string pairs enter that encoding step directly. Query-encoding normalization remains permitted by the original public contract.

## Public regressions and validation

`public_regression.py` imports the amended `add_query` and contains eight public test methods covering the Reviewer's replacement example, removal of all matching old repetitions, retained/new pair order and blanks, decoded and empty keys, percent/plus/delimiter/Unicode encoding, empty `params`, userinfo, mixed-case schemes, and fragment placement.

NOT RUN by this Coder. The root agent will execute public checks in the established environment. To run the authored regressions from this directory: `python public_regression.py`.

No private tests, private protocol, audit outcomes, unrelated sibling implementations, or future amendments were consulted. No API calls, core changes, script changes, fixture changes, or Git push were performed.
