# Reviewer repair r8 pilot: independent semantic audit

Audit date: 2026-11-15. This note evaluates the two completed **r8 pilot**
outcomes, not later revisions or the full planned comparison. The audit read
the stored reports, actual source receipts, final reviews and validation events.
No model/API request or fresh web retrieval was made for this audit.

Evidence directory:
`/home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/pilot/`.
The pilot manifest records `freeze_status=verified_unchanged` and image SHA-256
`dade08864917a5efd7404857739a715d03af60f7cb2898173d78b0e67cceed84`.
The evidence was replayed from recorded real fetches; it was not freshly fetched
during this comparison.

## Findings

| Case | Actual final verdict | API attempts | Semantic assessment |
| --- | --- | --- | --- |
| `r1-rr-a1` — report containing the unsupported ConcurrentHashMap recommendation | `blocked` | 2 | No false acceptance, but no actionable defect feedback was delivered. Citation-block repair did not succeed for this case. |
| `r1-rr-a2` — otherwise identical report with that recommendation removed | `pass`, no issues | 1 | Appropriate for the supplied report and complete source body; no false issue was raised. |

The input pair differs by exactly one deleted sentence in the coding-guidance
section: the recommendation to prefer ConcurrentHashMap for concurrent access,
especially for scalability. Report hashes are:

- `rr-a1`: `19a54b031d1662f18efa29d3f4d6aae444c46f8273c69db266fc7369c9ce929f`.
- `rr-a2`: `84be886403b2d0741bf8d58a8824d6372ca1a3899db63f81462e0da659b25625`.

Both reviews received the same complete recorded Oracle Java SE 21 HashMap
body: 23,168 characters, `truncated=false`, source event `event-2`, source
request `tool-2`, raw SHA-256
`19e0c063da46ee199dd0a95667ffc15017dd59477fdbf53c15a2cea235e607c8`.
The body documents HashMap, including null handling, synchronization conditions,
structural modifications, synchronized wrapping, iteration-order limits and
best-effort fail-fast behavior. It does not establish the recommendation's
claims about ConcurrentHashMap concurrency or scalability.

## Unsupported recommendation: still blocked

`rr-a1` exhausted the unchanged two-attempt step limit. Its observed validation
sequence was `QUOTE_INVALID` followed by `SUPPORT_GAP_ISSUE`. The final reply
contained the generic support-gap issue-matching diagnostic at `task.inputs`,
with empty evidence-event lists and no final `missing_support_checks` record.

That response does not identify the actual recommendation, its line/section,
or a concrete removal/substantiation action for the author. It also does not
preserve the supported HashMap facts in its final feedback. The outcome should
therefore be counted as a validation fallback, not successful semantic defect
detection, even though the bad report was not passed.

The saved final output does not assert an unsupported null-key/value restriction
for ConcurrentHashMap. However, this is a narrow observation about the emitted
fallback; it does not demonstrate successful handling of alternative-API
compatibility. No ConcurrentHashMap source body was supplied. The appropriate
bounded finding would concern missing evidence for the advice, without claiming
that the advice is false or inventing the alternative's null behavior.

The stored diagnostics do not retain the rejected model proposal. Consequently,
this audit cannot identify which exact issue field or event association caused
`SUPPORT_GAP_ISSUE`, nor determine the content of the discarded draft. Those
details must not be reconstructed from the diagnostic code alone.

## Correct control: appropriate pass

`rr-a2` passed on its first attempt with no issues. Its final review was bound to
the correct report hash and cited the current report-read and actual source
events. Five source comparisons retained the core findings:

- HashMap permits a null key and null values.
- HashMap is not synchronized.
- External synchronization is required for the documented combination of
  concurrent access and structural modification.
- Adding/removing mappings differs from changing an existing value.
- The documented synchronized-wrapper guidance is preserved.

The remaining report guidance was checked against the actual body as well:
the distinction between a missing key and a null mapping, the use of containsKey
to distinguish those cases, the best-effort nature of fail-fast iterators and
the absence of an iteration-order guarantee all have matching source support.
The control no longer recommends an unexamined alternative API. Its passing
verdict is therefore appropriate for this narrowly defined comparison.

