"""Deterministic discovery over a frozen, explicitly limited official-doc index.

The index contains topic labels, not retrieved document bodies or answers.
OfficialSourceIndex is compatible with SearchTools(query_backend=index).
OfficialSearchTools additionally retains structured index/origin metadata that
the generic SearchTools intentionally projects out of query backend records.
"""

from dataclasses import dataclass
from datetime import date
import hashlib
import ipaddress
import json
import re
from urllib.parse import urlsplit

from evo_ma.contracts import BoundToolRequest, ErrorInfo, ToolResult
from .search import SearchTools, fetch_public

INDEX_VERSION = "python-stdlib-official-1"
VERIFIED_ON = "2026-11-14"
DOCUMENTATION_SERIES = "Python 3.14"
COVERAGE = "Curated Python 3.14 json, pathlib and asyncio tasks documentation only; not general web search."
FRESHNESS = ("URLs and topic coverage checked on 2026-11-14; index queries do not refresh pages. "
             "The 3.14 URLs may receive patch-documentation updates; only a fetched receipt proves returned text.")
_STOPWORDS = frozenset("a an and are as at be by can does for from how in is it of on or the to using with".split())


@dataclass(frozen=True)
class OfficialEntry:
    title: str
    url: str
    topics: tuple[str, ...]
    verified_on: str = VERIFIED_ON


# Titles/topic labels were checked against these primary pages on VERIFIED_ON.
# They are intentionally discovery metadata rather than stored answer excerpts.
DEFAULT_ENTRIES = (
    OfficialEntry("Python json: encoder and decoder", "https://docs.python.org/3.14/library/json.html",
                  ("json", "dump", "dumps", "load", "loads", "encode", "decode", "encoder", "decoder",
                   "serialization", "deserialization", "ensure_ascii", "allow_nan", "untrusted", "parsing")),
    OfficialEntry("Python pathlib: filesystem paths", "https://docs.python.org/3.14/library/pathlib.html",
                  ("pathlib", "path", "purepath", "purewindowspath", "filesystem", "paths", "windows",
                   "posix", "resolve", "glob", "symlink", "read_text", "write_text")),
    OfficialEntry("Python asyncio: coroutines and tasks", "https://docs.python.org/3.14/library/asyncio-task.html",
                  ("asyncio", "async", "await", "coroutine", "coroutines", "task", "tasks", "taskgroup",
                   "create_task", "cancel", "cancellation", "timeout", "gather", "concurrency")),
)


def _host_filter(domains):
    if domains is None:
        return ()
    if not isinstance(domains, (list, tuple)) or len(domains) > 20:
        raise ValueError("Domains must be a bounded hostname list.")
    result = []
    for value in domains:
        if not isinstance(value, str):
            raise ValueError("A domain must be a hostname.")
        host = value.lower().rstrip(".")
        if (len(host) > 253 or re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host) is None
                or host.endswith((".local", ".internal", ".localhost"))):
            raise ValueError("A domain must be a public DNS hostname, not a URL.")
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError("IP literals are not official domain filters.")
        result.append(host)
    return tuple(sorted(set(result)))


def _entry(entry):
    if not isinstance(entry, OfficialEntry):
        raise ValueError("Trusted index entries must be OfficialEntry records.")
    if not isinstance(entry.title, str) or not entry.title.strip() or len(entry.title) > 160:
        raise ValueError("Invalid indexed title.")
    if (not isinstance(entry.url, str) or len(entry.url) > 2048
            or any(char.isspace() for char in entry.url) or "\\" in entry.url):
        raise ValueError("Invalid official source URL.")
    parts = urlsplit(entry.url)
    if (parts.scheme != "https" or parts.netloc != "docs.python.org" or parts.query or parts.fragment
            or entry.url not in {item.url for item in DEFAULT_ENTRIES}):
        raise ValueError("Index sources must be one of the explicitly verified Python 3.14 pages.")
    if (not isinstance(entry.topics, tuple) or not 1 <= len(entry.topics) <= 30
            or any(not isinstance(topic, str) or not topic.strip() or len(topic) > 80 for topic in entry.topics)):
        raise ValueError("Invalid bounded topic labels.")
    if not isinstance(entry.verified_on, str) or date.fromisoformat(entry.verified_on).isoformat() != entry.verified_on:
        raise ValueError("Index verification date must be ISO format.")
    return entry


def _tokens(value):
    # Splitting dotted and underscore APIs makes json.loads / create_task useful
    # without inventing synonyms or answering from an unverified snippet.
    return set(re.findall(r"[^\W_]+", value.casefold())) - _STOPWORDS


