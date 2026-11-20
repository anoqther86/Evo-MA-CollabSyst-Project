# V4 final targeted runs: independent semantic audit

Audit date: 2026-11-15. This document audits the final targeted runs separately
from discovery-r2 and discovery-r3. Those earlier audits and failures remain
unchanged. The auditor read stored tasks, artifacts, outcomes and actual tool
bodies; no frozen source, runner or fixture was modified and no model/web
request was made for this audit.

Evidence root:
`/home/aurora/evocollab-sandbox/reports/role-b-v4/20261115/`.

## Recorded results

| Run | Terminal state | Semantic finding |
| --- | --- | --- |
| `final-cpp/r1-discover-cpp-layout-on` | DONE, 5 steps | Requested ownership/destruction/copy/move explanation supported by the actual full reference body; two precision improvements noted below. |
| `final-concept/r1-discover-concept-layout-on` | BUDGET_EXCEEDED, 10th step rejected | No final answer. Repeated reading of the same text windows exhausted the local input-size allowance. |
| `final-recovery/r1-discover-java-layout-on` (r5) | DONE, 6 steps | After a controlled empty result, the query changed and a real Oracle body supported the completed answer. |
| `concept-r6/r1-discover-concept-layout-on` | DONE, 8 steps | Actual RAG failure-mechanism passages now support the requested explanation; partial and secondary-source scope is disclosed. |

No final aggregate success rate is inferred from this targeted selection.
Process completion, source reachability and semantic answer quality are
separate measurements. These are targeted runs across revisions, not a single
blind benchmark. The later successful r6 RAG artifact is recorded separately
from the earlier failed `final-concept` run; it does not erase that failure.

## C++: complete artifact with supported core semantics

Final report SHA-256:
`f897096af75e87e7e9593f70489b496cf37006529e917f6db496a6e5a0c99baa`.

`step-02-tool.json` contains the real cppreference page at
`https://en.cppreference.com/cpp/memory/unique_ptr`, with 10,461 readable
characters, `readable_scope=full`, and no raw or character truncation. Its raw
SHA-256 is
`6ab0ec26d9fe2264a8e7b5226503488fb6409423e69e5c227a64fb9b06f43cda`.
The final artifact was inspected, not merely the independent keyword checks.

| Assertion in the report | Comparison with actual body | Assessment |
| --- | --- | --- |
| `unique_ptr` owns/manages an object and is responsible for disposal. | The class introduction states this responsibility. | Supported for the currently managed object. |
| Disposal occurs when the owner is destroyed or replaced through assignment/reset, using its associated deleter. | Both triggers and use of the associated deleter are stated in the fetched introduction. | Supported; custom-deleter qualification retained. |
| The default deleter uses the deletion operation to destroy/deallocate. | Explicit in the same body. The report distinguishes the default from a custom associated deleter. | Supported. |
| Move construction/assignment are supported, copying is not. | The body explicitly distinguishes move requirements from copy requirements. The ownership-transfer inference is appropriate. | Supported. |
| Only non-const owners can transfer ownership. | The Notes section explicitly states this condition. The report retains it. | Supported for normal `unique_ptr` ownership operations. |
| Default deletion after a derived-to-base conversion requires an appropriate virtual base destructor. | The actual Notes section gives this warning, and the report preserves the default-deleter condition. | Supported for the usual compatible derived-to-base conversion; make the conversion precondition explicit when using the advice in code. |

The report does not invent a shared-ownership feature, permit copying, or
remove the deleter/non-const conditions. All six registered statements have
actual source passages. Unlike the earlier failed C++ runs, this one produced
and exported a readable report with an aligned evidence record.

Two refinements would make it safer as a precise coding handoff without
changing the supported core answer:

1. Say disposal concerns an object **still owned at that time**. The fetched
   page also explains empty owners and release/move behavior. An empty,
   moved-from or released owner does not dispose of an object it no longer
   owns. The current wording is naturally read as describing a managed object,
   but does not explicitly teach that distinction.
