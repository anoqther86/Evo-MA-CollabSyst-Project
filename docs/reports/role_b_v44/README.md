# Role B v4.4 local evaluation

Base commit `68386eba94d7027043db906b50bddd964b60abaa` is the published v4.3 release. The v4.4 experiment uses the V4 agents with Researcher proposal auditing and Reviewer quote preflight enabled, as in the previous end-to-end evaluation.

The subsequent Python Researcher experiment records two independent first drafts, their literal evidence selections and the outcome of writing the actual reports. It retains the original run below as the historical comparison. [Python follow-up results](../role_b_python_acceptance_20261120/README.md)

## Live results

| Evaluation | Actual outcome |
| --- | --- |
| Python A, a correct claim limited to closing | The first run incorrectly requested a passage already present. With that same incorrect first reading, the final Reviewer found the passage inside the claim's own quotation and returned `pass`. [Actual follow-up](python/reinspection/sample-a/final.json) |
| Python B, the unchanged v4.3 report | Initially returned for C4 alone. The fresh second reading requested changes for C3's unsupported extension beyond closing and C4's missing recommendation and cleanup rationale. C1 and C2 retained their supported citation judgments. [Actual follow-up](python/reinspection/sample-b/final.json) |
| Python C, a single overbroad claim | The initial live Reviewer requested changes to the unqualified outcome. Its wording underplayed the supported close-event behavior. [Actual review](python/results/sample-c/final.json) |
| Python, fresh author | C3 in the draft limits nondeletion to closing. C4 still lacks the actual recommendation in its own quote. The critic used its full 16,384 output tokens and returned an unusable response. No accepted Python artifact was written. [Diagnostic draft](python/results/author/diagnostic-draft.md) |
| JavaScript, accepted first draft and simulated human update | On the original task the first accepted draft covered ordering and outcome fields. It lacked the newly requested empty-input state and incorrectly said the source did not specify it. The first public review blocked while validating a source-linked note. Exact replay of its two real responses after the controller fix returned `changes_requested`. [First draft](../role_b_v44_js_loop_20261120/results/version-1/research.md) · [Feedback](../role_b_v44_js_loop_20261120/resume/replay/final.json) |
| JavaScript, actual revision and fresh review | The Researcher used that feedback and the simulated update to replace the accepted first draft. Version 2 distinguishes an already fulfilled promise for empty input from asynchronous fulfillment for nonempty, already-settled input. A fresh two-call Reviewer read the version 2 bytes and returned `pass`. [Accepted revision](../role_b_v44_js_loop_20261120/resume/results/accepted-version-2-research.md) · [Final review](../role_b_v44_js_loop_20261120/resume/results/review-final/final.json) |

DeepSeek official API usage was **10 attempts for Python** (146,592 tokens) and **8 for JavaScript** (130,017 tokens). The failed Python critic is included. Replay and offline regression tests made zero additional HTTP attempts. [Reconciled usage](verification/usage.json)

The final network-disabled suite passed **2,361 tests** and skipped seven byte-exact historical fixtures. Their original v4.3 recovery modules passed all **14 tests** in a separate run against the published commit. The final rendering-only replay reproduced the exact model inputs and retained all three verdicts: Python B requested changes, Python A passed, and JavaScript version 2 passed. [Offline suite](verification/offline-tests-final.txt) · [Final replay](verification/normalized-reviews/manifest.json)

## Behavior under test

Researcher can select a contiguous evidence window of up to 600 characters, including later sentences that qualify the outcome. The selection carries its source offset, evidence event and current task identity. A changed requirement invalidates the old selection. The proposal critic checks whether each positive witness establishes the assigned part, and can request a narrower statement or a better passage.

Reviewer preserves the first reader's fragment assignments. The second reader inspects suspect assignments against the original quotation and can select a corrected literal witness, identify a concrete unsupported assertion, or leave support unresolved. A misplaced witness alone is insufficient grounds to demand an author revision. A recheck cannot silently discard an independently established defect.

The first live run exposed two further requirements. A reader can overlook relevant text already attached to the claim, and a reader can select a valid event-specific passage for a broader assertion. The final candidate permits explicit reinspection of an insufficient finding using the current fragment, a literal witness from that claim, and an explanation of matching scope. It also checks event-limited witnesses for unqualified absence claims. When an issue targets an evidence note in a report, the controller binds the literal report excerpt to its source before returning a correction.

Researcher now ranks an intact passage containing both alternatives and a later backward reference more highly when it matches the task. A regression using the actual Python input verifies that the author can select one continuous passage containing both the options and the source's recommendation. Selection makes the text available to the model. The report still requires an independent semantic audit.

## Evidence

- [Python protocol and predeclared controls](python/PROTOCOL.md)
- [Python inputs](python/inputs/)
- [JavaScript case and simulated amendment](../../../fixtures/dev_eval/role_b_v44_js_loop_20261120/public/case.json)
- [JavaScript predeclared rubric](../role_b_v44_js_loop_20261120/private_eval/rubric.json)
- [First implementation's offline regression output](verification/offline-tests.txt)
- [Final offline regression output](verification/offline-tests-final.txt)
- [Published-version exact replays](verification/published-v43-replays.txt)
- [Independent assessment of the first live Python comparison](verification/python-independent-grade.md)
- [Independent check of the six final JavaScript claims, 22 witnesses and artifact lineage](verification/js-independent-grade.md)
- [First JavaScript review, including its initial blocked verdict](../role_b_v44_js_loop_20261120/results/review-initial/final.json)
- [JavaScript correction returned from the same two recorded model responses](../role_b_v44_js_loop_20261120/resume/replay/final.json)

The two live topics use previously captured official source text. The JavaScript exercise concerns an agent-written research brief for a Coder. Autonomous web discovery and executing a JavaScript application are separate experiments.

## Reproduction

Run the offline suite with the candidate's `src` directory first on `PYTHONPATH`. In the checked environment the source tree was mounted read-only into the Python 3.11 Apptainer image and the container network was disabled. The seven v4.3 tests requiring byte-identical author prompts and evidence IDs are version-specific. Both original recovery test modules were run separately from a clean archive of commit `68386eb`, where all 14 tests passed. The new candidate also checks that an old positive approval cannot authorize the changed request.

The local campaign entry points are `scripts/local/v44_python_comparison.py` and `scripts/local/v44_js_loop.py`. Each topic has its own ten-attempt ledger. Keep the ledgers when interpreting or continuing these runs.

For Python, `scripts/local/v44_python_reinspection.py` injects the actual incorrect isolated readings from B and A into the updated Reviewer, then makes one fresh full-report reading per input. The procedure tests recovery from a known bad first reading. The first stage is recorded and is never billed twice. For JavaScript, `scripts/local/v44_js_resume.py` verifies that the original review messages and schema exactly match both recorded requests, revalidates the actual response, and passes the resulting feedback and amendment to the Researcher. A fresh Reviewer reads the accepted revision before issuing a verdict.

The live Python B review identified the right two defects, but its suggested rewrite introduced an extra context-exit option, and one criterion still reported full quote support. The final rendering change binds scope-related rework to the actual deficient fragment and its narrower witness. A criterion explicitly requiring complete own-quote support remains unresolved while such a gap is open. The recorded judgments and original live output remain available. The final renderer can be checked using `scripts/local/v44_replay_normalized_reviews.py`. [Final review records](verification/normalized-reviews/)
