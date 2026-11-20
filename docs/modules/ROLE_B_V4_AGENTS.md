# Role B v4 agent behavior and prompt layout

v4 is opt-in. `ResearcherAgentV4(cache_layout=True)` and
`ReviewerAgentV4(cache_layout=True)` are exported from their existing packages.
The boolean is trusted worker configuration; task JSON, messages, sources and
resume state cannot select it. `False` runs the same v4 policy and guards with
the aggregate layout for controlled comparisons. Existing v1/v2/v3 code is unchanged.

Current implementation revisions are `researcher-v4-adaptive-cache6` and
`reviewer-v4-prefix-cache4`. Revision 2 added a whole-report audit of factual advice,
extra API recommendations and inference premises after the first live development
report contained optional advice outside its declared evidence claims. Required
facts and conditions take priority within the unchanged six-claim limit; optional
unsupported advice should be removed. Reviewer independently checks such advice
and constraints rather than treating one supported citation per URL as full
coverage. These are semantic instructions, not a new mechanical completeness
proof; live targeted review tests remain necessary.

Revision 3 adds specific safe diagnostics for unseen/invalid fetch targets and
bounded fetch sizes/windows. Its per-step repair channel retains the unchanged
two-model-call engine while replacing the old 240-character repair excerpt with
a complete bounded message (at most 12 KiB). All malformed claim-source bindings
are diagnosed together; exact candidate fragments come only from the same actual
URL/event body. Fragments are partial untrusted user data, not semantic proof or
automatic quote corrections. A corrected proposal still passes the original v3
strict guards. Logs keep static codes, indices and counts, never fragments or
report text. Repair channels do not persist on a reused agent instance.

Revision 3 also explicitly covers vague/hedged optional recommendations, which
still need evidence. Receipt-derived source UTF-8 byte totals help the model judge
whether more long pages are useful; they do not estimate remaining provider tokens
or override fixed context limits. Bounded `offset`/`max_chars` fetch windows retain
their actual partial-source status and need relevant qualifications.

Revision 4 checks all proposed statements against the report in the same batch
as quote/URL/event issues, using exactly the existing whitespace-only matching
rule. The one repair message includes every complete prior statement and whether
it already matched the body. Those strings are explicitly prior model data, not
verified facts. The model must reuse identical final sentences in its body and
claim records and preserve already-correct text during a quote-only repair. No
text is automatically rewritten. Complete statements take priority over optional
candidate fragment length within the unchanged 12 KiB repair-message limit, and
the two-call engine remains unchanged. A new mismatch in the second response still
fails; there is no hidden third attempt.

Revision 4's search guidance starts with a short canonical topic/API/title query,
then targets unresolved aspects. Why/failure-mechanism questions require actual
causal evidence; absence of a guarantee cannot replace that evidence via an
inference label. Negative generalizations must retain affected objects and source
conditions. Reviewer independently checks the same distinctions. These instructions
do not hardcode any particular Java, C++, graph algorithm or RAG task, and their
semantic effect still needs live evaluation rather than prompt-string assertions.
Fetch guidance distinguishes `max_bytes` (raw HTML download bytes, normally the
tool default or 262144) from `max_chars`/`offset` (readable text windows). Shrinking
the raw download to control prompt length can otherwise fetch only a page header.

Revision 5 adds one targeted guard after an observed loop: the same successfully
fetched URL/offset/max_chars window cannot be fetched repeatedly, including returning
to an earlier window. Redirect aliases and visible source IDs cannot bypass it.
Actual new windows, a proven larger raw download limit, first link discovery and
retries after failed attempts remain available. Only real matching receipts count;
older receipts without explicit window metadata do not invent window history.
The bounded repair message reports already-read windows and explains that a null
next offset with raw truncation requires a larger allowed raw download or a different
source, not a backward loop. It preserves all evidence, original prompts/layout,
strict provenance checks, and the same two-call repair limit.

Revision 6 routes overlength quote/statement/limitations schema errors through the
same bounded repair channel, with actual character counts and unchanged maximums
(600/600/300). When the source URL and event bind to an actual fetched body, it can
offer a short exact fragment and suggest a 100-250 character quote that preserves
needed conditions. Wrong URL/event bindings receive no fragment. No field is
automatically shortened, complete prior statements remain model data, and the
second response must still pass the original schema and exact provenance guards.

## Researcher discovery

