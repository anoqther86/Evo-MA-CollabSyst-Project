# Role B v4 development protocol

Authorized campaign: official DeepSeek, at most **150 HTTP requests total**,
including validation repairs, failed requests and comparison conditions. The
v4 ledger is separate from the immutable v2/v3 campaigns. No automatic HKUST
fallback. Local development only; no v4 publication is authorized yet.

## Questions frozen before calls

1. Can Researcher discover and fetch relevant Java and C++ documentation from
   a question containing no URL, then write, export and submit grounded claims?
2. Can it research an open algorithm question, and can it change a query after
   an observed empty result? A controlled empty-result case is reported separately
   from naturally occurring search failures.
3. With the same v4 policies and task inputs, does the stable-prefix prompt
   layout improve actual provider input-cache reuse for each role without
   worsening the independent quality checks?

## Cache experiment

Reuse the six public v3 paired development cases and their frozen private
checkers: two Researcher tasks and four Reviewer tasks (two acceptable and two
defective reports). Run v4 layout on and off, two repetitions, with the order
alternating by task and repetition. Changing task identities, budgets and
observations remain present; there is no padding or artificial warming request.
These are known development tasks, not hidden or statistically representative
tests. Both conditions may share provider cache warmed by previous work; the
service does not expose a cache-reset control. Counterbalancing reduces, but
does not remove, order and cache-persistence effects.

Record per HTTP request and per task: input/output tokens, provider cache hit
and miss tokens (unknown stays unknown), repairs, terminal state and independent
grade. Aggregate cache rate is `hit / (hit + miss)`, weighted by input tokens;
output tokens are excluded. Report per-role results and quality as well as
uncached input per successful task. An inconclusive or negative comparison is
retained, not relabeled as improvement.

The user's 2026-11-15 account snapshot (hit 351872, miss 146281, output 46912)
is an account-level historical reference, not a controlled v3 measurement.
Its input-cache hit rate is approximately 70.64%. Prior local ledgers did not
retain provider cache fields, so they cannot reconstruct this comparison.

## Live discovery and recovery

Public no-URL questions cover Java HashMap null keys and synchronization, C++
unique_ptr ownership and transfer, and Dijkstra's algorithm with non-negative
weights, an open conceptual RAG question, and the paper title *Attention Is All
You Need* using an abstract/publication HTML page only. Bodies and answers are not
preloaded. The controller executes real
search.query/search.fetch actions. Search snippets cannot be used as body
evidence; quotes must bind to the actual fetched event and URL. The host checker
tests expected topic terms, domain restrictions where relevant, actual fetches,
artifact completion and provenance. These deterministic checks are supplemented
by reading the produced reports; they do not prove all semantic claims correct.

A separate sixth case forces the first Java search to return a clearly marked empty
result, then invokes the real backend. It must issue a materially different
query (terms, domain constraints or a wider actual result window) and complete
from actual fetched evidence. This comparison was specified before the first
recovery run. This is fault injection, not
a claim that the live backend naturally failed. All raw results, unsuccessful
attempts and truncation remain in the record.

## Recorded development revisions

The first image completed the 24-assignment cache comparison (40 HTTP calls),
but manual reading of its Java pilot found unsupported optional API advice.
Revision 2 expanded assertion auditing and reordered whole receipt fields; its
five-case discovery batch completed only Java, with four preserved failures
(fetch-action validation, exact quotations, accumulated input size, and source
selection). These 69 cumulative calls remain charged to the same campaign.
Revision 3 addresses those observed failures without changing public questions
or host checks. It is evaluated as a new frozen batch, not a replacement for r2.
Its 32 calls reached four exports, but manual audit found incomplete scope and
causal explanations; C++ still failed statement/body matching after quote repair.
Revision 4 carries complete statement data into repair and strengthens generic
query and evidence judgment. It does not change the strict quote/body guards.
All prior 101 calls remain counted. The final cache confirmation therefore uses
one repetition (12 assignments, normally 20 calls); remaining calls prioritize
the failed C++/RAG cases, query recovery and targeted Reviewer checks.

At 116 calls, C++ completed with supported core findings; RAG exposed a concrete
repeat-window loop (offsets 12000 and 24000 repeatedly fetched). Revision 5 adds
a receipt-bound duplicate-window guard, retaining genuine larger raw-download
attempts and failed-request recovery. Before final cache calls, the confirmation
subset is fixed to research-quota, review-retry-bad and review-retry-good, one
repetition: six assignments, normally ten calls. This budget-driven reduction
reserves calls for the actual loop fix, controlled query recovery and artifact
review. Report the small sample; do not pool it with the earlier 24-assignment run.
Revision 5's controlled empty-query recovery completed in seven calls. Its RAG
case found the dedicated article but failed twice on the unchanged 600-character
quote limit. Revision 6 provides specific overlength-field feedback and bounded
actual-source fragments; it does not enlarge the limit or silently rewrite a
quote. At this point 127 calls have been spent; no new question families are added.

The original plan allowed two final repetitions if the shared allowance left
ten calls for targeted recovery/review; the observed 101-call development cost
sets the final confirmation to one balanced-by-case repetition as recorded above.
Report its smaller sample explicitly. Do not pool different prompt revisions
into one causal cache result. Additional artifact review uses exact exported
files, their original acceptance criteria and original fetched receipts; expected
verdicts remain on the host. Missing evidence may correctly produce `blocked`,
not a false claim of a proved contradiction.

## Isolation and reproducibility

Each batch freezes source, scripts, fixtures and its immutable Apptainer image
hash. Private checks stay on the host and never enter worker task inputs.
An image or code change requires a new batch; old failures remain preserved.
Offline regression covers provenance, retries, budgets, stable prefixes and
scope isolation before paid runs. No claims of end-to-end Coordinator/Coder
integration, PDF support, exhaustive web coverage or guaranteed cache hits.
