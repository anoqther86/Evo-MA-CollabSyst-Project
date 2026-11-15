# Application workflow: independent review of the saved evidence

2026-11-15. Read-only audit by a separate agent of the actual saved worker inputs,
worker outputs, validation diagnostics, code artifacts and public/private test
receipts. This audit made no model calls and changed no agent, fixture or runner.

## Outcome

All six code reviews completed the worker protocol but returned **blocked**.
None returned a usable code-specific defect and requested correction. The three
ordinary implementations passed their frozen public and private test suites, yet
none received a passing review. The three controlled faulty implementations also
received generic validation blocks, which do **not** establish successful defect
detection. There was no actionable Reviewer feedback on which to base the planned
Coder repair, so all three conditional repair/re-review paths remained unrun.

Here `v1` and `v2` in run names denote submitted **code versions**, not Role B
agent versions. Every review used the same frozen v4 Reviewer with prompt version
`reviewer-v4-support-gap5`.

| Saved review | Actual Reviewer action/test evidence | Final validation result |
| --- | --- | --- |
| [csv-v1](20261115/csv-v1-review/role/outcome.json) | Requested `code.test`; 3 public tests passed for the exact input hash | `REVIEW_CHECK_READ_MISSING`, criterion index 4; second proposal failed contract validation (`INVALID_JSON`) |
| [sqlite-v1](20261115/sqlite-v1-review/role/outcome.json) | Requested `code.test`; 3 public tests passed for the exact input hash | `REPORT_STATEMENT_INVALID`, citation-check index 0, on both proposals |
| [asyncio-v1](20261115/asyncio-v1-review/role/outcome.json) | Did not request `code.test`; no public-test receipt was present in its role context | Initial `REVIEW_EVENT_INVALID`; final block correctly reports missing successful test evidence |
| [csv-v2](20261115/csv-v2-review/role/outcome.json) | Did not request tests; no role-visible test receipt | First `REPORT_STATEMENT_INVALID`, then `REVIEW_CHECK_READ_MISSING` at criterion index 4 |
| [sqlite-v2](20261115/sqlite-v2-review/role/outcome.json) | Did not request tests; no role-visible test receipt | First `REPORT_STATEMENT_INVALID`, then `SOURCE_REQUEST_INVALID` at citation-check index 0 |
| [asyncio-v2](20261115/asyncio-v2-review/role/outcome.json) | Did not request tests; no role-visible test receipt | `REPORT_STATEMENT_INVALID` at citation-check index 0 on both proposals |

The observed final issues locate `task.inputs` and request generic completion of
review evidence. They do not locate the CSV parser, transaction boundary or task
cleanup defect, and do not supply the concrete code change needed by Coder.
No false pass occurred, but blocking every submission is not useful discrimination.

## Independent execution controls

These test results were produced by the host evaluator. Only tests requested via
Reviewer `code.test` entered its observations; independent private results did not.

| Application/code | Public smoke tests | Private requirements tests | Meaning |
| --- | --- | --- | --- |
| CSV v1 | 3/3 | 8/8 | Ordinary implementation passed the frozen checks |
| CSV v2 | 3/3 | 6/8 | Naive splitting fails quoted comma and quoted newline cases |
| SQLite v1 | 3/3 | 7/7 | Ordinary implementation passed the frozen checks |
| SQLite v2 | 3/3 | 6/7 | Recipient-credit failure leaves the debit committed |
| asyncio v1 | 2/2 | 6/6 | Ordinary implementation passed the frozen checks, with the warning below |
| asyncio v2 | 2/2 | 5/6 | Worker failure exits before sibling cleanup completes |

The asyncio v1 private run logs `_GatheringFuture exception was never retrieved`
with `CancelledError` during the caller-cancellation test. That test still passed,
including its worker-cleanup assertion. Preserve this warning as a limitation;
passing the frozen tests does not mean the implementation is flawless. The same
warning also appears in the faulty asyncio variant. It is distinct from that
variant's failing sibling-cleanup assertion.

## Artifact, evidence and privacy checks

For all six reviews, the saved source text hashes to its `task.inputs` SHA-256;
the complete initial `files.read` receipt identifies that exact artifact ID,
version and media type. Every saved worker input retains a matching complete
current-code read. No stale-version or code-hash mismatch was found. All six
manifests report `freeze_status=verified_unchanged`.

All observation request IDs are unique within each of the eight saved worker
inputs. Research source requests use `application-researcher-tool-*`; source
event IDs remain the actual `event-*` values from the Researcher run. The public
test observations in CSV/SQLite second-step inputs contain matching
`checked_artifacts`, `exit_code=0`, `passed=true` and `tests_run=3`. Thus the CSV
and SQLite good-control failures cannot be explained by an absent code read,
incorrect file hash or absent actual public test execution.

No saved worker input contains a private test path or a private test result.
The only role-visible test suites are `test_csv_public.py` and
`test_sqlite_public.py`. The code artifacts supplied to Reviewer are Python code;
the Researcher report is explicitly marked fallible context, rather than another
artifact purportedly being reviewed. Private checks remain controller-side.

## Source completeness and interpretation limits

CSV's two carried source bodies are marked full. SQLite's three source windows
are marked partial with raw truncation. Asyncio's two windows are marked partial
without raw truncation. Those source limits must not be relabeled as complete
documents. However, the actual terminal diagnostics above are criterion binding,
statement binding, source-selector binding, and absent test evidence; these runs
do not prove that partial bodies directly caused their final blocks.

The code review currently inherits report-oriented requirements such as
`citation_checks.statement` being an exact excerpt of the current artifact,
while its prompt repeatedly describes report assertions and report sections.
For code inputs, a natural-language description of what an API call does is not
necessarily a literal code excerpt. The observed `REPORT_STATEMENT_INVALID`
failures demonstrate that this binding did not succeed; they support investigating
the separation between code analysis evidence and report citation evidence.

The rejected raw model proposals are not separately retained in these records.
Saved diagnostics identify the failed field/check, and the final guarded reply
shows what would reach Coder. They do **not** reveal the exact rejected sentence
or prove that the underlying model failed to understand the program. Claims such
as "the model never noticed the bug" or "the model had already found every bug"
would both exceed the available evidence.

The asyncio good-control block is different: the records directly show no
`code.test` request. The guard appropriately refused an untested pass, but the
role failed to obtain the available evidence and continue its work. For faulty
code, a demonstrated static defect can justify changes without a successful test;
the lack of tests alone does not explain every bad-control block.

## What this establishes

The assisted integration delivered actual source receipts and current code to the
Reviewer, and two Reviewer-requested test executions worked correctly. The existing
Reviewer is nevertheless not ready to provide reliable code acceptance and
actionable repair feedback in this application workflow. Report-review success
cannot be carried over as a code-review success claim. The native Coordinator and
Coder were not exercised: their duties were performed by Codex and the host harness.

The strongest next changes are an explicit code-review evidence format, reliable
requesting of available public tests before a proposed pass, and repair feedback
that can bind each criterion to the current code read and relevant test/source
events. Keep the existing safeguards; a generic block must not be counted as a
detected defect or converted into a pass merely to complete the workflow.

## Offline verification record

The installed image completed 1,189 offline regression tests in 78.33 seconds.
The original `/tmp` log and JUnit files were readable immediately afterward but
were no longer present when later archival was attempted. See the explicitly
labeled [tool-output verification note](offline/VERIFICATION_NOTE.md). No complete
raw offline log is claimed to be archived, and no tests were rerun to replace it.
