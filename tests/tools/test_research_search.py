"""Independent V4 discovery tests: no live network and no paid LLM calls."""
import hashlib
import socket

import pytest

from evo_ma.contracts import BoundToolRequest
from evo_ma.tools.research_search import (
    DiscoveryUnavailable, ResearchSearchTools, SearchToolsV4, fetch_discovery_public, fetch_research_public,
)
import evo_ma.tools.research_search as search_module


def request(tool="search.query", arguments=None, **scope):
    return BoundToolRequest(request_id="req", run_id=scope.get("run_id", "run"), task_id="task",
                            caller=scope.get("caller", "researcher"), scope_id=scope.get("scope_id", "scope"),
                            tool_name=tool, arguments=arguments or {"query": "Java HashMap"})


def body(url, limit):
    return {"url": url, "text": "Fetched actual page body.", "status": "fetched", "truncated": False}


def raw(text, **extra):
    return {"url": "https://example.org/docs/", "text": text, "truncated": False, **extra}


def search(rows, **kwargs):
    return ResearchSearchTools(backends=[("fixture", lambda q, n: rows)], fetcher=body, use_index=False, **kwargs)


ROW = {"title": "Java HashMap", "url": "https://docs.oracle.com/java/hashmap", "snippet": "Java HashMap null keys"}


def test_query_receipt_does_not_claim_body_or_live_network():
    result = search([{**ROW, "text": "fake body", "body_fetched": True}]).execute(request())
    assert result.ok
    assert result.data["query"] == "Java HashMap" and result.data["domains"] == []
    assert result.data["max_results"] == 5
    assert result.data["network_used"] is False and result.data["body_fetched"] is False
    source = result.data["sources"][0]
    assert source["body_fetched"] is False and "text" not in source
    assert source["source_origin"] == "injected_discovery"
    assert source["backend"] == "fixture" and source["query"] == "Java HashMap"
    assert source["retrieved_at"] and source["truncated"] is False


@pytest.mark.parametrize("scope", [{"caller": "reviewer"}, {"run_id": "other"}, {"scope_id": "other"}])
def test_source_ids_cannot_cross_scope(scope):
    tools = search([ROW])
    source = tools.execute(request()).data["sources"][0]
    assert tools.execute(request("search.fetch", {"source_id": source["source_id"]})).ok
    assert not tools.execute(request("search.fetch", {"source_id": source["source_id"]}, **scope)).ok


def test_mismatched_source_id_and_url_is_rejected():
    tools = search([ROW])
    source = tools.execute(request()).data["sources"][0]
    assert not tools.execute(request("search.fetch", {"source_id": source["source_id"], "url": "https://other.org/"})).ok


def test_low_relevance_results_are_not_success():
    result = search([{"title": "Hong Kong hotel dining", "url": "https://travel.example.org/hotels"}]).execute(request())
    assert result.ok and result.data["sources"] == []
    assert result.data["attempts"][0]["discarded_count"] == 1
    assert result.data["search_status"] == "no_relevant_results"
    assert result.data["next_action"] == "rewrite_query_or_report_gap"


def test_fallback_records_blocked_empty_then_success():
    def blocked(q, n):
        raise DiscoveryUnavailable("blocked")
    tools = ResearchSearchTools(backends=[("blocked", blocked), ("empty", lambda q, n: []), ("good", lambda q, n: [ROW])], use_index=False)
    result = tools.execute(request())
    assert result.ok and result.data["fallback_used"]
    assert [x["status"] for x in result.data["attempts"]] == ["blocked", "empty", "ok"]
    assert result.data["sources"][0]["fallback_used"]


def test_all_network_errors_return_no_fabricated_results():
    def fail(q, n):
        raise TimeoutError("internal network detail")
    result = ResearchSearchTools(backends=[("fail", fail)], use_index=False).execute(request())
    assert result.ok and not result.data["sources"]
    assert result.data["attempts"][0]["error"] == "timeout"
    assert "internal network detail" not in str(result)


@pytest.mark.parametrize("domains", [["https://oracle.com"], ["oracle.com/path"], ["*.oracle.com"], ["oracle.com:443"], [""], [123], "oracle.com"])
def test_invalid_domain_constraints_rejected_before_backend(domains):
    def fail(q, n):
        pytest.fail("invalid domain must not call backend")
    result = ResearchSearchTools(backends=[("fixture", fail)]).execute(request(arguments={"query": "java", "domains": domains}))
    assert not result.ok


