# V4 r2 discovery: independent semantic audit

Audit date: 2026-11-15. This report audits the **discovery-r2** development
batch, not subsequent repair/retest batches. The auditor read the exported
answer, task acceptance conditions, original `step-*-tool.json` receipts and
their fetched text. No source code, fixtures or experiment runner was changed;
no model request or additional web request was made for this audit.

Raw evidence directory:
`/home/aurora/evocollab-sandbox/reports/role-b-v4/20261115/discovery-r2/`.
Each row below identifies the case directory under this root. Automated
`independent.success` checks and exact-quote validators were treated as process
evidence, **not** proof that an answer follows from a source.

## Overall finding

Only **one of five cases produced a final report** in this batch. Its requested
core findings are supported by the retrieved Java documentation, with a small
evidence gap in optional advice. The other four cases failed before producing
an exported answer. They cannot be counted as semantically correct answers or
silently omitted from the denominator.

| Case directory | Recorded terminal state | Semantic result |
| --- | --- | --- |
| `r1-discover-java-layout-on` | `DONE`, 5 steps | Core answer supported; optional concurrent-map recommendation needs qualification/source support. |
| `r1-discover-cpp-layout-on` | `FAILED`, 2 steps | No fetched body or report. Semantic answer quality unassessable. |
| `r1-discover-algorithm-layout-on` | `FAILED`, 3 steps | Relevant but partial body fetched; quote validation failed twice. No final answer. |
| `r1-discover-concept-layout-on` | `BUDGET_EXCEEDED`, 8 steps | Query refinement eventually found relevant RAG content; cumulative input size prevented the answer step. |
| `r1-discover-paper-layout-on` | `FAILED`, 3 steps | Only a partial Wikipedia article fetched, not the requested publication abstract/author page; no final answer. |

This is a five-case development diagnostic, not an accuracy estimate or a blind
benchmark. Four missing answers are workflow failures, not proof that every
prospective claim was false. Conversely, fail-closed behavior is not successful
completion of the user's research task.

## Java HashMap: supported core, limited optional advice

Task: determine null-key/value support and synchronization requirements,
preserving the condition involving concurrent access and structural change.

Actual source: Oracle Java SE 21 `HashMap` API page,
`https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html`.
The source was discovered through the labeled documentation-index fallback
and then actually fetched; the index snippet was not used as body evidence.
`step-02-tool.json` contains 23,168 text characters, `truncated=false`, raw
body SHA-256
`19e0c063da46ee199dd0a95667ffc15017dd59477fdbf53c15a2cea235e607c8`.

Final `artifact-v1.md` SHA-256:
`da7a55a1cbb81b6c0bc3c5647cb3f4518f0735c9cbdffdaee95dc8e771591923`.

| Answer point | Manual comparison with fetched text | Judgment |
| --- | --- | --- |
| Null key and null values are permitted. | The class introduction explicitly permits both. The stronger wording about one null key is consistent with the same page's key-mapping/replacement contract; the short registered quote alone does not explain that inference. | Supported; a narrower statement or second supporting passage would improve precision. |
| A null `get` result does not distinguish absence from a null mapping; use `containsKey`. | The method details explain exactly this ambiguity and distinction. | Supported. |
| `HashMap` is not synchronized. | Explicit in the class description. | Supported. |
| Concurrent access with at least one structural modification needs external synchronization. | The report retains both conditions from the source. It does not say that every read always requires locking. | Supported, with the requested condition preserved. |
| Structural change adds/removes mappings; updating the value of an existing key is not such a change. | Matches the class description. The report does not explicitly claim that unsynchronized concurrent value updates are safe. | Supported; future coding advice should avoid that unintended inference. |
| Synchronize on an enclosing object or wrap at creation using `Collections.synchronizedMap`. | Directly supported by the fetched class description. | Supported. |
| Fail-fast behavior must not be used to ensure correctness. | The fetched text explains its best-effort nature and debugging purpose. | Supported in the body, but not registered among C1–C6. |
| Iteration order is not guaranteed. | Explicitly stated in the introduction. | Supported in the body, but not registered among C1–C6. |
| Consider a concurrent-map implementation. | No concurrent-map documentation was fetched. The report names no concrete implementation or null-policy guarantee. | Plausible design suggestion, not an evidence-backed result of this run. Mark it as advice and verify the selected implementation's null/synchronization semantics before coding. |

The version limitation correctly identifies the documentation actually read.
Its generic caveat about other versions is conservative; it should not be
presented as evidence that a specific other version behaves differently.

The source is directly relevant and primary. The six registered core claims
are supported. However, a successful quote registry does not cover every
sentence in the report: the extra fail-fast and ordering facts were checked
manually here, and the concurrent-map suggestion still needs a source or an
explicit inference label. The report is useful, but should not be called
perfectly sourced solely because C1–C6 passed validation.

## C++ ownership: no answer, guard failure retained

Task: research `std::unique_ptr` ownership, destruction, copying and moving.
Only `step-01-tool.json` contains search discovery. It includes the C++ memory
library entry, a related Wikipedia smart-pointer page, and some noisy matches.
A Rust standard-library entry was also admitted because generic ownership/std
terms matched; that is cross-language noise, not evidence for C++ behavior.

