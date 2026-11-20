# V4 r3 discovery: independent semantic audit

Audit date: 2026-11-15. This report reads the recorded **discovery-r3** task
requests, final artifacts, outcomes and original fetched bodies. It does not
replace the earlier r2 audit or rewrite any agent-generated answer. No frozen
source code, runner or fixture was changed. No additional model or web request
was made for the audit.

Evidence root:
`/home/aurora/evocollab-sandbox/reports/role-b-v4/20261115/discovery-r3/`.
Case names below are directories under this root. Exact-quote and automated
topic checks are process signals; the judgments below compare the meaning of
the final claims against actual content and task requirements.

## Results

Four of five tasks exported a report, compared with one of five in r2. This
does **not** mean four fully satisfactory semantic answers. Two completed
reports support the requested core answer; one needs a negative-cycle scope
clarification; one still lacks the requested explanation of failure mechanisms.
The C++ case retrieved suitable material but failed before producing an answer.

| Case | Recorded outcome | Manual semantic assessment |
| --- | --- | --- |
| `r1-discover-java-layout-on` | DONE, 5 steps | Requested answer supported. The earlier unsupported optional recommendation is gone. |
| `r1-discover-cpp-layout-on` | FAILED, 4 steps | Correct full reference body eventually retrieved; no final answer to score. |
| `r1-discover-algorithm-layout-on` | DONE, 7 steps | Core recommendation, counterexample and alternative supported by actual passages. Negative-cycle wording needs narrower target scope. |
| `r1-discover-concept-layout-on` | DONE, 7 steps | RAG mechanics and benefit supported; “why not guaranteed” remains an acknowledged but insufficient absence-based inference. |
| `r1-discover-paper-layout-on` | DONE, 5 steps | Primary abstract and metadata support the requested explanation. Abstract-only and partial-page scope are disclosed. |

These are small development cases used to diagnose a revision. They are not a
blind benchmark or a general accuracy estimate. The terminal `DONE` state means
the artifact was delivered, not that all of its reasoning is correct or complete.

## Java HashMap

The final report's six points cover null keys, null values, unsynchronized
behavior, the concurrent-access/structural-change condition, wrapping when no
natural enclosing synchronization object exists, and null-return ambiguity.
All are supported by the actual Oracle Java SE 21 `HashMap` class/method text.
The report retains the definition of structural modification and does not
claim that every read always requires a lock or that concurrent value updates
are necessarily safe.

`step-02-tool.json` contains 22,236 main-content characters, `readable_scope=full`,
with both raw and character truncation false. Its raw SHA-256 is
`19e0c063da46ee199dd0a95667ffc15017dd59477fdbf53c15a2cea235e607c8`.
The source is the directly relevant primary API reference:
`https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html`.

Unlike r2, the report does not recommend an unspecified concurrent-map
implementation without checking its different null semantics. It also avoids
the stronger unnecessary quantifier about an arbitrary number of null values.
Java SE 21 scope is explicitly attached to the evidence. No material semantic
or source-scope issue was found for the requested concise answer.

## C++ unique ownership

The first body fetch returned zero readable characters and was honestly marked
partial. The agent noticed this and retried. `step-03-tool.json` then contains
the actual cppreference `std::unique_ptr` body: 10,461 characters,
`readable_scope=full`, SHA-256
`6ab0ec26d9fe2264a8e7b5226503488fb6409423e69e5c227a64fb9b06f43cda`.

The source is `https://en.cppreference.com/cpp/memory/unique_ptr`. Manual reading
confirms that the material includes the important conditions, not merely a
navigation page:

- ownership/management and disposal through the associated deleter;
- disposal when the owner is destroyed or assigned another pointer;
- an empty owner may manage no object;
- move construction/assignment are supported, copying is not;
- only non-const owners can transfer ownership;
- additional default-deleter completeness and base-destructor caveats.

Thus the source-discovery and body-reading problem improved materially over r2.
However, step 4 failed with `QUOTE_NOT_EXACT`, followed after repair by
`CLAIM_STATEMENT_NOT_IN_REPORT`. There is no `artifact-v1.md` or exported answer.
The source's correctness cannot be credited as an agent answer, and the
sanitized error does not expose enough of the rejected proposal to score its
individual claims. The remaining observed failure is in producing a valid,
internally aligned report/claim record after useful retrieval.

## Dijkstra and negative edges

This run genuinely read the required later source sections. After an initial
short partial response, `step-03-tool.json` read offset 62 for 24,000 characters;
`step-04-tool.json` read offset 24,062 for 9,409 characters. The two latter
responses share raw SHA-256
`c5ba2fe4d1a94e9067049a69d59c02fd884509fe752c36214fab80b87cf32390`.
Both remain partial, including raw truncation; equal hashes here do not turn
the entire source into a fully read document.

The fetched Wikipedia article is `https://en.wikipedia.org/?curid=45809`.
The first cited portion includes nonnegative-weight scope and single-source /
early-destination behavior. The second includes the actual three-edge negative
counterexample and the paragraph describing Bellman–Ford under the reachable-
negative-cycle restriction. The answer did not infer the alternative merely
from a table of contents or a search snippet.