def test_domain_boundary_filters_and_actual_query_is_auditable():
    seen = []
    rows = [ROW, {**ROW, "url": "https://docs.oracle.com.evil.org/hashmap"}, {**ROW, "url": "https://eviloracle.com/hashmap"}]
    tools = ResearchSearchTools(backends=[("fixture", lambda q, n: seen.append(q) or rows)], use_index=False)
    result = tools.execute(request(arguments={"query": "Java HashMap", "domains": ["ORACLE.COM."]}))
    assert len(result.data["sources"]) == 1
    assert result.data["domains"] == ["oracle.com"]
    assert "site:oracle.com" in seen[0] == result.data["effective_query"]


@pytest.mark.parametrize("url", ["http://127.0.0.1/a", "http://localhost/a", "http://10.0.0.1/a", "file:///etc/passwd", "https://user:pass@example.org", "https://example.org:22/a", "https://example.org/p.pdf", "https://arxiv.org/pdf/1706.03762"])
def test_discovered_unsafe_or_pdf_urls_do_not_register(url):
    assert not search([{**ROW, "url": url}]).execute(request()).data["sources"]


@pytest.mark.parametrize("query,host", [("Java ArrayList", "docs.oracle.com"), ("C++ vector iterator", "cppreference.com"),
                                        ("Python JSON", "docs.python.org"), ("JavaScript Promise", "developer.mozilla.org"),
                                        ("TypeScript generics", "typescriptlang.org"), ("Rust ownership", "rust-lang.org")])
def test_index_language_entry_points_are_labelled_not_evidence(query, host):
    result = ResearchSearchTools(backends=[]).execute(request(arguments={"query": query}))
    assert result.data["sources"] and host in result.data["sources"][0]["url"]
    assert all(x["source_origin"] == "curated_topic_index" and not x["body_fetched"] for x in result.data["sources"])
    assert not result.data["network_used"]


def test_open_question_without_match_is_not_filled_with_code_index():
    result = ResearchSearchTools(backends=[]).execute(request(arguments={"query": "banana quantum entanglement"}))
    assert result.data["sources"] == []


def test_ddg_links_decode_exact_returned_targets_and_reject_pdf():
    html = '<a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Farxiv.org%2Fabs%2F1706.03762">Attention Is All You Need</a>'
    tools = ResearchSearchTools(discovery_fetcher=lambda u, n: raw(html), use_index=False)
    tools.backends = [("duckduckgo_lite", tools._duckduckgo)]
    result = tools.execute(request(arguments={"query": "Attention Is All You Need"}))
    assert result.data["sources"][0]["url"] == "https://arxiv.org/abs/1706.03762"


def test_challenge_is_not_parsed_as_an_empty_success():
    tools = ResearchSearchTools(discovery_fetcher=lambda u, n: raw('<form id="challenge-form">captcha</form>'), use_index=False)
    tools.backends = [("ddg", tools._duckduckgo)]
    result = tools.execute(request())
    assert result.data["attempts"][0]["status"] == "blocked"
    assert result.data["sources"] == []


def test_word_challenge_in_a_normal_result_is_not_a_captcha():
    html = '<a class="result-link" href="https://example.org/java">Java HashMap programming challenge</a>'
    tools = ResearchSearchTools(discovery_fetcher=lambda u, n: raw(html), use_index=False)
    assert len(tools._duckduckgo("Java HashMap", 5)) == 1


def test_truncated_discovery_never_supplies_partial_search_evidence():
    tools = ResearchSearchTools(discovery_fetcher=lambda u, n: raw("partial", truncated=True), use_index=False)
    tools.backends = [("ddg", tools._duckduckgo)]
    result = tools.execute(request())
    assert result.data["sources"] == [] and result.data["attempts"][0]["truncated"]


def test_bing_rss_reads_real_urls_and_rejects_entity_declarations():
    rss = '<rss><channel><item><title>Java HashMap</title><link>https://example.org/map</link><description>Java collections</description></item></channel></rss>'
    tools = ResearchSearchTools(discovery_fetcher=lambda u, n: raw(rss))
    assert tools._bing("Java HashMap", 5)[0]["url"] == "https://example.org/map"
    tools.discovery_fetcher = lambda u, n: raw('<!DOCTYPE foo><rss/>')
    with pytest.raises(ValueError):
        tools._bing("Java", 5)


