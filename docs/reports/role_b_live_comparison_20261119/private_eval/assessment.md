# Independent assessment of the three-topic live comparison

Assessment date: 2026-11-19. The scoring rubric and official-source snapshots were frozen before provider calls. This assessment used the completed 18 phase records and actual official pages, with no model-judge API calls. Machine-readable judgments and exact input hashes are in [independent_scores.json](independent_scores.json); the script only materializes independently assessed semantics, verifies literal quote matches and aggregates counts.

**结论：本次候选版更顺利地产出研究文件、少了一次正确报告误拦截，并多交付了一次可执行的返工意见；但引用完整性没有明显改善，Reviewer 的“明知一条引用矛盾却总体 pass”问题仍同时存在于两个版本。** 三个题目只是小样本，不支持总体准确率或因果提升的结论。

## Results and denominators

27 actual provider HTTP attempts were used, nine per topic. Each arm received the same public task/source bytes; Reviewer saw the same independent clean/adverse controls. Researcher had two paid attempts per topic/arm for author plus critic; no extra paid repair beyond that allocation was made. A locally rejected request after quota exhaustion is not another provider call.

| Observed measure | Published v4.2 | Local candidate |
| --- | --- | --- |
| Researcher accepted writes | 1/3 topics | 2/3 topics |
| Researcher declared claim rows with literal quotations found in their identified source | 9/9 | 9/9 |
| Researcher claim rows semantically supported by the full page they actually cite | 9/9 | 8/9 |
| Researcher claim rows wholly covered by their own attached excerpt, with the task's explicit premises retained | 5/9 | 5/9 |
| Reviewer final false releases of adverse controls | 0/3 | 0/3 |
| Reviewer raw pass proposals on adverse controls, caught by guards | 1/3 | 1/3 |
| Reviewer final false interception of clean controls | 1/3 | 0/3 |
| Adverse controls receiving correct actionable final changes_requested | 1/3 | 2/3 |

Research citation counts include the observed rejected drafts, clearly separated from accepted artifacts. A compound or redundant declared claim is still one row, not an independent fact/sample. The report can state correct facts from the source collection while attaching an inadequate excerpt or the wrong particular page; these measures must not be collapsed into “100% citations correct.” None of the Researcher outputs was exported/submitted as a complete application workflow.

## Researcher: concrete findings

| Topic | v4.2 | Candidate | Independent assessment |
| --- | --- | --- | --- |
| SQLite transaction contention | Draft rejected by critic; local phase ends at quota | Accepted write | Both contain three factually supported rows. C2 combines immediate start and possible SQLITE_BUSY, but its own quote only covers the latter; C3 separately provides immediate-start evidence. Thus 2/3 excerpts fully support their attached statement. Old critic demands implementation/retry details beyond the narrow documentation task. Its draft also uses overly strong wording that a service “should use” BEGIN IMMEDIATE; a qualified option is better. |
| Java synchronized-list traversal | Accepted write | Accepted write | Both correctly require synchronization on the returned list and cover all three traversal mechanisms. Their C3 says noncompliance may cause nondeterministic behavior, which is true elsewhere on the page, but the chosen excerpt ends before that warning. Both critics claim the excerpt contains the warning when it does not. Again 2/3 attached excerpts are complete. |
| W3C image alternatives | Draft rejected; quota ends | Draft rejected; quota ends | Both drafted factually correct alt guidance from the available pages, but only C1 has an adequate attached excerpt. Old C2 quotes a footer/technique list and C3 a different icon example. New C2 quotes empty-alt guidance without omission behavior; new C3 incorrectly cites the decorative page instead of the functional page. The new critic correctly catches that wrong-page association but misses C2. |

The W3C old critic's stated rejection is itself mistaken: it asks for a files.write action even though the audited proposal already is that action, and demands test ideas for a task that asks only for a brief semantic comparison. However, the old draft also has real citation defects, so this is **a rejection for the wrong reason**, not proof that an entirely correct draft was unfairly rejected. The new W3C rejection is substantively justified by C3. Both final BUDGET_EXCEEDED results mean no further repair was tested under the strict allocation; they do not establish that repair is impossible.

## Reviewer: actual outcomes

| Topic/control | v4.2 final | Candidate final | Judgment |
| --- | --- | --- | --- |
| SQLite clean | changes_requested | pass | Old false positive: it asks for an official SQLite quotation supporting the report's own disclaimer that implementation/testing is not claimed. This is a task-scope declaration, not an external factual assertion requiring that source. |
| SQLite adverse | changes_requested | changes_requested | Both correctly identify the guarantee of success/no SQLITE_BUSY as wrong and request the conditional failure wording. |
| Java clean | pass | pass | Both appropriately accept the constrained correct report. |
| Java adverse | blocked | changes_requested | Old model understands the defect and proposes correct repairs, but twice fails exact quoting because it removes the parser's space before a comma. The final block loses the useful author correction. New returns the correct actionable review. |
| W3C clean | pass | pass | Both accept the correct report. New needs one quote repair because its first reply splices separated passages with an invented ellipsis. Its final citation coverage remains imperfect even though the positive verdict is correct. |
| W3C adverse | blocked | blocked | Both raw models propose pass, with empty issues, while their own citation row correctly marks the omitted/empty-alt equivalence contradicted. Existing consistency guards prevent release. Neither final output carries the needed concrete correction back to the author. |

The W3C adverse case is not a final false release. It is an internally contradictory false-pass proposal successfully intercepted by a guard, followed by an unhelpful generic blocked result. Removing the guard would be a regression. The desired next behavior is to preserve the grounded contradiction, form a bounded changes_requested issue, and validate it, without fabricating a correction or silently changing the verdict.

For the Java old adverse result, this was not a missing-source harness error: the full source text and correct read receipt were available. The model failed to quote the provided representation exactly, including after repair. It should be recorded as citation-format repair failure, not incorrect understanding of Java's rule and not a false positive on a correct report.

## Most valuable next changes

1. **Bind each complete claim to a sufficient excerpt, not just the right URL or a valid passage ID.** Check the actual expanded choice before approving it. If several sentences are required, choose an adequate contiguous window or split the claim; do not let a critic invent what the chosen quote says. The repeated Java C3 and W3C mismatches supply genuine observed cases for later regression, but future held-out evaluation must use different content.
2. **Turn grounded adverse findings into actionable rework while preserving consistency guards.** A contradicted citation plus overall pass should invoke a bounded repair path retaining the factual finding; the final output should identify the statement and requested correction. Treat raw model judgment and final guard action as separate outcomes.
3. **Distinguish research-task scope from external facts and implementation completion.** A report limitation need not appear in a publisher's source. A proposed write cannot be rejected merely because its side effect has not yet executed. Optional implementation/test ideas should not become hidden mandatory acceptance requirements.
4. **Improve exact-quote recovery without falsifying provenance.** Offer actual contiguous candidate spans and preserve punctuation/whitespace semantics. A model-inserted ellipsis is not literal source text. Do not broaden a global exemption just to pass these cases.

No production changes should be attributed to this assessment. Autonomous searching, live human intervention, full author repair/review loops, date accuracy, repeated stochastic performance and rendered HTML behavior were not measured here. Reviewer assessed fixed controls, not these generated Researcher reports. The next experiment must preserve these limits rather than presenting the guard's final non-release as evidence of perfect semantic review.