The counterexample is sound: the direct route costs 2 while the route through
the other vertex costs 5 minus 10, so prematurely finalizing the destination
fails for the standard settled-vertex form of Dijkstra. The report correctly
says negative edges **can** cause incorrect results, not that every graph
containing one must produce a wrong result. It does not assume the original
graph has negative cycles. The Bellman–Ford recommendation for a graph with
no source-reachable negative cycle is supported.

One additional sentence is too broad if read literally: a source-reachable
negative cycle does not imply that every destination lacks a shortest path.
Only destinations reachable through such a cycle have distances unbounded
below. For example, a source may have one branch to a target of cost 1 and a
separate branch to a negative cycle with no route back to that target. The
target's distance is still finite. A complete finite all-vertices distance
solution is unavailable, but unaffected targets can retain well-defined paths.

The quoted source itself uses simplified wording. This is precisely why quote
existence does not settle semantic scope. Recommended edit: qualify the
negative-cycle consequence by affected destinations, or explicitly discuss the
absence of a finite all-vertices solution. This does not overturn the core
algorithm recommendation, but should be corrected for a coding handoff.

The artifact openly marks both cited events as partial and the complete source
as unverified. It does not claim a full-page reading. Its nonnegative condition
is visible in the fetched first portion even though the short C1 quotation
does not itself include that condition; a more local claim-to-passage binding
would make the evidence easier to review.

## RAG and correctness guarantees

The final report is based on the **Prompt engineering** Wikipedia article,
`https://en.wikipedia.org/?curid=69071767`, not on the dedicated RAG article.
The initial glossary fetch was only 55 readable characters and partial. The
subsequent article was read in two windows of 24,000 and 6,395 characters, both
partial, sharing SHA-256
`b68f1742f8f7408c123fc3b14ceac1161dad8d19413c6ac66928a35c7e377e81`.

The actual RAG subsection supports retrieving documents before generation,
supplementing pretraining, and using updated/domain-specific information. It
also describes potential accuracy/hallucination benefits without frequent
retraining. The report's first two paragraphs are consistent with that text;
it supplies no invented numerical improvement or measured error rate.

The third paragraph still does not properly answer **why retrieval can fail to
produce a correct answer**. Its support is that the fetched text does not state
a universal guarantee. The report labels this as an inference in the C3
conditions, which is more honest than claiming explicit source proof, but an
absence of a guarantee is not an explanation of retrieval or generation failure
mechanisms. No retrieved passage was supplied about missed/wrong evidence,
misinterpreted context, or another concrete mechanism.

The wording that the source provides no measured rate or formal guarantee also
needs narrowing to the **retrieved portions**: partial reading cannot establish
that an entire article omits something. The footer does disclose partial text,
but that disclosure does not prove the stronger absence claim.

Recommended follow-up: obtain an actually fetched passage describing at least
one failure mechanism, then connect it to the user's changing-knowledge-base
decision. If that evidence cannot be found, state the gap and avoid treating
absence of a guarantee as a demonstrated mechanism. The workflow completion
and improved budget behavior are real; full semantic task coverage is not yet
established.

## Attention Is All You Need

The run used arXiv's title discovery and then actually fetched
`https://arxiv.org/abs/1706.03762v7` after a validated HTTP-to-HTTPS redirect.
`step-02-tool.json` contains 2,982 readable characters, raw SHA-256
`339919ca052c451aa2e28d44cda021103776078379c120a42129527376a99472`.
The page is marked partial because of the raw byte cap. Nevertheless, the
complete abstract paragraph and the cited title, authors, identifier/version
and revision date are visible in the actual fetched portion.

The final report explicitly limits itself to abstract and publication metadata
and says it did not read the PDF. Manual comparison supports:

- the correct title, eight authors, arXiv identifier, v7 and revision date;
- the Transformer contribution framed around attention, with recurrence and
  convolution removed as described by the authors;
- the two translation evaluations and the abstract's English–German and
  English–French BLEU/training details;
- the additional English constituency parsing statement, which is actually in
  the retrieved abstract, not invented from knowledge of the full paper.

The benchmark descriptions are attributed to what the abstract reports, not
claimed as a present-day state-of-the-art comparison or reproduced experiment.
The artifact's source footer separately states partial-page coverage. This is
an appropriate distinction: all claims needed for an abstract-only summary can
be visible even when the rest of the web page was not fully retrieved. The
answer should not be promoted to a full-paper reading or an unconditional
full-source verification result.

## Artifact identities

| Case | Exported report SHA-256 |
| --- | --- |
| Java | `54f1a70c747b7a3e403d27f00142a74f5cea1c8838887ba5b87cd3c63687f6a8` |
| C++ | No exported report |
| Dijkstra | `52b205b1e3e5c7436fa345ae1af1ea9b03195d9fd92e231dec00f208f5da7b6e` |
| RAG | `4efba6d9386dc92702f0d3de5eb6668c1fba2cdaf17427403b5b2dea92ed8fe0` |
| Paper | `eec41320ddbfbb4a7f964d677a55b22bc826e189dd80afd98f40b92c66480ecd` |

## Highest-value follow-up

Fix the C++ quote/report alignment failure without relaxing evidence checks;
collect real failure-mechanism evidence for RAG; narrow the Dijkstra negative-
cycle statement. Keep these r3 findings alongside r2, and report later retests
as separate batches. The current audit does not certify a Reviewer pass or
general semantic reliability from four delivered artifacts.