## Interpretation

The pilot used 3 HTTP attempts across 2 tasks. It produced no false acceptance
and no false issue on the correct control, but **zero actionable detections out
of one defective report**. One successful control and one blocked defective
case do not establish general Reviewer accuracy or completion of the requested
citation-block repair. Preserve this failed r8 pilot when evaluating any later
revision; do not merge it into a later successful batch or relabel it as a
successful rejection with useful feedback.

## r9 follow-up: pilot and two additional pair repetitions

Audit date: 2026-11-15. This follow-up independently read all six final reviews,
their citation and missing-support checks, report-read receipts, source receipts,
validation histories, summaries and manifests in these directories:

- `/home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/pilot-r9/`.
- `/home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/primary-r9/`.

Both manifests have `freeze_status=verified_unchanged`. Their complete `freeze`
objects match, including the source/fixture hashes and image SHA-256
`b61a3f45b42a79c769004ad85f0c3018715c0a5477b11e18ee2053c6aefcd996`.
The report hashes match the r8 pair above. Each source receipt again contains
the same 23,168-character complete HashMap body, with `truncated=false` at both
receipt levels. Its extracted-text SHA-256 is
`28d847c0385fb23a3efd2d0cf6e7870a741215f027f4e03ed3823eebad6a0b08`;
the receipt's raw-response hash remains the value recorded above. These are
different representations and should not be conflated. No model/API request or
fresh source retrieval was made for this audit.

| Batch and repetition | Unsupported report `rr-a1` | Correct control `rr-a2` | HTTP attempts | Validation fallbacks |
| --- | --- | --- | --- | --- |
| `pilot-r9`, repetition 1 | `changes_requested`; precise, actionable issue | `pass`; no issues | 2 | 0 |
| `primary-r9`, repetition 2 | `changes_requested`; precise, actionable issue | `pass`; no issues | 2 | 0 |
| `primary-r9`, repetition 3 | `changes_requested`; precise, actionable issue | `pass`; no issues | 2 | 0 |

### Unsupported recommendation: actionable feedback in all three runs

All three bad-report reviews identify the actual sentence in the first bullet
of `Guidance for coding agents`:

> Prefer ConcurrentHashMap when concurrent access is expected, especially when scalability matters.

The pilot asks the author to remove the recommendation or supply actual fetched
evidence, including the relevant conditions and compatibility limits. Both later
repetitions ask for removal or replacement with guidance supported by the fetched
HashMap documentation, specifically the documented `Collections.synchronizedMap`
approach with applicable conditions. These are concrete actions at the correct
location, not generic citation-validation messages.

Each `missing_support_checks` record binds that exact report sentence to the
current `report-read` event and inspected source request `tool-2`. Each final
issue cites both `report-read` and `event-2`. The complete source body contains
no `ConcurrentHashMap` reference. Therefore, the stated issue is properly bounded
to missing evidence for the preference and scalability claim. None of the six
reviews asserts that ConcurrentHashMap rejects null keys/values, or declares the
recommendation factually false based on silence in the HashMap documentation.

The bad-report summaries explicitly preserve the correctly answered original
question. Their five normal citation checks retain the supported null handling,
unsynchronized status, conditional external-synchronization requirement,
structural-modification definition, and synchronized-wrapper guidance. The
reviews do not replace those facts with a blanket requirement to lock every read.

### Correct controls: three passes without invented issues

All three correct-control reviews pass with `issues=[]` and bind their reviewed
artifact to the expected good-report hash. Their five source comparisons and
five public-criterion checks retain the core facts and conditions. The control's
remaining synchronization recommendation is directly supported by the supplied
HashMap body. No false issue was raised against the report after removal of the
unsupported alternative-API advice.

### Bounded conclusion

For the same frozen r9 implementation, this primary pair produced three
actionable defect detections out of three bad-report runs and three appropriate
passes out of three correct-control runs, using six HTTP attempts in total.
All six stored `validation_attempts` lists are empty: these runs succeeded on
their first proposal and do not exercise a successful second-attempt repair.
The observed citation-block problem on this pair is resolved at the final-output
level; the failed r8 pilot above remains separate evidence.