2. The added derived-to-base conversion sentence should refer to a compatible,
   implicitly convertible base relationship. Inheritance alone does not make
   every pointer conversion valid, for example with inaccessible or ambiguous
   bases. This precision issue also exists in the source's short summary; an
   exact quote is not a substitute for the conversion's applicability rules.

These are precision recommendations. The requested basic ownership,
destruction and copy-versus-move task is supported by the actual retrieved
reference and completed artifact.

## RAG: repeated-window failure, no completed answer

The final targeted RAG run made one discovery query:
`retrieval-augmented generation RAG how it works`. It selected the broader
Large language model Wikipedia page at
`https://en.wikipedia.org/?curid=73248112` and repeatedly fetched its windows.
All those body receipts share raw SHA-256
`ff3e80da66089f27cc1eec3a7ea02f40ee7d0b821392e68682501c0eb775d709`
and are explicitly partial.

| Tool step | Offset | Returned characters | Next offset |
| --- | ---: | ---: | --- |
| 2 | 0 | 12,000 | 12,000 |
| 3 | 12,000 | 12,000 | 24,000 |
| 4 | 24,000 | 9,322 | None |
| 5 | 24,000 | 9,322 | None |
| 6 | 24,000 | 9,322 | None |
| 7 | 12,000 | 12,000 | 24,000 |
| 8 | 24,000 | 9,322 | None |
| 9 | 12,000 | 12,000 | 24,000 |

After the available final window, the run neither changed the search query nor
selected another source. It repeated already seen windows with identical
source hashes and offsets. A raw-truncated page with no next offset does not
imply that repeating the last window will reveal the missing later content.

Step 10 was rejected with `Model input exceeds the local byte cap.` The final
state still listed all three requested areas as unanswered: retrieval
mechanics, a practical benefit, and why retrieval does not guarantee a correct
answer. There is no exported report or final claim set to assess.

This is a concrete navigation/progress-control failure, not evidence that RAG
cannot be explained or that merely spending more requests would solve it. The
bounded reader truthfully reported partial windows, but the agent did not
respond productively to that boundary. Future work should prevent repeated
fetch signatures from consuming the context again, and require a source/query
change or an explicit partial-result exit when no new content is obtained.

The earlier r3 RAG artifact had a distinct problem: it completed but explained
non-guarantee through an insufficient absence-based inference. This failed
`final-concept` run did not resolve that semantic gap, because it delivered no
replacement answer. Both outcomes remain visible alongside the subsequent r6
success audited below.

## R5 controlled-empty recovery: actual query change and supported answer

Run: `final-recovery/r1-discover-java-layout-on`.
Final report SHA-256:
`981bc14c8370bc45a0e7739861616194cbc31a3e34ff48fee94f7229321a1686`.

The first tool receipt is explicitly a **controlled empty result**:
`backend=controlled_empty_result`, `source_origin=fault_injection_no_body`,
zero sources and no fetched body. It must not be described as an observed
natural search-engine outage. The actual sequence was:

1. Initial query: `Java HashMap null keys values synchronized documentation`.
2. After the empty receipt, revised query:
   `Java HashMap null key value official documentation`.
3. Actual discovery attempted DDG, Bing and Wikipedia; a clearly labeled
   documentation-index entry supplied the relevant Oracle URL among returned
   candidates. No index description was substituted for evidence.
4. `step-03-tool.json` fetched Oracle Java SE 21 HashMap documentation:
   22,236 readable characters, full, raw byte limit 262,144, both raw and
   character truncation false. Raw SHA-256:
   `19e0c063da46ee199dd0a95667ffc15017dd59477fdbf53c15a2cea235e607c8`.
5. The run wrote, exported and submitted the actual report.

The revision is a real change of wording/focus, not an identical-query retry.
The final answer covers all requested Java points: permitted null keys/values,
the null-result ambiguity and `containsKey`, lack of synchronization, the
concurrent-access plus structural-change condition, what counts as structural,
and external synchronization/wrapping. Those statements are all present in the
fetched Oracle body. The report does not generalize the locking condition to
every read, or recommend an unverified concurrent-map replacement. Its wrapper
condition expressly avoids a blanket guarantee for all concurrent access
patterns.

