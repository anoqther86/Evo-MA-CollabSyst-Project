# Fresh report correction loop (2026-11-19c)

This campaign addresses the Python whole-claim quotation gap, the Java wrong-method attribution false alarm, and a new JavaScript asynchronous lifecycle topic. It evaluates the installed Researcher and Reviewer on actual generated reports. It is not a full code-application, autonomous search, export or submit workflow.

## Public inputs and independent grading

`fixtures/dev_eval/role_b_closed_loop_20261119c/public/cases.json` contains complete official/reference page text with retained provenance. Python and Java reuse exact earlier authenticated page snapshots; their retrieval timestamps are not refreshed. JavaScript uses a freshly fetched complete MDN Promise.allSettled reference snapshot, with the downloaded HTML retained. Script/style content is excluded and whitespace normalized; semantic paragraphs are not selected or omitted.

`private_eval/rubric.json` and `private_eval/freeze.json` are created before any paid calls. The rubric evaluates each full claim against its own attached quote, source truth separately, criterion completeness, reviewer false release/interception, bounded actionable rework, critic scope, and changed-artifact lineage. It is never sent to a model or mounted in its worker. A valid final pass is provisional until independently checked against the frozen rubric.

## Predeclared intervention and phases

Python and Java receive ordinary fresh generation. A valid initial pass is recorded as pass-first; defects are never invented to force a correction demonstration.

Only JavaScript has a **predeclared simulated human amendment**, after initial generation and before the first review. The original request covers independent task outcomes, input ordering and status/value/reason. The amendment adds the distinction between empty-iterable already-fulfilled state and nonempty already-settled inputs still fulfilling asynchronously. The controller applies this through `apply_human_update` to both agents' current task and context. The experiment does not represent this scripted event as a real newly received user message.

1. Actual Researcher writes the first report or produces a clearly rejected diagnostic draft.
2. The controller materializes exactly those bytes and passes a successful read of the bound version 1 to actual Reviewer.
3. Unless it passed first, the controller sends the complete actual Reviewer reply and the exact earlier report to actual Researcher. It never replaces feedback with a gold correction.
4. Actual revised bytes replace the same logical `workspace/research.md`, with immutable version 1 and version 2 snapshots. A fresh read of version 2 goes to a fresh Reviewer context. No old verdict or review resume state is reused.

The report identity is `research-brief`; its version and SHA-256 bind every handoff. A complete correction loop requires an initial actionable `changes_requested`, actual changed bytes, an accepted revised write, a fresh valid final pass, and independent confirmation. A blocked verdict, unchanged bytes, rejected draft, exhausted budget, or source/transport problem is reported separately.

## Calls, isolation and immutable evidence

This new user-authorized round has one fixed new ledger root per topic and at most **10 actual official-provider HTTP attempts per topic**, including failures and critics. Normal allocation is 2 calls each for generation, initial review, revision and final review. Two additional calls may be used by generation or revision, with future phases reserved in the same atomic ledger lock. No old campaign is resumed and no ledger is reset.

Predeclared optional discrimination check: after the main phases, Python and Java may each use exactly a two-call cap to review an exact archived actual report, only when at least two topic attempts remain. Python's original defective report and Java's adequate report have frozen byte hashes and a separate private regression rubric. These are explicitly historical inputs, never substituted for fresh generation, never silently repaired, and never counted as a new correction loop. JavaScript has no extra historical phase. Insufficient quota produces a labelled skip.

The host reuses the already inspected credential and transport implementation. The worker has no credentials, host home, network, repository, evaluator rubric or other topic ledger. Its installed agent image, input, worker, runner, controller and source pack hashes are pinned. Each model request, result, actual byte snapshot, receipt, feedback and outcome is archived under the new namespace.

Old 2026-11-19 and 2026-11-19b results, images, source packs and the prior 29-call accounting remain unchanged. Historical results are comparison evidence only and are not fresh-call results.

## Offline verification

`tests/evaluation/test_closed_loop_campaign.py` exercises atomic quota persistence across all four phases, actual mock HTTP 503 charging, reserved future review capacity, same-file revision and fresh reads, exact feedback lineage, both-agent requirement amendments, stale-feedback/tampered-byte rejection, rejected-draft labelling, and exclusion of the private rubric. These are harness tests; they do not themselves establish live agent quality.

## Commands for the authorized operator

After offline tests and final runner inspection, prepare once:

```text
python scripts/local/closed_loop_run.py --prepare
```

Build and hash the new candidate image, then give the existing encrypted-key wrapper a host command equivalent to:

```text
python scripts/local/closed_loop_run.py --images <new candidate image manifest.json>
```

The manifest has exactly `candidate_path` and `candidate_sha256`. Only the new runner owns the fixed `role-b-closed-loop-20261119c` run root. After completion or a stopped run, collect once with `collect_closed_loop_results.py`; independently grade actual source/report/reviewer outputs before stating success.

## 给队友的简要说明

本轮先做离线修复，再用新预算测试“生成报告→实际审阅→依据反馈改写原文件→重新审阅”。Python/Java 如果第一次已经正确通过，不会人为植入错误。JavaScript 另有预先声明的模拟用户追加需求，用于检查两类 agent 能否同步处理新要求。每题最多 10 次真实 HTTP 调用，失败和内部 critic 也算；旧结果不改、不混算。只有修改后报告确实正确且复审通过，才算修复闭环。当前未 push。