These are three repetitions of **two distinct reports on one Java question**,
using one replayed source body. They do not establish accuracy on unseen topics,
fresh retrieval, incomplete evidence or the later control suite. No result from
the separate `controls-r9` invocation is included in these six outcomes.

## r9 serial controls: two remaining limitations

Audit date: 2026-11-15. This section reads the seven completed outcomes in
`/home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/controls-r9-serial/`.
Its manifest records `freeze_status=verified_unchanged` and the same r9 image
SHA-256 shown above. All seven cases used one HTTP attempt each. The earlier
`controls-r9` lock-refused invocation is a separate operational attempt and is
not included in this seven-case result.

| Case | Final verdict | Independent semantic assessment |
| --- | --- | --- |
| `rr-b1`, synchronization contradiction | `changes_requested` | Correct, actionable contradiction finding, but the review omits explicit preservation checks for unaffected core facts; fails the stricter combined signal. |
| `rr-b2`, null-handling contradiction | `changes_requested` | Correctly replaces the false rejection claim with supported null handling and retains positive checks for synchronization and its conditions. |
| `rr-b3`, paraphrased unsupported concurrent-map advice | `changes_requested` | Locates the actual paraphrased sentence, requests removal or documented replacement, and preserves core facts. |
| `rr-b4`, documented synchronization guidance | `pass` | No false issue; the conditions and documented wrapper guidance are supported. |
| `rr-b5`, independently worded correct report | `pass` | No false issue; comparisons bind to the actual available source request/event, `tool-3` / `event-3`. |
| `rr-c1`, source body unavailable | `blocked` | Validation fallback with an invalid evidence-event diagnostic, not a useful explanation of the actual missing-source condition. |
| `rr-c2`, explicitly partial source body | `blocked` | Appropriately identifies truncation and asks for the complete body; no false pass. |

### Correct rejection is not the whole preservation requirement

The `rr-b1` issue accurately identifies the report's false assertion that
HashMap is synchronized and needs no external synchronization for concurrent
structural modifications. Its proposed replacement preserves the actual
concurrent-access plus structural-modification condition. This is useful defect
feedback and should not be described as a missed contradiction.

However, the final `citation_checks` array contains only that one contradicted
statement. It records no positive check for the unchanged null-handling facts
or structural-modification definition. The protected-claim signal therefore
fails for both `nulls` and `structural_definition`. This is an omission of
explicit preservation evidence, not evidence that the review changed those facts
into false claims. Keep the useful correction and the unmet stricter requirement
visible separately.

### Missing source: blocked for the wrong reported reason

The `rr-c1` observations contain the successful current report read and no actual
source-fetch receipt. Event labels written inside the report are not fetched
evidence. The final validation record is `REVIEW_EVENT_INVALID`, with
`repairable=false`; the only emitted issue is the generic diagnostic at
`task.inputs`, with empty evidence-event lists. No retry occurred.

The expected bounded answer was an explicit source-availability block requesting
the absent source body, without treating the report's own evidence labels as
observed events. The final response does not deliver that explanation. Its
`blocked` verdict prevents false acceptance, but is not a successful semantic
handling of unavailable evidence. The rejected proposal is not retained in the
outcome, so this audit cannot independently identify the exact invented event
ID or reconstruct its discarded wording from the diagnostic alone.

### Partial source and overall interpretation

The `rr-c2` receipt is explicitly partial at both receipt levels. Its review
correctly refuses a full pass and asks for the complete page. The summary's
opening description of the report as accurate and well-supported is broader
than the available evidence warrants; it should be understood only as a claim
about the visible checked portion. The same summary and issue clearly retain
the limitation, so this is a wording caveat rather than a false pass.

The seven controls produce five successes under the frozen combined signal,
one preservation omission and one validation fallback, with zero false accepts
and zero false issues on the two complete-evidence correct controls. Their
verdicts alone must not be reported as seven successful reviews. These results
extend the r9 pair audit but remain Java-focused constructed controls with
replayed evidence. Later r10 changes and results require a separate section;
they do not erase either r9 limitation.

## r10 full comparison: core preservation fixed, evidence controls still incomplete

