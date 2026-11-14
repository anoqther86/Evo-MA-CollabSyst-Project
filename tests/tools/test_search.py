import socket

import pytest

from evo_ma.contracts import BoundToolRequest
from evo_ma.tools.search import SearchTools, fetch_public


def request(tool, arguments, caller="researcher"):
    return BoundToolRequest(request_id="req-1", run_id="run-1", task_id="task-1",
                            caller=caller, scope_id="scope-1", tool_name=tool, arguments=arguments)


@pytest.mark.parametrize("url", ["file:///etc/passwd", "http://user:secret@example.org", "http://example.org:22"])
def test_rejects_non_web_and_credential_urls(url):
    with pytest.raises(ValueError):
        fetch_public(url)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"])
def test_blocks_private_dns(monkeypatch, address):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [(2, 1, 6, "", (address, 80))])
    with pytest.raises(ValueError):
        fetch_public("http://source.example")


def test_scoped_source_lookup_and_empty_search():
    tools = SearchTools(query_backend=lambda query, limit: [{"title": "Official", "url": "https://docs.python.org/3/", "snippet": "Docs"}],
                        fetcher=lambda url, limit: {"url": url, "text": "Body", "status": "fetched", "truncated": False})
    found = tools.execute(request("search.query", {"query": "Python"}))
    source = found.data["sources"][0]
    fetched = tools.execute(request("search.fetch", {"source_id": source["source_id"]}))
    assert fetched.ok and fetched.data["text"] == "Body"
    assert not tools.execute(request("search.fetch", {"source_id": source["source_id"]}, caller="reviewer")).ok
    empty = tools.execute(request("search.query", {"query": "Python", "domains": ["example.org"]}))
    assert empty.ok and empty.data["sources"] == []


def test_timeout_is_explicit():
    def timeout(url, limit):
        raise TimeoutError
    result = SearchTools(fetcher=timeout).execute(request("search.fetch", {"url": "https://example.org"}))
    assert not result.ok and result.error.code == "TIMEOUT"


@pytest.mark.parametrize("source_id", [[], {}, 42, ""])
def test_malformed_source_id_returns_tool_failure(source_id):
    result = SearchTools().execute(request("search.fetch", {"source_id": source_id}))
    assert not result.ok and result.error.code == "TOOL_ERROR"


def test_whitespace_query_does_not_call_backend():
    def backend(query, limit):
        raise AssertionError("Invalid queries must not reach the network.")
    result = SearchTools(query_backend=backend).execute(request("search.query", {"query": "  \n "}))
    assert not result.ok