def test_html_links_are_scoped_discovery_not_child_page_evidence():
    html = '<a href="../api/HashMap.html">HashMap API</a><a href="http://127.0.0.1/">bad</a><a href="paper.pdf">PDF</a><script><a href="evil">hidden</a></script>'
    tools = search([ROW], discovery_fetcher=lambda u, n: raw(html))
    result = tools.execute(request("search.fetch", {"url": "https://example.org/docs/", "discover_links": True}))
    assert result.ok and result.data["text"] == "Fetched actual page body."
    links = result.data["sources"]
    assert len(links) == 1 and links[0]["url"] == "https://example.org/api/HashMap.html"
    assert links[0]["source_origin"] == "public_html_link" and not links[0]["body_fetched"]
    assert tools.execute(request("search.fetch", {"source_id": links[0]["source_id"]})).ok
    assert not tools.execute(request("search.fetch", {"source_id": links[0]["source_id"]}, scope_id="different")).ok
    assert result.data["link_discovery"]["separate_request"]


def test_link_discovery_failure_keeps_successful_body_receipt():
    def fail(u, n):
        raise TimeoutError
    result = search([], discovery_fetcher=fail).execute(request("search.fetch", {"url": "https://example.org", "discover_links": True}))
    assert result.ok and result.data["body_fetched"]
    assert result.data["link_discovery"]["status"] == "unavailable" and result.data["sources"] == []


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"])
def test_raw_transport_rejects_private_dns(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (address, 443))])
    with pytest.raises(ValueError):
        fetch_discovery_public("https://source.example.org")


def test_alias_is_public_constructor():
    assert SearchToolsV4 is ResearchSearchTools


def test_exact_topic_in_title_ranks_above_related_body_terms():
    rows = [{"title": "Bellman Ford algorithm", "url": "https://example.org/bf", "snippet": "Dijkstra algorithm negative weights"},
            {"title": "Dijkstra algorithm", "url": "https://example.org/dijkstra", "snippet": "nonnegative edges"}]
    result = search(rows).execute(request(arguments={"query": "Dijkstra algorithm negative weights"}))
    assert result.data["sources"][0]["url"].endswith("/dijkstra")


def test_full_nonpreferred_results_keep_one_documentation_entry_and_no_hidden_ids():
    rows = [{**ROW, "url": "https://community.example.org/" + str(i)} for i in range(5)]
    tools = ResearchSearchTools(backends=[("fixture", lambda q, n: rows)])
    result = tools.execute(request(arguments={"query": "Java HashMap", "max_results": 3}))
    assert len(result.data["sources"]) == 3
    assert result.data["sources"][0]["backend"] == "documentation_index"
    dropped_id = "src-" + hashlib.sha256(rows[2]["url"].encode()).hexdigest()[:20]
    assert not tools.execute(request("search.fetch", {"source_id": dropped_id})).ok


def _transport(monkeypatch, responses, dns=None):
    calls = []
    if dns is None:
        dns = lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 443))]
    monkeypatch.setattr(socket, "getaddrinfo", dns)

    class Response:
        def __init__(self, values):
            self.status, self.headers, self.body = values

        def getheader(self, name, default=None):
            return self.headers.get(name, default)

        def read1(self, n):
            chunk, self.body = self.body[:n], self.body[n:]
            return chunk

    class Connection:
        sock = None

        def __init__(self, host, port, timeout):
            calls.append((host, port))

        def request(self, method, target, headers):
            calls.append(target)

        def getresponse(self):
            return Response(responses.pop(0))

        def close(self):
            pass

    monkeypatch.setattr(search_module.http.client, "HTTPSConnection", Connection)
    return calls


def test_redirect_destination_revalidated_before_second_connection(monkeypatch):
    calls = _transport(monkeypatch, [(302, {"Location": "https://127.0.0.1/private"}, b"")])
    with pytest.raises(ValueError):
        fetch_discovery_public("https://public.example.org/")
    assert len([c for c in calls if isinstance(c, tuple)]) == 1