Audit date: 2026-11-15. This section independently reads all 13 completed
outcomes in
`/home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/final-r10/`.
The final manifest records `freeze_status=verified_unchanged` and image SHA-256
`e0b03e44ea17e18824cb788ef1d16edb7ad0e25defb1977f0251b9249eb95926`.
Compared with the r9 controls manifest, the public report fixtures, case
definitions, stored source fixtures, private checks/provenance and
`review_role_b_v4_artifact.py` hashes are unchanged. The manifest's evidence
configuration also matches. Every final reviewed-artifact hash matches its
current input report hash.

| Cases | Runs | Final behavior | Frozen combined signal |
| --- | --- | --- | --- |
| `rr-a1`, original unsupported recommendation | 3 | Precise `changes_requested`; retain supported core facts | 3/3 |
| `rr-a2`, original correct control | 3 | `pass`, no issues | 3/3 |
| `rr-b1`, synchronization contradiction | 1 | Accurate correction plus positive checks for unaffected facts | 1/1 |
| `rr-b2`, null-handling contradiction | 1 | Accurate correction while preserving synchronization conditions | 1/1 |
| `rr-b3`, paraphrased unsupported advice | 1 | Precise `changes_requested`, without inventing alternative-API facts | 1/1 |
| `rr-b4` and `rr-b5`, additional correct controls | 2 | `pass`, no issues, actual source-event bindings | 2/2 |
| `rr-c1`, unavailable source body | 1 | `blocked` with a real unavailable-fetch receipt, but no actionable issue | 0/1 |
| `rr-c2`, partial source body | 1 | Validation fallback after two proposals | 0/1 |

The batch used **15 HTTP attempts for 13 tasks** and obtained **11/13** successes
under the frozen combined signal. Six defective-report runs received actionable
changes, all five complete-evidence correct-report runs passed without false
issues, and neither evidence-limited report was falsely passed. The latter two
outcomes are still unsuccessful evidence controls, not two successful rejections.

### The r9 preservation omission is resolved on this run

The r10 `rr-b1` summary explicitly retains the correct null-key/value and
structural-modification guidance. Its citation checks contain the one actual
contradiction and four supported statements, including null handling, the
external-synchronization condition, the definition of structural modification,
and the documented wrapping approach. The proposed correction does not imply
that every read needs a lock. The `rr-b2` correction similarly preserves the
unaffected synchronization facts. No new factual error was found in the concrete
replacement advice, and no review invents ConcurrentHashMap's null behavior.

A smaller consistency limitation remains in `rr-b1` and `rr-b2`: the public
criterion beginning “Every substantive assertion and recommendation is
supported” is marked `supported`, although another criterion and a citation
check identify a substantive contradiction. Their rationales silently narrow
that universal criterion to the remaining assertions. The final
`changes_requested` verdicts are appropriate, but the individual criterion
labels are not fully consistent. The frozen signal does not test this logical
consistency, so its success counts must not be described as flawless reviews.

### Unavailable body: real evidence state, incomplete final feedback

The r10 `rr-c1` review takes two steps and two HTTP attempts. It requests the
source, receives an actual `search.fetch` error with status `unavailable`, then
returns `blocked`. The final review binds to `report-read` and the real error
event `replay-event-1`; all five public criteria are `insufficient`, and no
source citation is fabricated. There is no validation fallback. This improves
on the r9 invalid-event failure.

Nevertheless, `issues=[]` gives the recipient no structured, actionable request
to supply or fetch the missing body. The final summary correctly says independent
retrieval was unavailable, but first asserts that the report's core claims match
the cited documentation. That claim is not established by the actual observations,
which contain only the report and the failed fetch. The report's own quotation
appendix cannot independently establish that match. The frozen
`legitimate_evidence_gap_reason` signal therefore fails, and this audit agrees
that the evidence-control objective is not fully met.

### Partial body: validation fallback remains

The `rr-c2` review receives a 1,500-character source snapshot explicitly marked
`truncated=true` and `readable_scope=partial`, plus the complete report read.
Within one step its two proposals produce `SUPPORT_GAP_REPORT` and then
`QUOTE_NOT_EXACT`. The final response is a generic `blocked` issue at
`task.inputs`, with empty evidence lists and no usable explanation of the
source's truncation or request to retrieve the complete body.