Researcher can start from a question, concept, coding task or paper title without
a supplied URL. The v4 policy asks it to select query terms, inspect the actual
backend/coverage and candidate relevance, fetch real bodies, and adjust terms,
language, version, disambiguation or source family after an unproductive result.
Programming-source guidance includes Oracle/OpenJDK Java docs, C++ reference and
compiler/library documentation, Python, and relevant other project documentation.
The actual available search coverage is determined by the injected tool, not by
the policy claiming unlimited access. See the v4 search tool documentation.

`search_state(context)` derives its history only from well-formed search receipts
with matching request IDs, compatible status and actual evidence event IDs. It
distinguishes candidates, empty results and backend errors, retains the latest
12 query summaries, and explicitly infers neither relevance nor sufficient coverage.
The complete original observations remain in the prompt. Resume-state search
plans are fallible planning notes and never replace receipts.

The role guard rejects an unchanged query after an empty result and after two
failed attempts. One retry for a transient failure is allowed. Comparison ignores
case and repeated whitespace. Changing the domain filter or increasing an actual
recorded result limit counts as a real retrieval adjustment. The ordinary shared
two-model-call repair limit applies; no additional model call is hidden in this
policy. Failures of every backend are distinct from a successful empty search.

The policy calls for inspecting semantic relevance, freshness and API versions,
following real returned documentation links when available, and using independent
sources when necessary for coverage or conflicts. Three distinct unproductive
queries trigger a strategy reassessment instruction, not a claim of impossibility
or a forced low-quality report. The model still judges relevance and stopping;
these semantic abilities require separate live evaluation.

## Evidence and review guarantees retained from v3

Researcher inherits v3's exact-source/event/quote claims, compact evidence appendix,
current mutable-file hash checks, actual successful write/export requirements, and
bounded quote-repair behavior. It does not manufacture sources or artifact receipts.
The file execution summary is still derived from real validated writes/exports.

Reviewer inherits v3's complete-current-artifact checks, independent fetched-source
comparisons, citation and criterion validation, exact-version binding and bounded
two-call repairs. Prefix reuse never authorizes an earlier verdict for a new report.
Changed or missing sources remain visible and cannot bypass the ordinary guards.

## Prefix layout and what it does not claim

The provider already supplies a fixed JSON schema prefix. v4's shared
`PrefixLayoutModel` keeps the role's static policy stable, then sends the tool
catalogue, stable task fields, memories/messages and complete observations in order.
Each observation occupies its own message so a new receipt extends the unchanged
prefix. Current task/run/scope bindings, phase, budget and resume state come later.
An independent final system message contains only the receipt-derived operational
projection; source bodies and model-authored search plans remain user data.
Repair feedback stays last. Both layouts contain the same original envelope fields
and the same derived operational information; ordering and labels differ.

Revision 2 also puts body text and stable URL fields earlier **inside each complete
fetch/read receipt JSON object**, before retrieval timestamps and request metadata.
Every field remains in that one receipt, and observation/task order is unchanged.
This preserves more of a same-body prefix across repeated retrievals without
splitting source bindings, creating hash joins, or hiding conflicts and partial
reads. Different task wording still precedes the bodies, so this change does not
promise cross-question body reuse. Lossless reconstruction tests cover metadata,
scope, failure/partial status, current artifact versions and changes to evidence.

The adapter is local to each step, copies its inputs and delegates exactly once per
model request. It stores no responses or cross-task evidence, performs no padding
or warm-up calls, and removes no evidence. A changed observation changes the prefix
at its actual position. Null/empty execution state and empty memories are explicit.
Authorization remains in the original role checks and controller.

This makes automatic provider prefix caching more likely for repeated static
material and successive steps. Unit tests measure losslessness and shared-prefix
structure, **not actual provider cache hits or quality improvement**. Record real
hit/miss tokens and task outcomes from matched cache-on/cache-off experiments;
request order, previous provider cache occupancy and network timing remain possible
confounders. Baseline dashboard totals from earlier versions are not v4 results.

## Offline verification

The v4 tests cover lossless reconstruction, changing evidence, append-only receipts,
isolated reused instances, scope rejection, missing evidence, genuine write guards,
reformulation and transient retries, layout controls and the two-call repair cap.
They use deterministic model doubles and synthetic source receipts, with no API
spending. Run all `tests/agents` against the current source tree; when using an
older dependency image, set `PYTHONPATH=/repo/src` so its installed v3 package does
not mask the mounted v4 code. End-to-end and real provider results belong in the
experiment report maintained by the evaluation runner.
