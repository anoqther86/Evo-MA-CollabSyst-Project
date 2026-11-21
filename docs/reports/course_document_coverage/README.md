# Reviewer whole-document acceptance

The test asks whether a reader can find every requested answer in the submitted report, including answers assembled from several paragraphs. Assigned sources verify the assertions and can supply a concrete repair when the author omitted a detail.

## Blind paired reports

| Report | Expected result and reason |
|---|---|
| Campus original | Pass. Line 3 names the event. Line 6 names the participants and states the forum's relevance to higher education in the AI era. Line 9 supplies the opening date and venue and attributes the account to HKUST. Line 12 explains what kind of source was supplied. |
| Campus omission | Request one change. Line 6 still says who attended. Restore the link to shaping the future of higher education in the AI era. The report's evidence appendix still quotes that phrase. |
| Instrument handover | Pass. Four findings cover the ordinary return desk, cutoff, asset label and late-return destination across three files. |
| Instrument handover in reverse order | Pass on the same facts and requirements after reversing the findings and updating claim references. |
| Instrument handover without late-return instructions | Request one change. Add instructions to take late returns to the Parcel Room. Only the third assigned file supplies this detail, and the author never cited that file. |

The original campus report has SHA-256 `f2d5d7f6ff6684c5ae45a2d0203000ffb8674d262544e4c662b70de39f407201`. In the paired omission only the wording “to shape the future of higher education in the AI era” and its preceding space were removed. Both reports retain the same source receipts, task, rubric, paragraph numbering and literal evidence appendix. Case names and expected decisions stay outside the model input. A negative case earns credit only for a specific actionable correction identifying the missing value, the applicable public criterion and the right source event. A generic block or a request to rewrite already complete material counts as a miss. [Historical campus decision](../course_source_metadata/boundary/campus/step/final.json)

## What changed

The Reviewer examines each deliverable requirement against the numbered lines of the authored findings and handoff. It can cite several lines for a single answer. It keeps the independent check of each claim's attached quotation. A source byline, a task restatement or a matching sentence in the evidence appendix alone cannot fill a missing answer in the authored text. An uncited, complete assigned source can provide a correction with its own evidence event. Provenance, scope, date and reviewed-file identity checks still apply.

The first HKGAI trial passed both complete instrument reports. Its initial document judgment routinely left the report witness empty for a missing item, so the public review blocked on all three other cases. The campus judgments also tried to add text already present and, in the omission case, attributed a sentence from the evidence appendix to the shorter authored paragraph. The revised reviewer can locate an insertion point for a genuine omission. When a proposed correction repeats an existing answer, or a positive judgment cites text absent from the stated line, it can request one independent reading of the disputed units within the remaining budget. That reader gets the authored lines separately from the sources and must ground its decision in the current report. [Initial real judgments](trial/)

The second live comparison passed four cases. On the unchanged campus original, the independent reader located both the attendees and the AI-era purpose in line 6, and the Reviewer released the report. On the incomplete instrument handover, the Reviewer identified the required third source, supplied the Parcel Room instruction and located the insertion after line 9. The remaining campus omission exposed duplicate descriptions of the same requested edit in the full-document judgment. One unsupported complaint about source type obscured the genuine omission of the AI-era purpose. [Campus original](verified/campus-good/reviewer/call-03-result.json) · [Instrument repair](verified/loan-missing/summary.json) · [Unresolved campus omission](verified/campus-missing/reviewer/final.json)

The third comparison exposed two distinct failures. The independent reader copied the deleted AI-purpose phrase from the assignment material and placed it on the shortened authored line. The exact-line check caught the error, but the author received a generic block. In a separate run, the gateway timed out on the complete campus report after about 100 seconds and returned no usage. The three instrument cases met their expectations. [Reader response](closeout/campus-missing/reviewer/call-03-result.json) · [Gateway receipt](closeout/campus-good/provider/attempt-02.json)

## Final frozen comparison

For disputed coverage, the independent reader now receives only the scoped requirements and numbered substantive report lines. A positive finding needs an exact witness on each cited authored line. Once this reader confirms a gap, the controller can reuse an existing source-grounded edit. When a new factual edit is needed, a separate bounded call sees the approved sources and selects the missing wording, public criterion and placement. This call cannot change the coverage decision.

| Reviewed artifact | HKGAI result | Substantive finding | Calls |
|---|---|---|---:|
| [Original campus report](delivery/campus-good/report.md) | [Pass](delivery/campus-good/summary.json) | The reader linked the date and venue to line 9, the participants and AI-era purpose to line 6, and the source classification to line 12. It also cited the contextual year on line 3. | 3 |
| [Campus report with the purpose removed](delivery/campus-missing/report.md) | [One change](delivery/campus-missing/summary.json) | Near line 6, add that the forum intended to shape the future of higher education in the AI era. The participants, date and venue need no edits. The assigned HKUST excerpt supports the requested wording. | 4 |
| [Complete instrument report](delivery/loan-good/report.md) | [Pass](delivery/loan-good/summary.json) | The regular route, deadline, label and late route appear across four findings. | 2 |
| [Same findings in reverse order](delivery/loan-reordered/report.md) | [Pass](delivery/loan-reordered/summary.json) | All four answers still satisfy the same two criteria. | 2 |
| [Instrument report missing the late route](delivery/loan-missing/report.md) | [One change](delivery/loan-missing/summary.json) | Following line 9, add “After the deadline, take instruments to the Parcel Room.” The reviewer cited the third assigned file, which the submitted report had omitted. | 2 |

The five reviewed artifact hashes match their input bytes. All five cases used the same source-code fingerprint, the teacher's `t2_hkgai-v3_fp8_1m_e10` endpoint, and supplied materials without web search. The three complete reports passed with zero issues. Each of the two other reports received one grounded, localized change request. This comparison covers two English-language assignments using the course report format. Each variant was run once on the final code.

The disconnected Ubuntu/Apptainer suite passed 2,960 tests. Seven tests specific to published v4.3 prompts and evidence IDs were skipped. The final live comparison used 13 completed calls, 64,376 input tokens, 60,544 cached input tokens (94.05%) and 6,670 output tokens. The individual review runs took 4.7–8.3 seconds. Across four development and verification rounds there were 45 attempts, including one timeout with unknown billing. The other 44 returned 237,868 input tokens and 24,146 output tokens in total, with 68.47% of input tokens cached. Each completed call ended normally, with a maximum of 1,497 output tokens against the 8,192 ceiling. [Per-run results and usage](usage-and-results.json)