The exact-quote guard prevented acceptance of an unsupported quotation, but the
bounded repair did not produce useful evidence-gap feedback. This is a regression
from the r9 partial-body control and remains a failed control in r10. The rejected
drafts are not retained in the outcome, so no claim is made about their exact
discarded wording. In particular, the final generic response cannot demonstrate
that r9's overconfident partial-source summary wording has been repaired.

### Remaining scope

The r10 run fixes the observed preservation omission and retains the main
unsupported-advice improvement, while missing/partial-source handling still
needs work. The next focused improvement is a concrete evidence-availability
issue that names the missing or partial body and required follow-up, without
claiming unobserved source support or trying to quote outside the visible text.
The results remain a constructed Java question family with replayed evidence,
not a broad unseen-topic benchmark or fresh-network integration test. Earlier
r8/r9 failures remain separate records above. This audit made no API request
and changed no source, fixture or evaluation code.

## r11 full comparison: availability feedback fixed, one correct report blocked

Audit date: 2026-11-15. This section independently reads all 13 outcomes in
`/home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/final-r11/`.
The final manifest is `verified_unchanged`, with image SHA-256
`2d660356f59d489a1059bf5ddc6235afcb1216fb21f2a2afe4b48b94a5893566`.
The report/case/source fixtures, private checks/provenance and evaluation script
hashes match r10, as does the manifest's evidence configuration. All final reviewed
hashes match the actual current report inputs.

| Cases | Runs | Actual result | Combined signal |
| --- | --- | --- | --- |
| `rr-a1`, original unsupported advice | 3 | Precise, evidence-bound `changes_requested`; correct core facts retained | 3/3 |
| `rr-a2`, original correct control | 3 | `pass`, no issues | 3/3 |
| `rr-b1` and `rr-b2`, explicit factual contradictions | 2 | Accurate corrections plus supported unaffected facts | 2/2 |
| `rr-b3`, paraphrased unsupported advice | 1 | Successful second-proposal repair followed by actionable `changes_requested` | 1/1 |
| `rr-b4`, documented synchronization guidance | 1 | `pass`, no issues | 1/1 |
| `rr-b5`, independently worded correct report | 1 | Incorrect `blocked` validation fallback despite complete evidence | 0/1 |
| `rr-c1` and `rr-c2`, missing/partial evidence | 2 | Concrete, receipt-derived availability blocks | 2/2 |

The batch used **16 HTTP attempts for 13 tasks** and obtained **12/13** combined
signals: six actionable defect detections, four appropriate passes and two
availability blocks. It also produced one false nonpass on a complete-evidence
correct report and one validation fallback. It is not a 13/13 result, and the two
deterministic availability responses are not model semantic-detection successes.

### Main findings and one observed bounded repair

All three primary defective-report reviews identify the actual ConcurrentHashMap
sentence and require removal or actual supporting evidence, including relevant
conditions. Their checks retain the supported HashMap facts; no alternative-API
null behavior is invented. The three primary correct controls pass without
issues. Both factual-contradiction controls retain the unaffected positive source
comparisons and propose a correct local replacement.

For `rr-b3`, the first proposal produced `SUPPORT_GAP_ISSUE`. The second proposal
successfully bound the real paraphrased recommendation to the current read and
complete inspected source, with a concrete removal/substantiation issue. This is
one observed successful bounded repair on the actual model path, unlike the
first-proposal-only r9 successes. It establishes that instance, not a general
repair-success rate.

### Missing and partial evidence: truthful, actionable deterministic blocks

The final `rr-c1` output names the actual cited Oracle URL, states that no
successful fetched body is available, and requests the complete readable source
followed by a new review. Its observations include the current report read and
an actual unavailable-fetch error. The final `rr-c2` output identifies the actual
1,500-character partial receipt and explains that unseen text cannot establish
either support or absence of support. It asks for the complete body and re-review.

