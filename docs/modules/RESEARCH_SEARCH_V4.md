# Research discovery V4

`ResearchSearchTools()` in `evo_ma.tools.research_search` preserves the
`search.query` / `search.fetch` tool names and source-ID scope. `SearchToolsV4`
is an alias. Earlier search implementations remain unchanged.

## What changed

V4 can discover arbitrary public web pages through DuckDuckGo Lite, then Bing
RSS, then Wikipedia. Each backend is attempted at most once for a given tool
call; empty, low-relevance, failed and challenge responses are recorded. It
does not solve CAPTCHAs or require a paid search key. These public endpoints
have no availability guarantee and may change markup or block requests.

The r3 repair adds arXiv's public Atom title-search API before those backends
**only when the query explicitly asks for a paper/abstract/publication**. It
preserves title words and takes actual `/abs/` identifiers from Atom records;
it does not generate paper IDs. The receipt records the real `ti:"..."`
expression in the attempt and `backend_query`, while keeping the original
user query separately. Structured domain filters do not pollute the title
expression. Atom metadata remains discovery, not evidence: the linked public
abstract page must still be fetched.

An auxiliary documentation index covers Python, Java / OpenJDK, C++ /
cppreference / ISO C++ / Microsoft Learn, JavaScript / MDN, TypeScript, Go and
Rust. Entries are published documentation landing/API pages, not synthesized
URLs or fetched answers. A full web result list without a preferred source
reserves one slot for a matching documentation entry. Other slots still come
from actual discovery. No index match means no invented coverage.

R3 includes specific `unique_ptr`, `shared_ptr` and `weak_ptr` entries taken
from observed cppreference memory-page hrefs. Explicit language/API cues filter
cross-language results: a C++ `std::unique_ptr` question no longer admits the
Rust library merely because both mention ownership. Explicit cross-language
comparisons can still return both languages.

Preferred domains influence ranking, not permission to read the rest of the
web. Domain constraints use exact hostname/subdomain boundaries; for example,
`oracle.com.evil.example` does not match `oracle.com`. Invalid domain syntax
fails before a network request. Ranking removes clearly unrelated results,
prioritizes preferred sources and exact title terms, and then term overlap.
This is a lexical relevance check, not proof of correctness or semantic
coverage. The Researcher must evaluate the fetched content, choose a different
source when it cannot be read, and rewrite queries when coverage is missing.

## Receipts and evidence boundary

`search.query` accepts `query`, `max_results` (1–10), and optional `domains`.
Its receipt contains:

- `query`, `effective_query`, normalized `domains`, `max_results`;
- `sources`, selected `backend`, and per-backend `attempts` with the actual
  executed query, status, result/discard counts, time and truncation flag;
- `fallback_used`, `coverage`, `network_used`, `retrieved_at`, `truncated`;
- `search_status` (`found` or `no_relevant_results`) and `next_action`.

Successful tool execution can honestly have zero sources, including when all
backends fail. This produces `no_relevant_results` with failure attempts, not
a fabricated answer. Parameter errors return `ok=false`. An injected backend
is labeled `injected_discovery`; an index entry is `curated_topic_index`.

Each discovered source carries `backend`, `query`, `source_origin`,
`body_fetched=false`, `fallback_used`, retrieval time, and truncation state.
Search titles, snippets, index descriptions and HTML anchor labels **are not
evidence**. Fetch the source before quoting or supporting claims. Source IDs
resolve only within the same run, caller and scope; IDs for omitted results
are not registered.

`search.fetch` accepts the existing `source_id` / `url` / `max_bytes` fields.
In r3 the default `fetch_research_public` uses the same bounded raw transport
and network safeguards described below. It selects explicit HTML main/article
containers where present, omits explicit navigation, scripts/styles/templates
and cppreference navigation tables, and keeps meaningful headers, side notes
and conditions. Without a recognized main container it retains visible text.
The receipt states `content_extraction`; it never removes sentences according
to which answer is desired. PDF bodies and XML feeds are not accepted as
evidence pages. The raw-response hash, time and final URL remain unchanged by
text extraction.

R3 adds `offset` (default 0) and `max_chars` (default 24,000, range
1,000–24,000). A body is returned in a bounded readable window. Receipts
include `raw_bytes`, `raw_byte_limit`, `raw_truncated`, `upstream_truncated`, `text_truncated`,
`readable_scope`, `available_text_chars`, `full_text_chars`, `offset`,
`returned_chars` and `next_offset`. Raw and text-window truncation are distinct;
any partial upstream flag remains partial even if another flag conflicts.
`full_text_chars` is unknown (`null`) when the raw response was truncated.
`raw_byte_limit` is bound to the validated request's `max_bytes` (default
262,144), never to a fetcher's self-reported limit. This lets progress checks
distinguish a larger raw read from repeating the same exhausted window.

An intentional window, including a later window reaching the last character,
is always marked `truncated=true` / `readable_scope=partial`. The agent may
read the same discovered URL using `next_offset`; each fetch has its own
response hash and may reflect changed content. Offsets beyond available text
fail. Increasing the raw byte cap or selecting another source may be necessary
when the raw response itself is incomplete. These flags must not be suppressed
to make a reviewer pass.

