"""Reported-date preservation without treating discovery metadata as evidence."""
import pytest

from evo_ma.contracts import BoundToolRequest
from evo_ma.tools.research_search import ResearchSearchTools, fetch_research_public
import evo_ma.tools.research_search as module


ROW = {"url": "https://example.org/research", "title": "Synthetic orchard study", "snippet": "Orchard study findings"}


def request(tool="search.query", arguments=None):
    return BoundToolRequest(request_id="request", run_id="run", task_id="task", caller="researcher", scope_id="group:test",
                            tool_name=tool, arguments=arguments or {"query": "orchard study"})


def test_discovery_dates_survive_rank_and_registration_but_not_as_body_facts():
    row = {**ROW, "published_at": "2025-04-01", "updated_at": "2025-05-01", "event_date": "2026-01-01"}
    tools = ResearchSearchTools(backends=[("fixture", lambda q,n:[row])], use_index=False,
        fetcher=lambda url,limit:{"url":url,"text":"Actual synthetic fetched body.","status":"fetched","truncated":False})
    query = tools.execute(request())
    source = query.data["sources"][0]
    assert source["published_at"] == row["published_at"] and source["event_date"] == row["event_date"]
    assert source["date_metadata_origin"] == "discovery_backend_reported" and not source["date_metadata_verified"]
    fetched = tools.execute(request("search.fetch", {"source_id": source["source_id"]}))
    assert fetched.ok and "published_at" not in fetched.data
    assert fetched.data["discovery_dates"]["published_at"] == row["published_at"]
    assert fetched.data["discovery_dates"]["verified"] is False


def test_fetcher_body_date_takes_precedence_over_discovery_hint():
    tools = ResearchSearchTools(backends=[("fixture", lambda q,n:[{**ROW,"published_at":"2025-01-01"}])], use_index=False,
        fetcher=lambda url,limit:{"url":url,"text":"Fetched source","truncated":False,"published_at":"2024-01-01"})
    source = tools.execute(request()).data["sources"][0]
    result = tools.execute(request("search.fetch", {"source_id": source["source_id"]}))
    assert result.ok and result.data["published_at"] == "2024-01-01"
    assert result.data["discovery_dates"]["published_at"] == "2025-01-01"
    assert result.data["date_metadata_verified"] is False


def test_metadata_parser_preserves_typed_page_dates_without_inferring_prose_dates(monkeypatch):
    html = '''<meta property="article:published_time" content="2025-06-01T12:00:00Z">
    <meta itemprop="dateModified" content="2025-06-02">
    <article><p>Publication was not inferred from this prose date 1990-01-01.</p>
    <time itemprop="startDate" datetime="2026-01-01">Planned future event</time></article>'''
    monkeypatch.setattr(module,"fetch_discovery_public",lambda url,limit:{"url":url,"text":html,"truncated":False,"content_type":"text/html"})
    result = fetch_research_public(ROW["url"])
    assert result["published_at"] == "2025-06-01T12:00:00Z"
    assert result["updated_at"] == "2025-06-02" and result["event_date"] == "2026-01-01"
    assert result["date_metadata_origin"] == "fetched_html_publisher_metadata"
    assert not result["date_metadata_verified"]


@pytest.mark.parametrize("html", ["<article>Published 2025-06-01</article>", '<meta name="date" content="2025-06-01">'])
def test_unspecified_or_prose_date_is_not_guessed_as_publication(html,monkeypatch):
    monkeypatch.setattr(module,"fetch_discovery_public",lambda url,limit:{"url":url,"text":html,"truncated":False,"content_type":"text/html"})
    assert "published_at" not in fetch_research_public(ROW["url"])


def test_conflicting_metadata_does_not_silently_choose_a_certain_date(monkeypatch):
    html='<meta itemprop="datePublished" content="2020-01-01"><meta property="article:published_time" content="2025-01-01">'
    monkeypatch.setattr(module,"fetch_discovery_public",lambda url,limit:{"url":url,"text":html,"truncated":False,"content_type":"text/html"})
    result=fetch_research_public(ROW["url"])
    assert result["date_metadata_errors"] == ["published_at:conflicting_values"]


def test_malformed_discovery_metadata_is_bounded_and_labeled():
    tools=ResearchSearchTools(backends=[],use_index=False)
    result=tools._rank([{**ROW,"published_at":{"malicious":"x"*1000}}],"orchard study",[])[0]
    assert "published_at" not in result and result["date_metadata_errors"] == ["published_at:invalid_metadata"]
    again=tools._rank([result],"orchard study",[])[0]
    assert again["date_metadata_errors"] == ["reported_date_metadata_invalid"]


def test_atom_and_rss_preserve_reported_dates_as_discovery_only():
    atom='''<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>https://arxiv.org/abs/1234.5678</id>
    <title>Synthetic orchard study</title><summary>Orchard study</summary>
    <published>2024-01-01T12:00:00Z</published><updated>2025-01-01T12:00:00Z</updated></entry></feed>'''
    tools=ResearchSearchTools(discovery_fetcher=lambda url,limit:{"text":atom,"truncated":False},use_index=False)
    assert tools._arxiv("orchard study paper",1)[0]["published_at"] == "2024-01-01T12:00:00Z"
    rss='<rss><channel><item><title>Orchard study</title><link>https://example.org/a</link><pubDate>Mon, 02 Jun 2025 12:00:00 GMT</pubDate></item></channel></rss>'
    tools.discovery_fetcher=lambda url,limit:{"text":rss,"truncated":False}
    assert tools._bing("orchard study",1)[0]["published_at"] == "2025-06-02T12:00:00+00:00"