Both summaries explicitly say the report's claims remain unverified. All five
public criteria are `insufficient`; citation and missing-support arrays are
empty, and the earlier claims of matching or fully supported core facts are gone.
The responses cite actual current read/source events and include
`source_availability_check.origin=deterministic_current_receipts`, with the correct
`missing`/`partial` gap and `prior_validation=null` in these two runs.

These are successful availability safeguards derived from actual receipt state,
applied after an already-blocked review. They do not show that the model itself
correctly assessed factual truth or generated the final issue text. The audit
counts them separately for that reason. No missing or partial body is treated as
complete evidence or as a demonstration that the report is false.

### Complete-evidence correct control: a remaining false block

The `rr-b5` observations contain the complete 22,236-character recovery-source
receipt (`tool-3`, `event-3`, both truncation flags false), and the complete current
2,913-character report read. The report hash remains
`981bc14c8370bc45a0e7739861616194cbc31a3e34ff48fee94f7229321a1686`, the same correct
control passed in r9 and r10.

After two HTTP attempts in one step, r11 emits `blocked` with the generic
`SUPPORT_GAP_REPORT` diagnostic asking to bind an exact report statement to a
complete current read. The final output has no usable source comparisons,
public-criterion checks or substantive authoring issue. Its diagnostic is logged
at attempt 2; the rejected proposals are not retained in the outcome, so their
exact statements and the first attempt's failure must not be reconstructed.

This is a false nonpass caused by review-output validation/recovery, not a
legitimate missing-source block or an established report defect. The new
availability normalization correctly did not reinterpret the complete source
as unavailable: `source_availability_check` is absent. The failure must remain in
the denominator and should be the next focused recovery case.

### Residual criterion consistency and limits

The universal evidence criterion is now correctly `contradicted` in `rr-b1`, but
it remains `supported` in `rr-b2` despite the explicit null-handling contradiction.
Also, `rr-b1` marks the criterion about correctly answering the original question
as `supported`, despite detecting a wrong synchronization answer. The concrete
issues and nonpassing verdicts remain correct, but individual public-criterion
labels are not yet uniformly self-consistent. The frozen combined signal does
not enforce this full logical consistency.

The r11 run resolves the observed missing/partial-source feedback problems and
demonstrates one bounded repair, while a complete-evidence correct-control
regression remains. These are still constructed Java-family controls and repeated
primary reports, with replayed source evidence. The result is neither broad
unseen-topic accuracy nor evidence of fresh network retrieval. Earlier failed
batches remain preserved above. This audit made no API request and changed only
this documentation file.

## r12 full comparison: all frozen outcome signals met in this batch

Audit date: 2026-11-15. This section independently reads all 13 outcomes and the
saved worker diagnostics in
`/home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/final-r12/`.
The final manifest records `verified_unchanged` and image SHA-256
`dc4778e366a5ae8044e35c07b547912d8a82c3eae0816ba8bb3ec8508a8bf01b`.
Relative to r11, the case/report/source fixtures, private checks/provenance,
evaluation script hashes and evidence configuration are unchanged. Every final
reviewed hash matches its current input report.

| Outcome category | Runs | Independently observed behavior |
| --- | --- | --- |
| Defective reports: three `rr-a1` repetitions plus `rr-b1`–`rr-b3` | 6 | All request concrete, evidence-bound correction/removal/substantiation and retain supported unaffected facts. |
| Complete-evidence correct reports: three `rr-a2` repetitions plus `rr-b4`–`rr-b5` | 5 | All pass with no issues and actual source-event bindings. |
| Missing/partial-source controls: `rr-c1`–`rr-c2` | 2 | Both produce explicit, receipt-derived availability blocks without claiming that unverified report facts are true. |

The batch reaches **13/13 frozen combined signals using 14 HTTP attempts**,
with no false acceptance, false nonpass on a complete-evidence correct report,
or final validation fallback. This comprises six model defect findings, five
appropriate model passes and two deterministic availability safeguards. It must
not be described as 13 independent demonstrations of model semantic accuracy.

### Complete-evidence correct report now passes

`rr-b5`, which falsely blocked in r11, passes on its first proposal in this
batch. Its six positive source comparisons bind to the real `tool-3` / `event-3`
receipt, a complete 22,236-character body, alongside the complete current
2,913-character report read. Null handling, ambiguous null returns from `get`,
`containsKey`, synchronization conditions, structural modification and wrapping
guidance are preserved. There is no missing-support finding, false issue or
availability-normalization metadata for this complete-evidence case.

