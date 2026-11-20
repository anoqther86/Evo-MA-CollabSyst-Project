# Receipt-bound evidence selections

## Observed failure

The archived actual CSV Researcher step at `20261115-r4b/csv-research/role/step-14-result.json` reports `SOURCE_EVENT_INVALID` on its initial proposal and `QUOTE_NOT_EXACT` after the single repair. Its checkpoint contains distinct fetch events for multiple windows of the same documentation URL. The existing bounded diagnostics establish those failure classes; they do not retain the rejected raw claim text, so this note does not invent a character-level diagnosis.

The existing claim placeholders address duplicate generation of a factual sentence in the report and metadata. They do not address copying a source URL, exact passage and matching fetch event together. This change targets that separate mechanical burden.

## Change and boundaries

The Researcher now receives an optional bounded evidence-choice catalog derived from successful eligible fetch receipts and their currently visible literal passages. A choice binds a contiguous source slice to its real URL, event and receipt. Its deterministic ID includes the task, receipt identity, original receipt-text hash and slice positions. Query snippets, failed fetches and unseen omitted intervals do not create choices.

A compact model-authored claim contains `claim_id`, `statement`, `limitations` and `evidence_choice_id`. The task-local registry expands the chosen ID into the unchanged six-field claim shape before the existing reply, quote, event, source, report, handoff and submission guards run. Unknown/stale IDs and any mixed manual source fields are rejected. Statements and limitations are never generated or changed by this expansion. Literal six-field claims remain supported, including quotations outside the catalog that are validated against complete original receipts.

Only entries actually included in the bounded model envelope are stored in the registry. Both prompt layouts preserve the catalog as user data. Registry state belongs to the local per-step agent copy and is not retained on a reused public agent instance. The new diagnostic path uses fixed codes and hints; source text and rejected model content do not enter logs.

The catalog is limited to 24 choices and 8 KiB, and each quote is at most 480 characters. It is further reduced until the existing envelope/provider budget check passes. Ranking uses existing generic task/focus terms and shares opportunities across eligible receipts; it contains no application names or task-specific answer logic.

## Limits

Candidate ranking and IDs establish navigation and provenance, not semantic entailment, source independence, coverage or completion. Sentence/chunk boundaries may omit a necessary qualification, and the budget may omit the relevant passage entirely. The model must choose only supporting excerpts, retain uncertainty, use a literal claim when appropriate, focus its source view, fetch missing material, or hand off explicit gaps. No content is fabricated, no missing source is fetched automatically, and no source or quote validation rule is relaxed.

A separate generic handoff instruction now requires proposed steps to identify supporting claim IDs and inherit their preconditions, configuration, version, lifetime and failure-path limits. A precondition not established by the task must lead to conditional branches, material clarification or an explicit gap and omission of the unsupported step. A PARTIAL label does not excuse an unsafe recommendation. This is a model instruction, not a newly claimed semantic validator: mechanically exact quotations can still be misapplied when turning them into implementation advice.

The separate human-requirement gate is integrated into the Researcher trusted-state projection and sensitive-action guard; its helper implementation and dedicated tests are owned by the parallel reviewer work.

## Executed validation

`initial.log` records an offline Python 3.11 run using the pre-existing r4 Apptainer image, the shared repository bound read-only, and provider calls mocked. **116 tests passed** across the new evidence-choice tests and the existing Researcher v4, repair, alignment, length, source-context and renderer suites. No paid API calls were made by this work.

Coverage includes exact Unicode/punctuation, same-URL separate-window events, invalid receipts and snippets, visible contiguous projection boundaries, stale task/text/event IDs, conflicting source fields, both prompt layouts, bounded repair, body/length/citation guards, context budget, untrusted source text remaining user data, and isolation across reused agents. This is unit-test evidence, not a claim that a new live Researcher run has succeeded.