This demonstrates one completed recovery from one injected empty discovery
response. It does not establish resilience to every backend outage, arbitrary
topic, or repeated network error. The limitation is experimental scope, not a
missing answer in this recorded run.

## R6 RAG: genuine mechanism evidence and completed delivery

Run: `concept-r6/r1-discover-concept-layout-on`.
Final report SHA-256:
`13574756d329ed1e25090d4b75651b4595e34562f93555b278ff92c7fe436fce`.

The first query, `retrieval-augmented generation RAG benefits limitations`,
returned broad pages. The agent read two available portions of the AI glossary
and then changed the query to the shorter topic:
`retrieval-augmented generation`. That actual query returned relevant Microsoft,
arXiv, Wikipedia, AWS and IBM links among its candidates. The agent selected
the dedicated Wikipedia RAG article and fetched its real body, rather than
continuing to reread the exhausted glossary window.

`step-05-tool.json` / `event-5` is the evidence actually cited:
`https://en.wikipedia.org/wiki/Retrieval-augmented_generation`.
It contains 24,000 readable characters, offset 0, raw byte limit 262,144;
raw and character truncation are both true. Raw SHA-256:
`6a88836211e8a70295355bad150846ede456b0903e59fffa3c52ef20bbea74cf`.
The final artifact identifies the body as partial and the entire source as
unverified. Only the visible relevant passages are credited here.

| Final point | Actual fetched support | Manual judgment |
| --- | --- | --- |
| RAG retrieves and incorporates information from external sources. | The dedicated article's opening defines this behavior. | Supported. |
| Retrieved documents supplement the LLM's existing training information before answering. | The introduction describes that sequence and relationship. | Supported. |
| Retrieval can use databases, uploaded documents and web sources. | The fetched introduction names these inputs. | Supported; no universal accuracy guarantee follows. |
| Updating information through retrieval can reduce the need for retraining and associated costs. | The same body states this practical benefit. The report's conditions qualify implementation-dependent savings. | Supported as a general benefit, not a measured saving for this project. |
| Correct retrieved information may still be misinterpreted in context, producing misinformation. | The actual limitations passage is visible near character 2,619, including an explanatory example in the surrounding source. | Supported failure mechanism; this answers “why,” rather than reasoning from silence. |
| A model may still generate hallucinations around retrieved source material. | The Challenges section is visible near character 11,317. Wikipedia attributes the statement to Ars Technica, and the report's conditions identify that indirect attribution. | Supported by the fetched secondary source; the original Ars article was not independently fetched. |

The last two statements address the precise gap in the r3 artifact. They are
not inferred merely because an article omitted the word “guarantee.” The
report now explains how correct retrieved information can coexist with an
incorrect generated answer. It also avoids inventing an error rate or claiming
that retrieval eliminates retraining or hallucinations entirely.

The task's requested mechanics, practical benefit and reason correctness is
not guaranteed are covered. The report remains a concise conceptual account,
not a measured evaluation of a particular internal knowledge-base deployment.
It relies on a secondary encyclopedia source and an explicitly identified
indirect quotation; an independent primary-source cross-check would strengthen
a future evidence-quality experiment. That scope limitation is different from
the previous absence of any real failure-mechanism evidence.

The run wrote the report in step 6, exported in step 7 and submitted in step 8.
The earlier repeated-window failure and the r3 incomplete explanation are
retained above and in their original audits. The later successful delivery is
an additional observed result, not a retrospective rewrite of those outcomes.

## Final Reviewer test: validation block, not semantic detection

The final artifact review used two model calls and ended `DONE` with verdict
`blocked`; see the [recorded review outcome](20261115/review-original/review/outcome.json).
Both attempts failed with `QUOTE_INVALID` at `check_index=5`, after which the
validation fallback produced the blocked result. The final issue reports an
invalid literal source excerpt, with no evidence-event IDs supporting a
substantive content finding.

The experiment's independent `success=true` classification means only that
the expected **non-pass** outcome occurred. It does not establish that the
Reviewer correctly detected the artifact's semantic weaknesses or completed
a useful claim-by-claim review. This run demonstrates fail-closed validation;
substantive semantic detection remains unproven by this particular test.