The additional optional `discover_links=true` reads the page HTML in a second
bounded request. Actual anchors become `data.sources`, marked
`source_origin=public_html_link`, with a `discovered_from` URL. They are
registered in the same source scope so the agent can fetch a linked document
without inventing its URL. Topic overlap, main-content location and preferred
domains rank links before the 40-link cap, so early navigation does not crowd
out a relevant deep documentation or publication link.
`link_discovery` states its own retrieval time/hash, truncation, and
`separate_request=true`. A link-discovery failure does not discard a successful
body fetch. The second response may differ from the first: it never changes
the first response's evidence text or hash.

Raw HTML/RSS discovery needs hrefs which the original body parser strips.
The new bounded raw transport therefore applies the same network protections
as `fetch_public`: no auth/cookies/proxies, standard web ports, DNS results all
public, IP-pinned TCP with hostname-verified TLS, and revalidation at every
redirect. It rejects challenges, PDF MIME types, and incomplete discovery
responses. RSS DTD/entity declarations are rejected. No custom headers or
URLs supplied by model text bypass these controls.

## Free live validation, 2026-11-15

The checks below used ordinary HTTP requests and this tool, with no LLM/API
key and no paid model requests. They measure reachability and content
availability, not end-to-end answer quality.

| Query / path | Observed result |
| --- | --- |
| `java arraylist` through DDG Lite | Real Oracle Java API and W3Schools links returned. DDG HTML endpoint separately returned HTTP 202 challenge and was not bypassed. |
| `C++ vector iterator invalidation` through DDG Lite | Real Stack Overflow / GeeksforGeeks technical links returned. |
| `retrieval augmented generation` through DDG Lite | Wikipedia, AWS, GeeksforGeeks links returned. The word “challenge” in a result did not constitute a CAPTCHA. |
| `Attention Is All You Need paper` | DDG Lite initially returned arXiv abstract and Google Research URLs. A later challenge was honestly recorded; Bing fallback returned those sources. arXiv abstract body: 4,912 text characters, not truncated. PDF result omitted. |
| `Java HashMap null key thread safety` | General discovery returned related community pages; Stack Overflow body fetch was rejected. Domain-restricted discovery plus the labeled index supplied Oracle HashMap docs. Oracle Java SE 21 HashMap body: 23,168 text characters, not truncated; null/synchronization terms appear near the start. |
| `C++ unique_ptr ownership move`, constrained to cppreference / Microsoft Learn | DDG challenge followed by Bing returning a real cppreference URL. The final `https://en.cppreference.com/cpp/memory/unique_ptr` body had 14,215 text characters, not truncated, including ownership/move content. |
| `Dijkstra non negative weights negative edges` | DDG discovery and a GeeksforGeeks body fetch succeeded: 5,884 text characters, not truncated. Another phrasing fell through DDG challenge and irrelevant Bing RSS results to real Wikipedia results. |

Bing's HTTP 200 responses were sometimes entirely unrelated (e.g. hotel/news
results for coding queries). The implementation drops such results instead
of treating HTTP success as successful research. Public search ranking and
access can change between calls; the observations above are snapshots.

R3 free checks on the same date additionally exercised the production
`ResearchSearchTools()` query-to-fetch path, without model calls:

| Query | Observed r3 body result |
| --- | --- |
| Java HashMap null keys/values and synchronization | Oracle Java SE 21 main content: 22,236 characters, `raw_truncated=false`, `text_truncated=false`, readable scope `full`. The 24k default preserves the complete extracted body. |
| `std::unique_ptr ownership move copy cppreference` | Specific cppreference entry: 10,461 main-content characters, full; ownership and copy/move conditions retained. No Rust entry was returned. |
| Attention paper title plus abstract/authors/publication | arXiv Atom returned actual ID `http://arxiv.org/abs/1706.03762v7`; the ordinary validated redirect reached HTTPS. The abstract page yielded 4,547 main-content characters, full. No PDF was fetched. |

These transport/reading probes are not replacements for the recorded r2
agent failures or subsequent end-to-end model tests. The r2 semantic audit
remains in `docs/reports/role_b_v4/SEMANTIC_AUDIT.md`.

A later read-only Wikipedia query probe compared three pairs with/without the
hyphen in `retrieval-augmented`. Each pair returned the same titles. The longer
`retrieval-augmented generation RAG how it works` selected broad AI/LLM pages;
the topic-only `retrieval-augmented generation` selected the dedicated article
first, as did a query focused on limitations/hallucination/correctness. This
supports testing general query shortening and topical relevance judgments,
not a special RAG answer fixture or a hyphen-normalization patch. No search
strategy was changed on the strength of that probe.

## Offline validation and limitations

`tests/tools/test_research_search.py` exercises receipt provenance, real-link
parsing versus fabricated body fields, empty/error/challenge/truncated
responses, exact title ranking, index coverage, hostname boundaries,
unsafe/PDF URL filtering, per-run/caller/scope IDs, HTML link registration,
failure isolation, private/mixed DNS, redirect revalidation and byte limits.
R3 adds language/API filtering, primary Atom discovery with domain constraints,
main-content extraction preserving conditions, exact readable windows,
upstream-partial flag conflicts and ranking relevant links beyond the first
40 anchors.
Tests use independent deterministic fixtures and do not call the network or
models.

Long pages retain truthful truncation flags; there is no answer-specific
extraction or fabricated quote. The raw HTML parser is UTF-8 oriented, as in
the existing public reader; legacy encodings and JavaScript-only sites can
remain unreadable. Lexical relevance does not translate Chinese questions to
English or guarantee an authoritative answer. Query reformulation and source
judgment remain the Researcher's responsibility. No PDF parsing, logged-in
sites, CAPTCHA bypass, paid search integration or GitHub upload is included.
