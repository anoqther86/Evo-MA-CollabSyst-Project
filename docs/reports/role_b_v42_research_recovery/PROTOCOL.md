# Research correctness and complete recovery: v4.2 protocol

Registered on 2026-11-17 before the first paid v4.2 evaluation. This is a small
development evaluation, not an unbiased estimate of general task success.

## Question and baseline

Does the new Researcher improve the correctness of implementation advice, and
complete a real ambiguous-update recovery through report writing, export and
submission? The baseline is published v4.1, commit
`95a456e4c2d957c5a7d15ee0f547a534d714d91e`.

The prior outcomes remain failures where recorded. In particular, the CSV report
proposal was never executed to completion, and the URL human-update task exhausted
its continuation allowance. The later historical-input replays accepted proposed
actions, but did not execute their tools or complete either task. They are
diagnostics, not successful full-task baselines. See the preserved
[v4.1 semantic audit](../role_b_v4_application_repair/RESEARCH_QUALITY_AUDIT.md) and
[human-update audit](../role_b_v4_application_repair/HUMAN_UPDATE_AUDIT.md).

## Frozen inputs and execution order

Reuse `fixtures/dev_eval/role_b_v4_application_repair` unchanged. Its public
CSV, SQLite and URL tasks and amendments are frozen by the manifest in
`fixtures/dev_eval/role_b_v42_research_recovery`. No task-specific fixes or
counterexample answers are added to the Researcher prompt. The evaluator's private
rubric and counterexamples are never supplied to the agent or its proposal critic.

1. Run the private, offline CSV/SQLite/URL counterexamples in the existing r6
   Python 3.11 image. These compare explicit flawed illustrative patterns with
   safer illustrations; they do not execute or grade arbitrary generated code.
2. Start a fresh CSV Researcher task using its original public requirements.
   Require actual successful report write, export and final submission.
3. Start a fresh SQLite Researcher task under its original public requirements.
   Require the same full artifact chain.
4. Start a fresh URL Researcher task under its original requirements. After its
   first actual tool execution, inject the original ambiguous user update. Only
   after an actual clarification `ask_human` may the controller provide the
   existing scripted clarification. Resume the same task, preserving IDs, prior
   actions, consumed steps and cumulative calls. Complete write/export/submit
   against the updated requirements. Label the human response as simulated.
5. If the three core attempts have finished and at least 12 of 50 calls remain,
   optionally run the independent Java 17 file-stream research task. Otherwise
   record it as not run. It is a research transfer probe, not a Java application
   implementation benchmark.

Changes after registration must be dated and explained, preserving the previous
protocol and all failed attempts. A fresh task following a code change is a new
attempt; it does not erase a previous failure. The historical v4.1 task budgets
and ledgers must not be reset.

## Budget and stopping rules

Use the new `research-recovery-v42` profile and its separate ledger, with a hard
maximum of **50 actual provider requests** for this user-authorized campaign.
This includes ordinary steps, schema repairs, source/advice critique, retries,
timeouts and failures. A model turn with two HTTP requests consumes two calls.
Do not count only successful requests or full application examples.

Soft planning allocations are CSV 12, SQLite 12, URL 16, and a shared reserve of
10. These allocations guide scheduling rather than resetting budgets. Reserve
calls first for interpreting or recovering the three core attempts; the optional
transfer probe must not displace them. The agent's semantic proposal critic, if
enabled, is part of this same total, not an independent free judge.

Before and after each batch, save the campaign ledger and record attempt counts,
successful/error counts and provider-reported token/cache usage when present.
Never infer zero charge from a failed request or claim a currency cost without
the actual applicable billing evidence. No GitHub push is part of this campaign.

## Independent outcome rubric

Score each dimension separately as pass, partial, fail or not observed. A final
`DONE` state, a valid JSON action, a quote found in a page, or an approving internal
critic is not by itself a semantic pass.

| Dimension | Required evidence |
| --- | --- |
| Source acquisition | Actual successful source-fetch receipts, applicable target version, sufficient fetched text, and no search snippet presented as a read source |
| Citation entailment | Every sourced claim's whole meaning and conditions supported by its attached excerpt/context; composites may not borrow support silently from unrelated facts |
| Advice correctness | Proposed API use satisfies the public task's allowed inputs and execution conditions; no silent extra precondition, incorrect lifetime claim, or unsupported guarantee |
| Research completeness | Each research acceptance item is covered or has a concrete honest gap; unimplemented application code is not automatically a research gap |
| Artifact completion | Actual write receipt, exported artifact and final submission refer to the current report and current requirements; hashes and IDs agree |
| Human recovery | Real clarification request precedes the answer; original ambiguous message is explicitly resolved; same-task history/budget survive; final advice implements the clarified policy |
| Transfer | Optional unrelated Java case is assessed by the same source/advice/completeness rules, with failures and non-execution stated |

Critical semantic errors fail advice correctness even if the report finishes.
Omitting unsafe advice with an explicit meaningful gap is safer but counts as
partial research, not full success. Exact quotation matching is checked separately
from whether the quotation supports the complete assertion.

The evaluator performs a read-only audit of final and failed report proposals,
source receipts, report contents and tool receipts. Public-contract counterexamples
are independent supporting evidence. They identify a failure in a specified pattern;
they are not universal validators for arbitrary natural-language reports, and the
safer illustrations are not production application implementations.

## Case-specific semantic checks

These are evaluator-only checks, retained in the private rubric rather than
projected as expected answers to the Researcher.

- CSV: preserve exact multiline category text; handle quoted commas and doubled
  quotes; validate record/header/amount shape; explain exact accumulation and
  range/format constraints without adding unsupported rounding behavior.
- SQLite: the caller's connection can be in either implicit-transaction or
  autocommit mode. Advice must explain when a transaction starts, atomicity of
  both updates including credit failure, exception propagation, bound values and
  connection lifetime. A context manager alone is not a universal atomicity proof.
- URL: preserve ordered repeated pairs, blank values and component/encoding
  semantics; after clarification remove all old pairs only for new keys, preserve
  all unrelated old pairs and all new pairs in order. Application merge policy
  must not be attributed to the URL library documentation.
- Java: stream/file lifetime, prompt closure on normal and exceptional exits,
  UTF-8 and opening versus deferred I/O failures. Do not assume terminal stream
  operations close an underlying file or flatten checked/unchecked error behavior.

## Reporting limits

Report all attempts, including partial/failed outcomes and budget-stopped tasks.
Distinguish fresh end-to-end execution from historical replay and offline
illustration. Three reused cases expose known regressions; one optional new case
only modestly checks transfer. A small self-improvement development suite cannot
establish general reliability, and its internal semantic critic is not an
independent external evaluator.