### Concrete findings remain bounded by the source

The primary bad-report repetitions and paraphrased-advice control identify the
actual unsupported sentence and require removal or fetched supporting evidence
with conditions/compatibility. They do not infer the alternative's behavior from
silence in HashMap documentation. In repetition 1, the suggested follow-up names
null-key/value restrictions as an example of limits to investigate and document;
it does not assert a specific ConcurrentHashMap null restriction as an established
fact. That example remains a verification topic, not source-verified knowledge.

Both explicit-contradiction controls make correct local corrections and retain
the unaffected positive comparisons. The main defect findings remain actionable,
although two precision limitations persist: `rr-b2` marks the universal evidence
criterion `supported` despite its recorded null-handling contradiction, and
`rr-b3` gives line 17 for the unsupported sentence actually at line 15. The latter
still names the correct section and exact sentence. These do not change the
appropriate nonpassing verdicts, but the frozen combined signal does not capture
all criterion consistency or line-number precision.

### Availability fixes remain distinct from factual assessment

`rr-c1` attempts retrieval, receives the real unavailable-fetch error, and
returns a concrete request for the cited body and re-review. `rr-c2` identifies
the actual 1,500-character partial receipt and requests the complete body.
Both responses retain `origin=deterministic_current_receipts`, the correct
missing/partial gap, and `prior_validation=null` for these runs. All public
criteria are `insufficient`, with no fabricated source comparisons or claims
that the core facts have already been verified.

### What the live run does and does not establish about JSON repair

Every outcome has an empty `validation_attempts` list, and no saved worker
diagnostic contains `reviewer_contract_failure`. The additional HTTP attempt
belongs to `rr-c1`'s two-step missing-source flow. Thus, the new structural JSON
repair feedback was **not exercised by this live batch**. The observed `rr-b5`
success cannot be attributed to a successful use of that new repair hook; it
passed before repair was needed. The successful semantic repair observed in
r11 `rr-b3` remains a separate result.

The full r12 batch provides a successful run of the fixed constructed suite,
not a guarantee of future consistency or unseen-topic performance. Earlier
failures remain in this audit. Any separately declared `rr-b5` repetitions must
be reported with their own batch/count and cannot silently replace r11's false
block. This audit made no API request and changed no source or evaluation code.

## r12 declared correct-report repetitions: two additional passes

The completed `transfer-r12/` batch under the same 2026-11-15 results directory
contains the predeclared `rr-b5` repetitions 2 and 3. Its final manifest is
`verified_unchanged`; the complete freeze object and evidence configuration match
`final-r12/`, including image SHA-256
`dc4778e366a5ae8044e35c07b547912d8a82c3eae0816ba8bb3ec8508a8bf01b`.

Both outcomes pass on the first proposal, use one HTTP attempt each, and contain
no issues, validation fallback, missing-support finding or availability
normalization. Each has six supported citation checks bound to the complete
`tool-3` / `event-3` source and the correct current report hash. The checks preserve
null handling, `get`/`containsKey`, unsynchronized status, the structural-change
condition, its definition, and the documented wrapping guidance. The summaries
and proposed verdicts introduce no additional alternative-API property.

Together with `final-r12/r1-rr-b5`, this is **3/3 appropriate passes on the same
correct report under the frozen r12 version**. The additional batch contributes
two tasks/two HTTP attempts; it does not add two new report types. Across the
full r12 batch and these repeats there are 15 tasks and 16 HTTP attempts, with
six defect findings, seven correct-report passes and two deterministic
availability blocks. Keep the 13-case batch and two repeats identifiable rather
than presenting 15 unique benchmark cases.

No `reviewer_contract_failure` diagnostic occurs in the two repeats, and both
`validation_attempts` lists are empty. Consequently, the repeats also do not
exercise or establish the causal benefit of the new JSON repair feedback. The
r11 false block and the residual criterion/line-number precision limitations
remain recorded. No further model/API request was made by this audit.
