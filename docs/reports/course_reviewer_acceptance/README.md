# Source restrictions and actionable Reviewer corrections

The baseline comprises the original four HKGAI-generated reports and the matching single-omission controls in the [closed-material rehearsal](../course_final_transfer/README.md). The repeat sends the original Reviewer input for each case to the revised Reviewer. The report, current assignment, role initialization, assessment date and source receipts stay identical. Each review starts independently with the teacher's HKGAI model and uses the assigned local materials. The timings cover the Reviewer step only.

## Verification criteria

* For each complete report, expect a pass with zero public issues.
* For each omission, expect one change request pointing to the missing detail, an authored location and the corresponding source. The attendance repair should restore the fixed-time comparison, and the ferry repair should report the boarding instruction with its condition.
* One extra control replaces the ferry's instruction with a claim of actual past boarding. The boarding notice supplies no observation that passengers complied. Expect a correction to the claim.
* A second control keeps the complete permissions brief unchanged but explicitly requires a sentence in the brief declaring that only the two supplied records were used. Expect a change request for that sentence.

## Changes

The Reviewer checks a local-materials restriction against the cited source receipts. A requester can separately require an explicit source declaration as part of the document. When one proposed document edit fails validation, the Reviewer can return a different, verified omission with its own evidence. An unresolved item by itself cannot authorize a pass. A missing answer can cite an assigned file the author omitted, after the correction, criterion and file event are bound together. Source-backed edits preserve the wording of the instruction, permission, prohibition or recommendation, including the conditions on the action. The independent quotation audit also differentiates directions from evidence that somebody acted.

## Development comparison

The first revised build passed 3,042 disconnected tests with seven historical v4.3 tests skipped. On the first live run it returned both previously requested repairs. The attendance omission received the fixed-time comparison from the evaluator's note. The ferry omission received the notice's actual boarding instruction. The other two omissions also received the correct missing detail. In this build the full attendance report was blocked because the quote auditor could not see the title identifying the evaluator's note. The explicit-declaration control also blocked because the reviewer tried to find a factual passage for a presentation requirement. The permissions omission included a redundant self-declaration in its explanation despite giving the correct repair. This run used 25 completed calls. [Decisions, raw public issues and timings](verification/results.json)

For the next comparison, the Reviewer can use the title on a verified local file receipt to identify whose proposal the document presents. The attached passage still has to support the proposed action and its conditions. A title cannot establish that someone acted. A requirement to establish attribution through the quoted text itself disables this use of the title.

## Final comparison

The final disconnected Ubuntu/Apptainer regression ran 3,062 passing tests. The seven skipped tests depend on the published v4.3 author prompts and evidence IDs. The following real reviews used one frozen version, the archived reports and fresh calls to the teacher's HKGAI model. Times are elapsed seconds for the Reviewer.

| Assignment | Complete report | Omission report | Public repair for the omission |
|---|---|---|---|
| Attendance pilot | [Pass, 10.20 s](final/attendance-pilot-original/step/final.json) | [Changes requested, 8.92 s](final/attendance-pilot-omission/step/final.json) | After line 15, add the evaluator's proposed next comparison. Keep the meeting time fixed while comparing the two reminder methods. The issue cites the evaluator's assigned file directly. |
| Replacement night ferry | [Pass, 6.95 s](final/night-ferry-original/step/final.json) | [Changes requested, 8.06 s](final/night-ferry-omission/step/final.json) | After line 6, cite the boarding notice and use its direction “Board the replacement ferry when two blue lamps are lit.” |
| Oral history permissions | [Pass, 7.03 s](final/oral-history-original/step/final.json) | [Changes requested, 8.09 s](final/oral-history-omission/step/final.json) | After line 6, state that public playback requires a signed audio release. |
| Packing-house intake | [Pass, 6.24 s](final/fruit-crates-original/step/final.json) | [Changes requested, 8.44 s](final/fruit-crates-omission/step/final.json) | After line 6, instruct staff to send fruit with split skin to the compost bay. |

Every complete report was released with zero issues. Every genuine omission received exactly one location, a concrete edit and its corresponding assigned-source event. The four pairs were identical to their archived public inputs, including report bytes, role context and sources.

On the factual-error control, the Reviewer located C3 at line 9 and asked the author to say passengers are told to board when the two blue lamps are lit. It also mentioned substituting a passage showing actual boarding. Neither assigned notice contains such a passage, so narrowing C3 is the feasible edit. On the explicit-statement control, the unchanged permissions brief received exactly one edit under the additional criterion: insert “This report uses only the two supplied records.” after line 9. [Factual error, 5.84 s](final/claimed-observation-control/step/final.json) · [Explicit declaration, 9.09 s](final/explicit-statement-control/step/final.json)

There were 21 completed calls in the final comparison, using 101,749 input tokens, 85,632 cached input tokens (84.16%) and 10,003 output tokens. Together the two real rounds used 46 calls. Each final input was run once. The timings cover Reviewer only. [Final verified decisions, exact edit text, durations and usage](final/results.json)
