"""Offline discovery/receipt regressions; no network or model calls."""

from dataclasses import FrozenInstanceError, replace
import hashlib
import json

import pytest

from evo_ma.contracts import BoundToolRequest
from evo_ma.tools.official_sources import DEFAULT_ENTRIES, OfficialEntry, OfficialSourceIndex, OfficialSearchTools
from evo_ma.tools.search import SearchTools


def request(tool, arguments, caller="researcher"):
    return BoundToolRequest(request_id="request-1", run_id="run-1", task_id="task-1",
                            caller=caller, scope_id="scope-1", tool_name=tool, arguments=arguments)


@pytest.mark.parametrize("query,page", [
    ("Python JSON decoding loads ensure_ascii", "json.html"),
    ("pathlib PureWindowsPath filesystem paths", "pathlib.html"),
    ("asyncio TaskGroup cancel coroutine", "asyncio-task.html"),
    ("json.loads", "json.html"),
])
def test_query_ranks_indexed_api_topics(query, page):
    index = OfficialSourceIndex()
    found = index(query, 3)
    assert found[0]["url"].endswith(page)
    assert found == index(query, 3)
    assert all(row["url"] in {entry.url for entry in DEFAULT_ENTRIES} for row in found)
    assert all(row["source_origin"] == "curated_official_index" and row["body_fetched"] is False for row in found)
    assert "not general web search" in found[0]["snippet"] and "Body not fetched" in found[0]["snippet"]
    assert "text" not in found[0] and "quote" not in found[0]


def test_query_outside_coverage_is_empty_and_ties_are_deterministic():
    index = OfficialSourceIndex()
    assert index("quantum banana", 10) == []
    broad = index("Python", 10)
    assert len(broad) == 3 and [row["url"] for row in broad] == sorted(row["url"] for row in broad)
    assert len(index("Python", 1)) == 1


@pytest.mark.parametrize("query,limit", [("", 1), ("  ", 1), (None, 1), ("x" * 1001, 1), ("json", 0),
                                        ("json", 11), ("json", True), ("json", 1.0)])
def test_invalid_query_cannot_be_ranked(query, limit):
    with pytest.raises(ValueError):
        OfficialSourceIndex()(query, limit)


def test_manifest_hash_is_content_bound_and_returned_values_do_not_mutate_index():
    index = OfficialSourceIndex()
    manifest = index.manifest()
    expected_hash = manifest.pop("sha256")
    raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    assert expected_hash == hashlib.sha256(raw).hexdigest()
    manifest["entries"][0]["topics"].append("not a stored topic")
    assert index.manifest()["sha256"] == expected_hash
    changed = OfficialSourceIndex(entries=(replace(DEFAULT_ENTRIES[0], topics=("json", "serialization")),))
    assert changed.manifest()["sha256"] != expected_hash
    with pytest.raises(FrozenInstanceError):
        index.entries = ()
    with pytest.raises(FrozenInstanceError):
        index.entries[0].url = "https://untrusted.example/"
    assert "patch-documentation updates" in index.manifest()["freshness"]


@pytest.mark.parametrize("url", [
    "http://docs.python.org/3.14/library/json.html",
    "https://docs.python.org.evil.example/3.14/library/json.html",
    "https://docs.python.org@evil.example/3.14/library/json.html",
    "https://127.0.0.1/3.14/library/json.html",
    "https://localhost/3.14/library/json.html",
    "https://docs.python.org:443/3.14/library/json.html",
    "https://docs.python.org/3/library/json.html",
    "https://docs.python.org/3.14/library/../../secrets.html",
    "https://docs.python.org/3.14/library/json.html?redirect=https://evil.example",
    "https://docs.python.org/3.14/library/os.html",  # official but not verified/indexed in this revision
])
def test_trusted_configuration_still_rejects_unverified_or_nonpublic_urls(url):
    with pytest.raises(ValueError):
        OfficialSourceIndex(entries=(OfficialEntry("Test", url, ("json",)),))


