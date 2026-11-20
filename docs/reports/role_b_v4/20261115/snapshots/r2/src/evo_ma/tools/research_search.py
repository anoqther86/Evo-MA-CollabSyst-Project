"""V4 public discovery, multilingual documentation and scoped link receipts.

Discovery is deliberately separate from evidence: only ``search.fetch`` bodies
can substantiate a claim. Search engines and the entry index supply URLs, never
verified answers. This module leaves the v1-v3 search implementation unchanged.
"""

from datetime import datetime, timezone
import hashlib
from html import unescape
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import re
import socket
import time
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit
import xml.etree.ElementTree as ET

from evo_ma.contracts import BoundToolRequest, ErrorInfo, ToolResult
from evo_ma.tools.search import SearchTools, fetch_public


def _now():
    return datetime.now(timezone.utc).isoformat()


class DiscoveryUnavailable(ValueError):
    """Public endpoint returned a challenge or incomplete discovery payload."""


def _public_url(url):
    if not isinstance(url, str) or len(url) > 4096 or any(ord(c) < 32 for c in url):
        raise ValueError("Invalid public URL.")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise ValueError("Only credential-free HTTP(S) URLs are allowed.")
    if (parts.port or (443 if parts.scheme == "https" else 80)) not in {80, 443}:
        raise ValueError("Only standard web ports are allowed.")
    # DNS is checked and pinned by the transport. Reject literal private IPs now
    # too, so a search result cannot register localhost as a discovered source.
    host = parts.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Non-public URL.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError("Non-public URL.")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def fetch_discovery_public(url, max_bytes=262144, timeout=10.0):
    """Bounded raw discovery transport using ``fetch_public``'s safeguards.

Raw HTML/RSS is necessary to preserve actual hrefs. Like fetch_public, this
validates every redirect, rejects mixed/private DNS and pins the TCP destination
while preserving TLS hostname verification. No proxies/cookies/auth are used.
It is not an evidence fetcher and never accepts a PDF.
"""
    if type(max_bytes) is not int or not 1 <= max_bytes <= 524288 or not 0 < timeout <= 60:
        raise ValueError("Invalid discovery byte or time limit.")
    requested_url = url
    deadline = time.monotonic() + timeout
    for _ in range(4):
        url = _public_url(url)
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        addresses = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise ValueError("Non-public network destinations are forbidden.")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Discovery deadline exceeded.")
        kind = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        connection = kind(parts.hostname, port, timeout=remaining)
        address = addresses[0][4][0]
        connection._create_connection = lambda target, timeout, source_address=None: socket.create_connection(
            (address, port), timeout, source_address)
        try:
            target = parts.path or "/"
            if parts.query:
                target += "?" + parts.query
            connection.request("GET", target, headers={"User-Agent": "EvoCollab-Research/0.1", "Accept-Encoding": "identity"})
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location")
                if not location:
                    raise ValueError("Redirect omitted its destination.")
                url = urljoin(url, location)
                continue
            if response.status in {202, 403, 429}:
                raise DiscoveryUnavailable("blocked")
            if response.status != 200:
                raise ValueError("Discovery HTTP failure.")
            content_type = response.getheader("Content-Type", "text/plain").split(";", 1)[0].lower()
            if content_type not in {"text/html", "application/xhtml+xml", "text/plain", "application/json",
                                    "application/rss+xml", "application/xml", "text/xml"}:
                raise ValueError("Discovery format is outside the text-only scope.")
            body = bytearray()
            while len(body) <= max_bytes:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Discovery deadline exceeded.")
                if connection.sock:
                    connection.sock.settimeout(remaining)
                chunk = response.read1(min(8192, max_bytes + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
            raw = bytes(body[:max_bytes])
            return {"url": url, "requested_url": requested_url, "text": raw.decode("utf-8", errors="replace"),
                    "sha256": hashlib.sha256(raw).hexdigest(), "truncated": len(body) > max_bytes,
                    "retrieved_at": _now(), "content_type": content_type}
        finally:
            connection.close()
    raise ValueError("Discovery exceeded the redirect limit.")


class _Links(HTMLParser):
    def __init__(self, search_only=False):
        super().__init__()
        self.search_only = search_only
        self.links = []
        self.active = None
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "style", "template"}:
            self.hidden += 1
        if tag == "a" and not self.hidden:
            classes = attrs.get("class", "").split()
            if not self.search_only or "result-link" in classes or "result__a" in classes:
                self.active = {"url": attrs.get("href", ""), "parts": []}

    def handle_data(self, data):
        if self.active and not self.hidden:
            self.active["parts"].append(data)

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template"} and self.hidden:
            self.hidden -= 1
        if tag == "a" and self.active:
            self.links.append({"url": self.active["url"], "title": " ".join("".join(self.active["parts"]).split())})
            self.active = None


# These are published entry points, not generated URL patterns or retrieved
# evidence. Topic matching makes them a useful fallback when search is blocked.
DOCUMENTATION_ENTRIES = (
    ("Python documentation", "https://docs.python.org/3/", "python"),
    ("Python json", "https://docs.python.org/3/library/json.html", "python json loads serialization"),
    ("Python pathlib", "https://docs.python.org/3/library/pathlib.html", "python pathlib paths"),
    ("Python asyncio", "https://docs.python.org/3/library/asyncio-task.html", "python asyncio taskgroup coroutine"),
    ("Java SE 21 API", "https://docs.oracle.com/en/java/javase/21/docs/api/index.html", "java jdk api"),
    ("Java ArrayList", "https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/ArrayList.html", "java arraylist list collections iterator"),
    ("Java HashMap", "https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/HashMap.html", "java hashmap map collections"),
    ("Java Stream", "https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/stream/Stream.html", "java stream parallel filter map"),
    ("OpenJDK JEP index", "https://openjdk.org/jeps/0", "java openjdk jdk jep virtual threads"),
    ("C++ reference", "https://en.cppreference.com/w/cpp.html", "c++ cpp reference"),
    ("C++ std::vector", "https://en.cppreference.com/w/cpp/container/vector.html", "c++ cpp vector iterator invalidation reserve"),
    ("C++ std::unordered_map", "https://en.cppreference.com/w/cpp/container/unordered_map.html", "c++ cpp unordered_map hash map"),
    ("C++ algorithms", "https://en.cppreference.com/w/cpp/algorithm.html", "c++ cpp algorithm sort binary search"),
    ("C++ memory library", "https://en.cppreference.com/w/cpp/memory.html", "c++ cpp memory ownership smart pointer unique_ptr shared_ptr allocation"),
    ("ISO C++ FAQ", "https://isocpp.org/faq", "c++ cpp iso standard faq"),
    ("Microsoft C++ library reference", "https://learn.microsoft.com/en-us/cpp/standard-library/cpp-standard-library-reference?view=msvc-170", "c++ cpp msvc microsoft standard library"),
    ("JavaScript MDN reference", "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference", "javascript js promise async web"),
    ("TypeScript handbook", "https://www.typescriptlang.org/docs/handbook/intro.html", "typescript types generics"),
    ("Go documentation", "https://go.dev/doc/", "golang go goroutine"),
    ("Rust standard library", "https://doc.rust-lang.org/std/", "rust ownership borrow cargo"),
)

PREFERRED_DOMAINS = ("docs.python.org", "docs.oracle.com", "openjdk.org", "cppreference.com", "isocpp.org",
                     "learn.microsoft.com", "developer.mozilla.org", "typescriptlang.org", "go.dev", "rust-lang.org",
                     "arxiv.org", "research.google")
_STOP = set("a an and are as at be by can could do does for from how i in is it me of on or please the this to use using what when why with you your explain tell source sources official documentation docs paper site www com org en".split())


def _tokens(value):
    return set(re.findall(r"c\+\+|[a-z0-9_]+|[\u4e00-\u9fff]+", value.lower())) - _STOP


def _domain_match(host, domains):
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def _domains(values):
    if not isinstance(values, list) or len(values) > 10:
        raise ValueError("Domains must be a bounded list of hostnames.")
    result = []
    for value in values:
        if not isinstance(value, str) or not re.fullmatch(r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}\.?", value):
            raise ValueError("Domain filters must be plain DNS hostnames.")
        result.append(value.lower().rstrip("."))
    return sorted(set(result))


def _is_pdf(url):
    path = urlsplit(url).path.lower()
    return path.endswith(".pdf") or (urlsplit(url).hostname == "arxiv.org" and path.startswith("/pdf/"))


class ResearchSearchTools(SearchTools):
    """General discovery with explicit, bounded fallback and scoped sources.

Injected backends are ordered ``(name, callable(query, limit))`` pairs. They
are useful for deterministic independent tests; their receipts identify them
as injected rather than implying that a real network search happened.
"""
    catalog = ["search.query", "search.fetch"]

    def __init__(self, backends=None, fetcher=fetch_public, discovery_fetcher=fetch_discovery_public, use_index=True):
        super().__init__(fetcher=fetcher)
        self.discovery_fetcher = discovery_fetcher
        self.use_index = use_index
        self.injected_backends = backends is not None
        self.backends = list(backends) if backends is not None else [
            ("duckduckgo_lite", self._duckduckgo), ("bing_rss", self._bing), ("wikipedia", self._wikipedia)]

    def _discovery(self, url):
        result = self.discovery_fetcher(url, 262144)
        if result.get("truncated"):
            raise DiscoveryUnavailable("truncated")
        return result["text"]

    def _duckduckgo(self, query, limit):
        text = self._discovery("https://lite.duckduckgo.com/lite/?" + urlencode({"q": query}))
        if any(marker in text.lower() for marker in ("anomaly.js", "id=\"challenge-form\"", "id=\"anomaly-modal\"")):
            raise DiscoveryUnavailable("blocked")
        parser = _Links(search_only=True)
        parser.feed(text)
        rows = []
        for item in parser.links:
            url = urljoin("https://duckduckgo.com", item["url"])
            parts = urlsplit(url)
            if _domain_match(parts.hostname or "", ["duckduckgo.com"]):
                url = parse_qs(parts.query).get("uddg", [""])[0]
            if url:
                rows.append({**item, "url": url, "snippet": "Search title/link only; body not fetched."})
        return rows[:max(limit, 10)]

    def _bing(self, query, limit):
        text = self._discovery("https://www.bing.com/search?" + urlencode({"q": query, "format": "rss", "setlang": "en-us", "cc": "US"}))
        # Reject DTD/entity declarations rather than accepting external entities.
        if "<!doctype" in text.lower() or "<!entity" in text.lower():
            raise ValueError("RSS declarations are not allowed.")
        root = ET.fromstring(text)
        return [{"url": item.findtext("link", ""), "title": item.findtext("title", ""),
                 "snippet": item.findtext("description", "")} for item in root.findall(".//item")[:10]]

    def _rank(self, rows, query, domains):
        tokens = _tokens(re.sub(r"site:\S+", "", query))
        ranked = []
        seen = set()
        for item in rows:
            if not isinstance(item, dict):
                continue
            try:
                url = _public_url(item.get("url"))
            except (ValueError, TypeError):
                continue
            host = (urlsplit(url).hostname or "").lower().rstrip(".")
            if url in seen or _is_pdf(url) or (domains and not _domain_match(host, domains)):
                continue
            title = str(item.get("title", ""))[:500]
            snippet = unescape(re.sub(r"<[^>]*>", " ", str(item.get("snippet", ""))))[:1200]
            overlap = len(tokens & _tokens(title + " " + snippet + " " + url))
            # At least two meaningful terms for multi-term queries. This drops
            # RSS responses about unrelated trending topics even when HTTP=200.
            if tokens and overlap < min(2, len(tokens)):
                continue
            seen.add(url)
            preferred = _domain_match(host, PREFERRED_DOMAINS)
            title_overlap = len(tokens & _tokens(title))
            ranked.append((preferred, title_overlap, overlap, {"url": url, "title": title, "snippet": snippet,
                           "preferred_source": preferred, "relevance_terms_matched": overlap, "title_terms_matched": title_overlap}))
        ranked.sort(key=lambda row: (-row[0], -row[1], -row[2]))
        return [row[3] for row in ranked]

    def _index(self, query, domains):
        tokens = _tokens(query)
        rows = []
        for title, url, topics in DOCUMENTATION_ENTRIES:
            topic_tokens = _tokens(topics)
            # Require a language or distinctive API, not generic words such as
            # "map" or "algorithm", to avoid inventing coverage for open topics.
            anchors = topic_tokens - {"api", "list", "map", "collections", "iterator", "reference", "standard", "library", "algorithm", "paths", "threads", "web", "types", "generics", "taskgroup"}
            if not tokens & anchors:
                continue
            rows.append({"title": title, "url": url, "snippet": "Documentation entry point; body not fetched. Indexed topics: " + topics})
        return self._rank(rows, query, domains)

    def _register(self, key, row, backend, query, origin, parent_url=None, register=True):
        source = {**row, "source_id": "src-" + hashlib.sha256(row["url"].encode()).hexdigest()[:20],
                  "backend": backend, "query": query, "source_origin": origin, "body_fetched": False,
                  "retrieved_at": _now(), "truncated": False, "fallback_used": False}
        if parent_url:
            source["discovered_from"] = parent_url
        if register:
            self.sources[(key, source["source_id"])] = source
        return source

    def execute(self, request: BoundToolRequest) -> ToolResult:
        request = BoundToolRequest.model_validate(request)
        started = time.monotonic()
        key = (request.run_id, request.caller, request.scope_id)
        try:
            args = request.arguments
            if request.tool_name == "search.query":
                if set(args) - {"query", "max_results", "domains"}:
                    raise ValueError("Unknown search arguments.")
                query, limit = args.get("query"), args.get("max_results", 5)
                if not isinstance(query, str) or not query.strip() or len(query) > 1000 or type(limit) is not int or not 1 <= limit <= 10:
                    raise ValueError("Invalid query or result limit.")
                domains = _domains(args.get("domains", []))
                effective = query.strip() + (" (" + " OR ".join("site:" + d for d in domains) + ")" if domains else "")
                attempts, sources = [], []
                selected = "none"
                for name, backend in self.backends:
                    try:
                        rows = backend(effective, 10)
                        if not isinstance(rows, list):
                            raise ValueError("Backend must return a list.")
                        ranked = self._rank(rows, query, domains)
                        attempts.append({"backend": name, "query": effective, "status": "ok" if ranked else "empty",
                                         "result_count": len(ranked), "discarded_count": len(rows) - len(ranked),
                                         "retrieved_at": _now(), "truncated": False})
                        if ranked:
                            selected = name
                            sources = [self._register(key, row, name, effective,
                                       "injected_discovery" if self.injected_backends else "public_search", register=False) for row in ranked[:limit]]
                            break
                    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException, ET.ParseError) as exc:
                        status = "blocked" if isinstance(exc, DiscoveryUnavailable) and str(exc) == "blocked" else "error"
                        attempts.append({"backend": name, "query": effective, "status": status, "result_count": 0,
                                         "error": "timeout" if isinstance(exc, TimeoutError) else (
                                             str(exc) if isinstance(exc, DiscoveryUnavailable) else "backend_unavailable"),
                                         "retrieved_at": _now(), "truncated": isinstance(exc, DiscoveryUnavailable) and str(exc) == "truncated"})
                # Reserve one relevant documentation entry when a full result
                # list contains no preferred source. Keep open-web discovery in
                # the other slots and distinguish index URLs from network hits.
                if self.use_index:
                    known = {row["url"] for row in sources}
                    index_candidates = [row for row in self._index(query, domains) if row["url"] not in known]
                    if index_candidates and len(sources) >= limit and not any(row.get("preferred_source") for row in sources):
                        sources = sources[:max(0, limit - 1)]
                    index_rows = index_candidates[:limit - len(sources)]
                    if index_rows:
                        attempts.append({"backend": "documentation_index", "query": query, "status": "ok", "result_count": len(index_rows),
                                         "retrieved_at": _now(), "truncated": False})
                        sources.extend(self._register(key, row, "documentation_index", query, "curated_topic_index", register=False) for row in index_rows)
                        selected = "documentation_index" if selected == "none" else "federated"
                sources.sort(key=lambda row: (-row.get("preferred_source", False), -row.get("title_terms_matched", 0),
                                              -row.get("relevance_terms_matched", 0)))
                for source in sources:
                    source["fallback_used"] = source["backend"] != (self.backends[0][0] if self.backends else "none")
                    self.sources[(key, source["source_id"])] = source
                selected_backends = {source["backend"] for source in sources}
                selected = next(iter(selected_backends)) if len(selected_backends) == 1 else ("federated" if selected_backends else "none")
                data = {"tool_name": request.tool_name, "query": query, "effective_query": effective, "sources": sources,
                        "domains": domains, "max_results": limit,
                        "backend": selected, "attempts": attempts,
                        "fallback_used": len(attempts) > 1 or any(source["fallback_used"] for source in sources),
                        "coverage": "open_web_with_fallbacks", "body_fetched": False,
                        "network_used": bool(self.backends) and not self.injected_backends,
                        "retrieved_at": _now(), "truncated": False,
                        "search_status": "found" if sources else "no_relevant_results",
                        "next_action": "fetch_sources" if sources else "rewrite_query_or_report_gap"}
            elif request.tool_name == "search.fetch":
                if set(args) - {"source_id", "url", "max_bytes", "discover_links"} or type(args.get("discover_links", False)) is not bool:
                    raise ValueError("Unknown or invalid fetch arguments.")
                if _is_pdf(str(args.get("url", ""))):
                    raise ValueError("PDF is outside project scope.")
                base_args = {k: v for k, v in args.items() if k != "discover_links"}
                result = super().execute(request.model_copy(update={"arguments": base_args}))
                if not result.ok:
                    return result
                data = dict(result.data)
                data.update(body_fetched=True, source_origin="public_web_fetch" if self.fetcher is fetch_public else "injected_fetch",
                            retrieved_at=data.get("retrieved_at", _now()))
                source = self.sources.get((key, data.get("source_id")), {})
                data.update(backend=source.get("backend", "direct_url"), query=source.get("query"),
                            fallback_used=source.get("fallback_used", False))
                if args.get("discover_links"):
                    data["sources"] = []
                    try:
                        raw = self.discovery_fetcher(data["url"], 262144)
                        if raw.get("truncated"):
                            raise DiscoveryUnavailable("truncated")
                        parser = _Links()
                        parser.feed(raw["text"])
                        known = set()
                        for row in parser.links:
                            try:
                                url = _public_url(urljoin(raw["url"], row["url"]))
                            except (ValueError, TypeError):
                                continue
                            if not row["title"] or not row["url"] or url == raw["url"] or url in known or _is_pdf(url):
                                continue
                            known.add(url)
                            data["sources"].append(self._register(key, {"url": url, "title": row["title"][:500],
                                                  "snippet": "Observed HTML link; target body not fetched."},
                                                  "page_links", "", "public_html_link", raw["url"]))
                            if len(data["sources"]) == 40:
                                break
                        data["link_discovery"] = {"status": "ok", "retrieved_at": raw.get("retrieved_at", _now()),
                                                  "sha256": raw.get("sha256"), "truncated": len(known) >= 40,
                                                  "separate_request": True, "body_fetched": False}
                    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as exc:
                        data["link_discovery"] = {"status": "unavailable", "body_fetched": False, "retrieved_at": _now(),
                                                  "truncated": isinstance(exc, DiscoveryUnavailable) and str(exc) == "truncated"}
            else:
                raise ValueError("Unknown search tool.")
            return ToolResult(request_id=request.request_id, ok=True, data=data, truncated=bool(data.get("truncated")),
                              elapsed_ms=(time.monotonic() - started) * 1000)
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            failure = {"tool_name": request.tool_name}
            if request.tool_name == "search.query":
                failure.update(query=request.arguments.get("query"), domains=request.arguments.get("domains", []),
                               max_results=request.arguments.get("max_results", 5))
            return ToolResult(request_id=request.request_id, ok=False, data=failure,
                              error=ErrorInfo(code="TOOL_ERROR", message="Search or text retrieval failed; no result was fabricated."),
                              elapsed_ms=(time.monotonic() - started) * 1000)


SearchToolsV4 = ResearchSearchTools
