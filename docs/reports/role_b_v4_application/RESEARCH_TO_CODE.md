# Actual research-to-code handoff

Codex acted as Coordinator and Coder. Implementations were written after inspecting the
actual research runs, before reading private test bodies. Private test results remained
outside role inputs. No model-generated research report was replaced with a hand-authored
one when Researcher failed.

| Application | Actual Researcher outcome | Material used by Coder | Coder's independent contribution / gap |
| --- | --- | --- | --- |
| CSV expense aggregation | FAILED, 7 official calls; a complete Python 3.11 csv page was fetched, but no report exported | csv.reader, CSV quoting, newline handling, strict parsing and csv.Error from the actual 18,603-character body | Integer-cents representation, amount grammar, bounds and output formatting were chosen from the application requirements. The attempted decimal documentation was not fetched. Codex manually inspected the failed run's receipts. |
| SQLite account transfer | DONE, 8 calls; a six-fact report exported with explicit partial-source flags | commit/rollback, context manager transaction/lifetime behavior, parameter placeholders and exception handling | Coder combined these facts into an explicit BEGIN plus two updates in one transaction. The report omitted the requested failure-path test ideas and application-specific operation sequence; export success is not full research acceptance. |
| Async batch runner | FAILED, 6 calls; two actual windows of Python 3.11 asyncio tasks documentation, no exported report | gather propagates ordinary exceptions without cancelling siblings; cancellation and wait_for behavior; TaskGroup exception-group semantics | Coder supplied Semaphore use and assembled ordered gathering, whole-batch timeout and explicit cancel/await cleanup. Semaphore documentation was not successfully discovered. Codex manually inspected the failed run's receipts. |

The CSV and asyncio failures both ended after two rejected fetch proposals with
`FETCH_URL_NOT_VISIBLE`. The role attempted a documentation URL that had not been
discovered in its visible receipts. The local provenance rule was not relaxed. Instead
of further query/link recovery or a partial handoff, the role terminated without a report.

All three first implementations passed their public and independent private suites:
CSV 3+8, SQLite 3+7, asyncio 2+6 unittest methods. This is an assisted-code outcome,
not proof that the Researcher independently fulfilled the complete handoff requirements.
No no-research coding control was run, so no causal accuracy or productivity improvement
is claimed.