def test_duplicate_or_mutable_entry_configuration_is_rejected():
    with pytest.raises(ValueError):
        OfficialSourceIndex(entries=(DEFAULT_ENTRIES[0], DEFAULT_ENTRIES[0]))
    with pytest.raises(ValueError):
        OfficialSourceIndex(entries=[DEFAULT_ENTRIES[0]])
    with pytest.raises(ValueError):
        OfficialSourceIndex(entries=(replace(DEFAULT_ENTRIES[0], topics=["json"]),))


def test_domain_filters_are_boundary_matched_and_case_normalized():
    index = OfficialSourceIndex()
    assert index.query("json", domains=["DOCS.PYTHON.ORG."])
    assert index.query("json", domains=["python.org"])
    assert index.query("json", domains=["ython.org"]) == []
    assert index.query("json", domains=["docs.python.org.evil.example"]) == []
    assert index.query("json", domains=["example.org"]) == []


@pytest.mark.parametrize("domains", [["https://docs.python.org"], ["localhost"], ["127.0.0.1"],
                                     ["docs.python.org/path"], ["*.python.org"], [" python.org"], [None], "python.org"])
def test_malformed_domain_filters_fail_closed(domains):
    with pytest.raises(ValueError):
        OfficialSourceIndex().query("json", domains=domains)
    result = OfficialSearchTools().execute(request("search.query", {"query": "json", "domains": domains}))
    assert not result.ok and result.error.code == "TOOL_ERROR"


def test_callable_backend_is_compatible_with_existing_searchtools():
    generic = SearchTools(query_backend=OfficialSourceIndex())
    found = generic.execute(request("search.query", {"query": "json", "max_results": 1}))
    assert found.ok and found.data["sources"][0]["url"] == DEFAULT_ENTRIES[0].url
    assert "Body not fetched" in found.data["sources"][0]["snippet"]


def test_official_adapter_queries_without_fetch_then_preserves_real_receipt_metadata():
    calls = []
    def fetch(url, limit):
        calls.append((url, limit))
        return {"url": url, "requested_url": url, "text": "Real controlled body.", "status": "fetched",
                "truncated": False, "source_origin": "public_web_snapshot", "cache_reused": True}
    gateway = OfficialSearchTools(fetcher=fetch)
    found = gateway.execute(request("search.query", {"query": "json", "domains": ["DOCS.PYTHON.ORG."]}))
    assert found.ok and not calls and found.data["network_used"] is False
    assert found.data["index"]["sha256"] == gateway.index.manifest()["sha256"]
    source = found.data["sources"][0]
    assert source["source_origin"] == "curated_official_index" and not source["body_fetched"]
    fetched = gateway.execute(request("search.fetch", {"source_id": source["source_id"]}))
    assert fetched.ok and calls == [(source["url"], 262144)]
    assert fetched.data["text"] == "Real controlled body."
    assert fetched.data["source_origin"] == "public_web_snapshot" and fetched.data["cache_reused"] is True
    assert fetched.data["discovery_index_sha256"] == gateway.index.manifest()["sha256"]
    assert not gateway.execute(request("search.fetch", {"source_id": source["source_id"]}, caller="reviewer")).ok


def test_unstamped_custom_fetcher_is_not_labeled_as_live_web_and_direct_url_is_not_discovery():
    gateway = OfficialSearchTools(fetcher=lambda url, limit: {
        "url": url, "text": "Injected body", "status": "fetched", "truncated": False})
    result = gateway.execute(request("search.fetch", {"url": DEFAULT_ENTRIES[0].url}))
    assert result.ok and result.data["source_origin"] == "injected_fetch_backend"
    assert "discovery_index_sha256" not in result.data
    assert OfficialSearchTools()._fetch_origin == "public_web_fetch"


def test_fetch_failure_never_returns_index_topics_as_body():
    def unavailable(url, limit):
        raise TimeoutError("offline")
    gateway = OfficialSearchTools(fetcher=unavailable)
    source = gateway.execute(request("search.query", {"query": "pathlib"})).data["sources"][0]
    result = gateway.execute(request("search.fetch", {"source_id": source["source_id"]}))
    assert not result.ok and result.error.code == "TIMEOUT" and "text" not in result.data
