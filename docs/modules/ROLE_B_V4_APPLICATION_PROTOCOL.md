# Assisted application evaluation, 2026-11-15

This experiment answers whether current Researcher v4 can discover implementation-relevant
information and whether Reviewer r12 can review real runnable code, request concrete repairs,
and re-review a new code version. Codex temporarily acts as Coordinator and Coder. This does
not establish that the repository's native four-agent Dispatcher has been integrated.

## Fixed design before paid calls

- Three Python 3.11 standard-library applications: CSV expense aggregation, atomic SQLite
  account transfers, and bounded asynchronous batch execution with cancellation cleanup.
- Researcher starts from application requirements, without source URLs, preloaded sources,
  or private answers. All search/query/fetch attempts and real bodies are retained.
- Public requirements and public/private executable unittest suites are fixed before research.
  Public tests are smoke tests; the independent private suite is stronger and never given to
  either role. A public test pass is not treated as proof of all functional requirements.
- After reading the actual research output, Codex creates the first implementation and records
  which findings informed which decisions, and which gaps required Codex's own knowledge.
- Each application has a deliberately defective variation: manual comma splitting for CSV,
  committing a debit before a potentially failing credit, or unawaited sibling tasks after
  an asynchronous failure. These are controlled defects, not falsely reported as spontaneous
  Coder mistakes. The exact variant label is host-only and not sent to Reviewer.
- Review correct initial code and controlled defective code. If actual Reviewer issues request
  changes, make a new version addressing those issues and submit it again. If no actionable
  changes are requested, record that failure instead of claiming a feedback loop succeeded.
- Code receives actual artifact IDs, versions and SHA256 values. Reads and test results are
  tied to the current bytes. Code remains `text/x-python`, never relabeled to waive testing.
- `code.test` executes a fixed public unittest suite in the local Apptainer image with network
  disabled and model credential environment removed. Arbitrary model-selected commands,
  private paths and test contents are not executed. Private tests run only in host evaluation.
- The real source receipts are handed to Reviewer with the Researcher report as fallible
  context. Reviewer may request further sources. Old-version test results cannot verify a
  revised hash. Source limitations remain explicit.

## Costs and frozen behavior

Use official DeepSeek only, the new `application-v4` profile and a separate 48-HTTP-attempt
cap shared by both roles, all cases, failures and internal repairs. This is a conservative
local cap for the newly authorized application tests; old campaign ledgers are not reset
or consumed. No HKUST fallback. No push is authorized.

The image contains the existing Researcher v4 and Reviewer r12 behavior unchanged, with the
new campaign accounting boundary. Before each run save code/specification/image hashes and
verify them afterward. The host application harness is separate from role implementation.
Any harness fix after testing begins requires retaining the old run and recording a new
freeze. Preserve all nonpassing, blocked, budget-limited and malformed outputs.

## Interpretation

Report source usefulness using concrete source-to-code decisions, not only keyword matches.
Report Reviewer verdicts against independently executed code tests and manual issue audit.
Distinguish semantic defect detection from merely restating a visible failed test. Report
correct-code false rejection, defective-code false acceptance, and uncompleted reviews.
Only an actual actionable review followed by a changed hash, passing independent tests and
a passing new review counts as a completed repair loop.

These three developer-authored tasks and controlled bugs are a development demonstration,
not a hidden benchmark or a causal estimate of Researcher's benefit. There is no no-research
Coder control, and Codex supplies coding knowledge. Natural internet discovery can fail;
no hand-authored research result is substituted for a missing model report.