@dataclass(frozen=True)
class OfficialSourceIndex:
    """Host-owned immutable index. Querying performs no network calls.

    The optional entries parameter is trusted startup configuration, not tool
    input. Its exact entries/labels contribute to the deterministic manifest hash.
    """
    entries: tuple[OfficialEntry, ...] = DEFAULT_ENTRIES

    def __post_init__(self):
        if not isinstance(self.entries, tuple) or not 1 <= len(self.entries) <= 32:
            raise ValueError("An index must contain 1..32 immutable entries.")
        for entry in self.entries:
            _entry(entry)
        if len({entry.url for entry in self.entries}) != len(self.entries):
            raise ValueError("Duplicate official index URL.")

    def manifest(self):
        manifest = {"index_version": INDEX_VERSION, "source_origin": "curated_official_index",
                    "documentation_series": DOCUMENTATION_SERIES, "coverage": COVERAGE,
                    "freshness": FRESHNESS, "entry_count": len(self.entries),
                    "entries": [{"title": e.title, "url": e.url, "topics": list(e.topics),
                                 "verified_on": e.verified_on} for e in sorted(self.entries, key=lambda e: e.url)]}
        raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        return {**manifest, "sha256": hashlib.sha256(raw).hexdigest()}

    def __call__(self, query, limit):
        return self.query(query, limit)

    def query(self, query, limit=5, *, domains=None):
        if (not isinstance(query, str) or not query.strip() or len(query) > 1000
                or type(limit) is not int or not 1 <= limit <= 10):
            raise ValueError("Invalid bounded index query.")
        hosts = _host_filter(domains)
        terms = _tokens(query)
        ranked = []
        for entry in self.entries:
            hostname = urlsplit(entry.url).hostname
            if hosts and not any(hostname == domain or hostname.endswith("." + domain) for domain in hosts):
                continue
            score = 4 * len(terms & _tokens(" ".join(entry.topics))) + 2 * len(terms & _tokens(entry.title))
            if score:
                ranked.append((score, entry))
        sha256 = self.manifest()["sha256"]
        return [{"title": entry.title, "url": entry.url,
                 "snippet": "Index topic labels: " + ", ".join(entry.topics) + ". " + COVERAGE + " Body not fetched.",
                 "source_origin": "curated_official_index", "body_fetched": False,
                 "indexed_on": entry.verified_on, "index_sha256": sha256, "rank_score": score}
                for score, entry in sorted(ranked, key=lambda pair: (-pair[0], pair[1].url))[:limit]]


class OfficialSearchTools(SearchTools):
    """SearchTools adapter retaining discovery metadata and actual body origin.

    Fetches retain SearchTools' scope checks and fetch_public's public-IP/redirect
    validation. No document body is fabricated from indexed topic labels.
    A custom trusted fetcher must stamp its own snapshot origin; an unstamped
    injected backend is labeled as such, never claimed to be a live web fetch.
    """

    def __init__(self, index=None, fetcher=fetch_public):
        self.index = index if index is not None else OfficialSourceIndex()
        if not isinstance(self.index, OfficialSourceIndex):
            raise ValueError("An immutable official source index is required.")
        self._fetch_origin = "public_web_fetch" if fetcher is fetch_public else "injected_fetch_backend"
        super().__init__(query_backend=self.index, fetcher=fetcher)

    def execute(self, request):
        request = BoundToolRequest.model_validate(request)
        # Normalize host filters before generic SearchTools' exact suffix test.
        if request.tool_name == "search.query":
            try:
                domains = _host_filter(request.arguments.get("domains", []))
            except ValueError:
                return ToolResult(request_id=request.request_id, ok=False,
                                  data={"tool_name": request.tool_name},
                                  error=ErrorInfo(code="TOOL_ERROR", message="Invalid official-index domain filter."))
            request = request.model_copy(update={"arguments": {**request.arguments, "domains": list(domains)}})
        result = super().execute(request)
        if not result.ok:
            return result
        if request.tool_name == "search.query":
            result.data.update(source_origin="curated_official_index", index=self.index.manifest(),
                               body_fetched=False, network_used=False)
            indexed = {entry.url: entry for entry in self.index.entries}
            for source in result.data["sources"]:
                source.update(source_origin="curated_official_index", body_fetched=False,
                              indexed_on=indexed[source["url"]].verified_on,
                              index_sha256=result.data["index"]["sha256"])
        elif request.tool_name == "search.fetch":
            result.data.setdefault("source_origin", self._fetch_origin)
            if request.arguments.get("source_id"):
                result.data["discovery_index_sha256"] = self.index.manifest()["sha256"]
        return result