def test_mixed_public_private_dns_is_rejected(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", (ip, 443)) for ip in ["93.184.216.34", "10.0.0.1"]])
    with pytest.raises(ValueError):
        fetch_discovery_public("https://public.example.org/")


@pytest.mark.parametrize("status,content_type", [(202, "text/html"), (403, "text/html"), (200, "application/pdf")])
def test_raw_transport_rejects_blocked_or_pdf_response(monkeypatch, status, content_type):
    _transport(monkeypatch, [(status, {"Content-Type": content_type}, b"not usable")])
    with pytest.raises(ValueError):
        fetch_discovery_public("https://public.example.org/")


def test_raw_transport_byte_bound_and_final_url_are_truthful(monkeypatch):
    _transport(monkeypatch, [(302, {"Location": "/final"}, b""), (200, {"Content-Type": "text/html"}, b"123456789")])
    result = fetch_discovery_public("https://public.example.org/start", max_bytes=5)
    assert result["truncated"] and result["text"] == "12345"
    assert result["url"] == "https://public.example.org/final"
    assert result["requested_url"].endswith("/start")


def test_cpp_api_query_does_not_offer_rust_ownership_index():
    result = ResearchSearchTools(backends=[]).execute(request(arguments={"query": "std::unique_ptr ownership move copy cppreference"}))
    assert result.data["sources"][0]["url"] == "https://en.cppreference.com/cpp/memory/unique_ptr"
    assert all("rust-lang" not in row["url"] for row in result.data["sources"])


def test_language_filter_does_not_treat_rust_hashmap_as_java():
    rows = [{**ROW, "title": "Rust HashMap null keys", "url": "https://doc.rust-lang.org/std/collections/struct.HashMap.html"}, ROW]
    found = search(rows).execute(request()).data["sources"]
    assert len(found) == 1 and found[0]["url"] == ROW["url"]


def test_explicit_cross_language_comparison_can_keep_both_languages():
    rows = [{"title": "Java and Rust ownership comparison", "url": "https://example.org/compare"}]
    assert search(rows).execute(request(arguments={"query": "Java Rust ownership comparison"})).data["sources"]


def test_arxiv_atom_uses_actual_primary_link_and_preserves_title_words():
    seen = []
    atom = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1706.03762v7</id><title>Attention Is All You Need</title><summary>Transformer architecture</summary></entry></feed>'
    tools = ResearchSearchTools(discovery_fetcher=lambda u, n: seen.append(u) or raw(atom), use_index=False)
    result = tools.execute(request(arguments={"query": "Attention Is All You Need paper abstract authors publication"}))
    assert result.data["backend"] == "arxiv_atom"
    assert result.data["sources"][0]["url"] == "http://arxiv.org/abs/1706.03762v7"
    assert result.data["sources"][0]["body_fetched"] is False
    assert not result.data["fallback_used"]
    assert result.data["attempts"][0]["query"] == 'ti:"Attention Is All You Need"'
    assert result.data["sources"][0]["backend_query"] == 'ti:"Attention Is All You Need"'
    assert "Attention+Is+All+You+Need" in seen[0]


def test_coding_query_never_calls_arxiv(monkeypatch):
    tools = ResearchSearchTools(discovery_fetcher=lambda u, n: raw('<a class="result-link" href="https://docs.oracle.com/java/hashmap">Java HashMap</a>'), use_index=False)
    monkeypatch.setattr(tools, "_arxiv", lambda q, n: pytest.fail("coding is not paper intent"))
    assert tools.execute(request()).data["backend"] == "duckduckgo_lite"


def test_arxiv_title_expression_is_not_polluted_by_domain_filters():
    atom = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/1706.03762v7</id><title>Attention Is All You Need</title></entry></feed>'
    tools = ResearchSearchTools(discovery_fetcher=lambda u, n: raw(atom), use_index=False)
    result = tools.execute(request(arguments={"query": "Attention Is All You Need paper abstract", "domains": ["arxiv.org", "research.google"]}))
    assert result.data["attempts"][0]["query"] == 'ti:"Attention Is All You Need"'
    assert result.data["sources"][0]["backend"] == "arxiv_atom"


def test_main_extraction_keeps_conditions_and_headers_not_navigation(monkeypatch):
    html = '<html><nav>Menu navigation</nav><main><header>HashMap title</header><p>Requires synchronization if there is structural modification.</p><aside>Important condition: not every read requires a lock.</aside></main><footer>Footer</footer></html>'
    monkeypatch.setattr(search_module, "fetch_discovery_public", lambda u, n: raw(html, content_type="text/html", sha256="rawhash", raw_bytes=len(html)))
    result = fetch_research_public("https://example.org/docs")
    assert "Menu navigation" not in result["text"] and "Footer" not in result["text"]
    assert "HashMap title" in result["text"] and "structural modification" in result["text"]
    assert "not every read requires a lock" in result["text"]
    assert result["sha256"] == "rawhash" and result["content_extraction"] == "main_content"


def test_no_main_container_retains_visible_fallback(monkeypatch):
    monkeypatch.setattr(search_module, "fetch_discovery_public", lambda u, n: raw('<div>Visible condition</div>', content_type="text/html"))
    result = fetch_research_public("https://example.org/docs")
    assert result["text"] == "Visible condition" and result["content_extraction"] == "visible_text"


def test_valueless_html_class_in_article_and_discovery(monkeypatch):
    html = '<main class><a class href="/source">Primary account</a></main>'
    monkeypatch.setattr(search_module, "fetch_discovery_public", lambda u, n: raw(html, content_type="text/html"))
    assert fetch_research_public("https://example.org/docs")["text"] == "Primary account"
    parser = search_module._Links()
    parser.feed(html)
    assert parser.links == [{"url": "/source", "title": "Primary account"}]


def test_character_windows_and_offsets_are_explicit_and_keep_original_hash():
    content = "A" * 25000 + "LAST-CONDITION"
    tools = ResearchSearchTools(backends=[], fetcher=lambda u, n: {**body(u, n), "text": content, "sha256": "sourcehash"})
    first = tools.execute(request("search.fetch", {"url": "https://example.org/source"})).data
    assert len(first["text"]) == 24000 and first["truncated"] and first["text_truncated"]
    assert not first["raw_truncated"] and first["full_text_chars"] == len(content)
    assert first["readable_scope"] == "partial" and first["next_offset"] == 24000
    second = tools.execute(request("search.fetch", {"url": "https://example.org/source", "offset": first["next_offset"]})).data
    assert "LAST-CONDITION" in second["text"] and second["sha256"] == first["sha256"]
    assert second["truncated"] and second["next_offset"] is None


def test_raw_truncation_never_becomes_full_after_character_extraction():
    tools = ResearchSearchTools(backends=[], fetcher=lambda u, n: {**body(u, n), "truncated": True})
    result = tools.execute(request("search.fetch", {"url": "https://example.org/source"})).data
    assert result["raw_truncated"] and not result["text_truncated"]
    assert result["readable_scope"] == "partial" and result["full_text_chars"] is None


def test_conflicting_upstream_flags_cannot_upgrade_partial_to_full():
    tools = ResearchSearchTools(backends=[], fetcher=lambda u, n: {**body(u, n), "truncated": True, "raw_truncated": False})
    result = tools.execute(request("search.fetch", {"url": "https://example.org/source"}))
    assert result.truncated and result.data["upstream_truncated"]
    assert result.data["readable_scope"] == "partial"


@pytest.mark.parametrize("requested_limit,expected", [(None, 262144), (8192, 8192), (524288, 524288)])
def test_raw_byte_limit_is_bound_to_validated_request_not_fetcher_claim(requested_limit, expected):
    seen = []

    def fetcher(url, limit):
        seen.append(limit)
        return {**body(url, limit), "raw_byte_limit": 999999999}

    tools = ResearchSearchTools(backends=[], fetcher=fetcher)
    args = {"url": "https://example.org/source"}
    if requested_limit is not None:
        args["max_bytes"] = requested_limit
    result = tools.execute(request("search.fetch", args))
    assert result.ok and seen == [expected]
    assert result.data["raw_byte_limit"] == expected


@pytest.mark.parametrize("arguments", [{"offset": -1}, {"offset": True}, {"max_chars": 24001}, {"max_chars": 20}, {"offset": 999}])
def test_invalid_text_windows_fail(arguments):
    result = search([]).execute(request("search.fetch", {"url": "https://example.org/source", **arguments}))
    assert not result.ok


def test_body_fetch_does_not_accept_atom_as_read_document(monkeypatch):
    monkeypatch.setattr(search_module, "fetch_discovery_public", lambda u, n: raw('<feed/>', content_type="application/atom+xml"))
    with pytest.raises(ValueError):
        fetch_research_public("https://example.org/feed")


def test_link_discovery_prioritizes_topic_after_many_other_links():
    html = '<main>' + ''.join(f'<a href="https://example.org/other{i}">other page</a>' for i in range(50))
    html += '<a href="https://en.cppreference.com/cpp/memory/unique_ptr">std::unique_ptr</a></main>'
    tools = ResearchSearchTools(backends=[], fetcher=body, discovery_fetcher=lambda u, n: raw(html))
    query = tools.execute(request(arguments={"query": "std::unique_ptr ownership"}))
    source = query.data["sources"][0]
    result = tools.execute(request("search.fetch", {"source_id": source["source_id"], "discover_links": True})).data
    assert result["sources"][0]["url"] == "https://en.cppreference.com/cpp/memory/unique_ptr"
    assert len(result["sources"]) == 40 and result["link_discovery"]["truncated"]
