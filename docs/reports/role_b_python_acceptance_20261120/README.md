# Python Researcher follow-up on local v4.4

Both fresh runs used the same Python 3.12 documentation snapshot and the same task, with a separate interaction history and a shared cap of ten official DeepSeek V4 Pro requests. The task explicitly asked whether the documentation prefers a reopening option and why. The author received neither the answer nor a target passage. Each run began with fetched evidence already supplied. The endpoint under test was a Researcher-approved local file. The assessment involved no Coder or external Reviewer. [Assessment protocol](assessment-protocol.md) · [Frozen inputs and parameters](manifest.json)

## Citation selection

| Author output | First generated proposal | Author's revision |
| --- | --- | --- |
| Trial 1 | C4 selected a 555-character catalog passage starting at character 4617. It covers both options, identifies the preferred option inside a context manager and gives its cleanup rationale. C2 omitted its own claimed finalization caveat. | C4 retained all three elements in a literal passage starting at 4750. C2 now attached the complete caveat to its own statement. |
| Trial 2 | The comparison appeared as C5. The author selected the same 555-character passage independently under a different run-specific evidence ID. The first action triggered the checker for numeric evidence in C1. | C4 retained both options and the reason in a literal passage starting at 4750. The author supplied a URL and evidence event for each claim in its metadata but omitted every URL from the report body. The original run stopped before its internal audit. |

The two first drafts independently selected the complete evidence. In the source's terms, the second option **assists** automatic cleanup on exiting the context manager. Neither author represented this as a guarantee. The revisions also kept the evidence about retaining a file for reopening bounded to closure. All statements in the four proposals have attached quotations traceable to the public receipt. The trace checks provenance. Semantic assessment used each statement's own quotation. [Source selection trace](selection-trace.json)

## Accepted output and independent assessment

Trial 1 took five provider calls. A first audit identified the missing caveat in C2, but one additional issue quoted a passage that did not exist verbatim in the report. The controller required a corrected judgment. A valid revision request then returned to the author. The new C2 and the preserved C4 passed the final internal audit. The written bytes matched the approved digest and the report registry recovered all four statement/quote pairs. [Accepted report](trial-1/version-1/research.md) · [Audit events](trial-1/final.json) · [Readback](trial-1/readback.json)

The report marks the task complete. Its text does not explicitly resolve the requested combination of `delete=False` and normal context exit. The default setting at context exit is also left to inference from the rule about closing. Full coverage of every parameter/event combination is still a separate open issue.

Trial 2's original two author responses were reused after a local citation-format correction. Only entire plain paragraphs matching distinct, receipt-bound claim records qualified for citation labels. The replay verified the original author requests and responses before making two new official internal audit calls. The text under audit retained all four author statements and both its finalization caveat and the complete recommendation quote. Both judgments requested revision but combined two noncontiguous report passages with an ellipsis. The controller rejected both judgments. Neither authorized a file write. [Original outcome](trial-2/summary.json) · [Draft after citation formatting](trial-2-followup/audited-draft.md) · [Audit events](trial-2-followup/live/final.json)

Independent assessment found a substantive scope issue in trial 2. C3 says deletion occurs *only on normal exit* or else on finalization. Its own source refers to context-manager exit generally. The added restriction can mislead a reader about exit following an exception. C4 mentions cleanup assistance on normal exit without making normal exit a necessary precondition. Its recommendation and rationale remain supported. The report also leaves `delete=False` on normal context exit unaddressed while marking the handoff complete.

## Offline and live checks

The original six-claim failed draft triggers the new author preflight on C4 only. On an unrelated example about keeping a ticket or its checksum, the guard catches a missing recommendation or missing reason and permits a narrower statement. The compact audit retains every indexed fragment and its direct literal witness. Against the same archived 23-fragment draft, its input plus schema decreased from 50,926 to 24,839 UTF-8 bytes. These sizes measure serialization. The old unsuccessful live audit consumed 16,384 completion tokens. [Archived result](../role_b_v44/verification/python-independent-grade.md)

Before the fresh live trials, the offline suite passed 2,384 tests. A frozen-source rerun including the new campaign tests passed 2,387 with seven historical v4.3 replay tests skipped. An offline Apptainer run exercised receipt validation, audit, local write and digest readback. [Frozen suite](offline-tests-frozen.txt) · [Bridge smoke](offline-bridge-smoke.txt)

After the source-label recovery change, 2,405 offline tests passed and the same seven historical v4.3 tests skipped. [Recovery suite](offline-tests-recovery.txt)

## Final diagnostic and usage

For claim-specific issues, the compact audit now offers the actual claim IDs in the current report. A model can point to one ID and the controller resolves its unique literal statement. Other issues can quote a contiguous body excerpt. Unknown IDs, ambiguous matches, stitched excerpts and a pass that carries adverse findings fail validation. Offline regressions cover both valid claim pointers and the two unchanged malformed live judgments. The final code also reproduced trial 1's approved file byte-for-byte on a replay of its recorded responses. [Trial 1 offline replay](offline-trial-1-replay-final.json)

The tenth provider call read the identical trial 2 draft, task and source evidence with the new issue format. The model returned `pass`, no issues and no counterexample for C3. It did not exercise a claim pointer. This disagreed with independently identified scope and coverage problems. The final diagnostic was restricted to obtaining actionable rework because previous readings had identified a substantive adverse signal on these same bytes. Its controller blocked the positive response and wrote no report. The new anchor format works offline. A live model using it successfully on this draft remains unverified. [Raw opinion](trial-2-final-diagnosis/live/one-provider-result.json) · [Final diagnostic outcome](trial-2-final-diagnosis/live/summary.json)

An offline replay sent the very same raw positive opinion through the ordinary production checks without the diagnostic-only veto. The checks validated the opinion and returned a `files.write` request. No tool executed during this replay. This confirms a possible ordinary-path false approval for this wording. The final full offline run passed 2,422 tests with seven skips specific to the v4.3 byte-identical historical inputs. [Production-path replay](offline-final-opinion-production.json) · [Final offline suite](offline-tests-final.txt)

| Measurement | Observed |
| --- | --- |
| Complete recommendation evidence on the first draft | 2 of 2 independent runs on this source-conditioned question |
| Author revisions retaining that evidence | 2 of 2, with the same 422-character literal quote |
| Accepted local reports and verified reads | 1 of 2 |
| Report fully covering every requested lifecycle combination under independent inspection | 0 of 2 |
| Actual official provider calls, including post-hoc diagnoses | 10 of 10, comprising four author and six internal critic requests |
| Completion tokens for the six critic calls in order | 8,524, 5,747, 5,280, 8,688, 5,285 and 6,239 |
| Provider-reported totals | 97,197 input, including 54,400 cached, and 74,559 output; 171,756 total |

All six critic calls finished below the old 16,384-token ceiling. The live harness allowed up to 32,768 for the critic. This experiment establishes citation selection twice and an accepted file once. It also exposes two distinct sources of remaining false approval: the word “only” combined with a narrower event, and handing off a report as complete when a requested lifecycle case has neither an answer nor an explicit gap. [Shared call ledger](topic-ledger.json)