The next worker step failed after both initial and repaired proposals with
`ACTION_VALIDATION_FAILED(unlisted,guard_check)`. No `search.fetch` body or
`artifact-v1.md` exists in the outcome. Sanitized worker logs do not expose the
rejected proposed action, so this audit cannot determine whether the root cause
was an unsupported argument, an undiscovered URL, or another guard restriction.
That diagnosis requires the owning implementation/trace, not speculation.

Result: discovery alone is insufficient. There is no final ownership/copy/move
explanation to assess, and no evidence that the complete C++ research workflow
passed. Do not replace this failure with the separate earlier free reachability
probe that could read cppreference.

## Dijkstra: relevant partial retrieval, no exported explanation

Task: establish suitability for nonnegative weights, explain the negative-edge
limitation, and identify an alternative without assuming negative cycles.

The run fetched `https://en.wikipedia.org/?curid=45809`
(`step-02-tool.json`, SHA-256
`c5ba2fe4d1a94e9067049a69d59c02fd884509fe752c36214fab80b87cf32390`).
Its `truncated=true` flag is material. The visible body includes the
nonnegative-weight scope and the algorithm's settlement steps. A table-of-
contents mention of a later negative-edge section is not a substitute for
reading that section or a source on the alternative algorithm.

Step 3 failed twice with `QUOTE_NOT_EXACT(quote,guard_check)`. No artifact was
exported, so neither the negative-edge qualification nor the requested
alternative can be credited as a completed answer. The audit cannot establish
the rejected candidate's semantic truth from a validator error alone. The
guard prevented publication of an unverified quote, while the research task
remained incomplete.

## RAG: useful reformulation, then input-size failure

Task: explain retrieval, a practical benefit for a changing internal knowledge
base, and why retrieval does not guarantee correctness.

The run made four distinct queries and recognized that early sources were too
broad or incomplete. This is real evidence of adaptive search, but not yet of
successful delivery. Actual fetched bodies were:

| Receipt | Source | Text characters | Partial |
| --- | --- | ---: | --- |
| `step-02-tool.json` | AI glossary, `curid=50336055` | 27,861 | Yes |
| `step-04-tool.json` | Prompt engineering, `curid=69071767` | 32,249 | Yes |
| `step-07-tool.json` | Retrieval-augmented generation, `curid=75229858` | 27,246 | Yes |

The final dedicated RAG body, SHA-256
`d2bb59f160fd12f0be41bc58eec057a65a2a01fd04adfc155ab3543c979bd035`,
contains relevant material near its start: retrieving external documents before
answer generation, access to updated/domain-specific information, and the
possibility of misinterpreting context even when retrieved information is
correct. Thus, by the seventh step the run had useful support for the requested
basic explanation. It was not necessary to pretend that missing evidence was
the sole obstacle.

The eighth step was rejected because model input exceeded the local byte cap.
The long earlier bodies remained part of accumulated context. No final report
or qualified partial answer was exported. This case demonstrates a useful
search-revision behavior and an unresolved context-budget failure. A response
must not be credited merely because the agent eventually found the right page.

## Attention paper: source-type mismatch plus quote failure

Task: locate the public abstract or author publication page for the named paper,
identify its architectural contribution and evaluated problem, avoid PDFs, and
make an abstract-only reading limitation explicit.

The run fetched only Wikipedia's article at
`https://en.wikipedia.org/?curid=75477752`, SHA-256
`122e2ea44e82e9ee8613a9e2c68f87c6368fdab1a26d1c7a43f1a066c36575c9`.
The 29,701-character body was marked partial. It identifies the named paper,
authors, Transformer and translation context, but is a secondary encyclopedia
article containing history and later commentary. It is not the requested
abstract or author publication page.

This source-type mismatch matters independently of the final validation error.
An answer based on this article could not honestly claim to be based only on
the paper's abstract. A discovered publication link should instead be followed
and fetched, or the unmet source requirement should be reported explicitly.

The worker then failed with an inexact quote followed by an overlong quote
(`QUOTE_NOT_EXACT`, then `CLAIM_SCHEMA_INVALID(quote,string_too_long)`). No
report was exported. No PDF was fetched, but that constraint alone does not
satisfy the research objective. There is no final limitation statement whose
honesty can be assessed.

## Most useful follow-up checks

1. Reproduce and diagnose the C++ guard failure using its owning action trace;
   do not weaken URL provenance merely to make it pass.
2. Let an agent recover from partial/oversized bodies without retaining every
   irrelevant page in full. Preserve original receipts and traceable excerpts.
3. Test quote-repair behavior on actual fetched passages, including length
   limits, while retaining semantic claim-to-passage review.
4. Require source fit as well as keyword fit: language-specific coding material
   for C++, and publication/abstract material for the paper request. An
   encyclopedia can help discovery without satisfying the final source target.
5. Audit optional advice and unregistered factual sentences, not only the named
   claim list. Preserve failed r2 outcomes when adding later repaired batches.

These are observations from the recorded r2 evidence. No later repair has been
substituted into these results, and no unexported answer is scored as correct.
