"""V4 public discovery, multilingual documentation and scoped link receipts.

Discovery is deliberately separate from evidence: only ``search.fetch`` bodies
can substantiate a claim. Search engines and the entry index supply URLs, never
verified answers. This module leaves the v1-v3 search implementation unchanged.
"""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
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


_SOURCE_DATE_FIELDS = ("published_at", "updated_at", "event_date")


def _reported_dates(row):
    """Preserve bounded metadata as reported, never infer it from retrieval."""
    result, errors = {}, []
    for key in _SOURCE_DATE_FIELDS:
        value = row.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, str) and value.strip() and len(value) <= 128:
            result[key] = value.strip()
        else:
            errors.append(key + ":invalid_metadata")
    prior_errors = row.get("date_metadata_errors", [])
    if prior_errors is not None and prior_errors != []:
        errors.append("reported_date_metadata_invalid")
    if errors:
        result["date_metadata_errors"] = errors
    return result


class _PageDates(HTMLParser):
    """Only explicitly typed publisher metadata, not dates guessed from prose."""
    _NAMES = {"article:published_time": "published_at", "datepublished": "published_at",
              "article:modified_time": "updated_at", "datemodified": "updated_at",
              "startdate": "event_date"}

    def __init__(self):
        super().__init__()
        self.values = {}
        self.errors = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        name = str(attrs.get("property") or attrs.get("itemprop") or attrs.get("name") or "").lower()
        field = self._NAMES.get(name)
        if field is None or tag not in {"meta", "time"}:
            return
        value = attrs.get("content") if tag == "meta" else attrs.get("datetime")
        if not isinstance(value, str) or not value.strip() or len(value) > 128:
            self.errors.add(field + ":invalid_metadata")
        elif field in self.values and self.values[field] != value.strip():
            self.errors.add(field + ":conflicting_values")
        else:
            self.values[field] = value.strip()

    def metadata(self):
        result = dict(self.values)
        if self.errors:
            result["date_metadata_errors"] = sorted(self.errors)
        if result:
            result["date_metadata_origin"] = "fetched_html_publisher_metadata"
            result["date_metadata_verified"] = False
        return result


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
                                    "application/rss+xml", "application/atom+xml", "application/xml", "text/xml"}:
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
                    "retrieved_at": _now(), "content_type": content_type, "raw_bytes": len(raw)}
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
            classes = (attrs.get("class") or "").split()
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


class _Readable(HTMLParser):
    """Select explicit main content, retaining meaningful headers and notes.

Only script/style/template/navigation and cppreference's navigation table are
removed. No keyword-selected sentences are dropped. Without a recognized main
container the complete visible text is retained as a transparent fallback.
"""
    _VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack = []
        self.parts = []
        self.main_parts = []
        self.links = []
        self.active = None
        self.main_found = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        hidden = tag in {"script", "style", "template", "nav"} or "t-navbar" in classes or "mw-editsection" in classes
        main = tag in {"main", "article"} or attrs.get("role") == "main" or attrs.get("id") in {
            "mw-content-text", "main-content", "content-main"}
        if tag not in self._VOID:
            self.stack.append((tag, hidden, main))
        if main:
            self.main_found = True
        if tag == "a" and not any(frame[1] for frame in self.stack):
            self.active = {"url": attrs.get("href", ""), "parts": [], "in_main": any(frame[2] for frame in self.stack)}

    def handle_data(self, data):
        if any(frame[1] for frame in self.stack):
            return
        if data.strip():
            self.parts.append(data.strip())
            if any(frame[2] for frame in self.stack):
                self.main_parts.append(data.strip())
        if self.active:
            self.active["parts"].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.active:
            self.links.append({"url": self.active["url"], "title": " ".join("".join(self.active["parts"]).split()),
                               "in_main": self.active["in_main"]})
            self.active = None
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def text(self):
        return "\n".join(self.main_parts if self.main_parts else self.parts)


def fetch_research_public(url, max_bytes=262144):
    """Readable V4 body using the same pinned, public-only transport.

Returns all extracted text here; execute applies the explicit character window
and preserves this body's hash and raw truncation flags separately.
"""
    raw = fetch_discovery_public(url, max_bytes)
    if raw["content_type"] not in {"text/html", "application/xhtml+xml", "text/plain", "application/json"}:
        raise ValueError("Evidence must be public HTML or text, not feeds or PDFs.")
    result = dict(raw)
    result.update(status="fetched", raw_truncated=raw["truncated"], content_extraction="plain_text")
    if raw["content_type"] in {"text/html", "application/xhtml+xml"}:
        parser = _Readable()
        parser.feed(raw["text"])
        result.update(text=parser.text(), content_extraction="main_content" if parser.main_parts else "visible_text")
        dates = _PageDates()
        dates.feed(raw["text"])
        result.update(dates.metadata())
    return result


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
    # Exact hrefs observed on the public cppreference memory-library page.
    ("C++ std::unique_ptr", "https://en.cppreference.com/cpp/memory/unique_ptr", "c++ cpp unique_ptr unique ownership move copy destruction smart pointer"),
    ("C++ std::shared_ptr", "https://en.cppreference.com/cpp/memory/shared_ptr", "c++ cpp shared_ptr shared ownership reference counting smart pointer"),
    ("C++ std::weak_ptr", "https://en.cppreference.com/cpp/memory/weak_ptr", "c++ cpp weak_ptr nonowning ownership smart pointer"),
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


def _languages(value, infer_api=True):
    lower = value.lower()
    words = _tokens(value)
    markers = {"cpp": {"c++", "cpp", "cppreference", "unique_ptr", "shared_ptr", "weak_ptr"},
               "java": {"java", "openjdk", "jdk", "hashmap", "arraylist"}, "python": {"python", "pathlib", "asyncio"},
               "rust": {"rust", "cargo"}, "javascript": {"javascript", "js"}, "typescript": {"typescript"}, "go": {"golang", "goroutine"}}
    if not infer_api:
        markers["cpp"] = {"c++", "cpp", "cppreference"}
        markers["java"] = {"java", "openjdk", "jdk"}
        markers["python"] = {"python"}
    found = set()
    for language, tokens in markers.items():
        if words & tokens:
            found.add(language)
    if (infer_api and "std::" in lower and "rust" not in found) or "cppreference.com" in lower:
        found.add("cpp")
    if "rust-lang.org" in lower:
        found.add("rust")
    return found


def _paper_intent(query):
    return bool(re.search(r"\b(paper|abstract|arxiv|publication|authors?)\b", query, re.I))


def _arxiv_expression(query):
    title = re.sub(r"site:\S+", "", query)
    title = re.sub(r"\b(papers?|abstracts?|authors?|publications?|arxiv|official|public|html|title|find)\b", " ", title, flags=re.I)
    title = " ".join(title.replace('"', " ").split())
    return 'ti:"' + title + '"' if title else ""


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

    def __init__(self, backends=None, fetcher=fetch_research_public, discovery_fetcher=fetch_discovery_public, use_index=True):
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
        rows = []
        for item in root.findall(".//item")[:10]:
            row = {"url": item.findtext("link", ""), "title": item.findtext("title", ""),
                   "snippet": item.findtext("description", "")}
            reported = item.findtext("pubDate", "")
            if reported:
                try:
                    parsed = parsedate_to_datetime(reported)
                    row["published_at"] = parsed.isoformat() if parsed.tzinfo is not None else reported
                except (TypeError, ValueError, OverflowError):
                    row["published_at"] = reported
            rows.append(row)
        return rows

    def _arxiv(self, query, limit):
        # Preserve title stopwords: "Attention Is All You Need" is a title,
        # not a bag of search keywords. Only search-instruction suffixes go.
        expression = _arxiv_expression(query)
        if not expression:
            return []
        url = "https://export.arxiv.org/api/query?" + urlencode({"search_query": expression, "start": 0, "max_results": min(limit, 5)})
        text = self._discovery(url)
        if "<!doctype" in text.lower() or "<!entity" in text.lower():
            raise ValueError("Atom declarations are not allowed.")
        root = ET.fromstring(text)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        rows = []
        for entry in root.findall("a:entry", ns):
            target = entry.findtext("a:id", "", ns)
            if urlsplit(target).hostname != "arxiv.org" or not urlsplit(target).path.startswith("/abs/"):
                continue
            rows.append({"url": target, "title": " ".join(entry.findtext("a:title", "", ns).split()),
                         "snippet": " ".join(entry.findtext("a:summary", "", ns).split())[:1000],
                         **_reported_dates({"published_at": entry.findtext("a:published", "", ns),
                                            "updated_at": entry.findtext("a:updated", "", ns)})})
        return rows

    def _rank(self, rows, query, domains):
        tokens = _tokens(re.sub(r"site:\S+", "", query))
        languages = _languages(query)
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
            source_languages = _languages(title + " " + url, infer_api=False)
            if languages and source_languages and not languages & source_languages:
                continue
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
                           "preferred_source": preferred, "relevance_terms_matched": overlap, "title_terms_matched": title_overlap,
                           **_reported_dates(item)}))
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
        if any(name in source for name in (*_SOURCE_DATE_FIELDS, "date_metadata_errors")):
            source.update(date_metadata_origin="discovery_backend_reported", date_metadata_verified=False)
        if register:
            self.sources[(key, source["source_id"])] = source
        return source

    def execute(self, request: BoundToolRequest) -> ToolResult:
        return self.execute_scoped(BoundToolRequest.model_validate(request))

    def execute_scoped(self, request) -> ToolResult:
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
                active_backends = ([("arxiv_atom", self._arxiv)] if _paper_intent(query) and not self.injected_backends else []) + self.backends
                for name, backend in active_backends:
                    backend_input = query.strip() if backend == self._arxiv else effective
                    backend_query = _arxiv_expression(backend_input) if backend == self._arxiv else effective
                    try:
                        rows = backend(backend_input, 10)
                        if not isinstance(rows, list):
                            raise ValueError("Backend must return a list.")
                        ranked = self._rank(rows, query, domains)
                        attempts.append({"backend": name, "query": backend_query, "status": "ok" if ranked else "empty",
                                         "result_count": len(ranked), "discarded_count": len(rows) - len(ranked),
                                         "retrieved_at": _now(), "truncated": False})
                        if ranked:
                            selected = name
                            sources = [self._register(key, row, name, effective,
                                       "injected_discovery" if self.injected_backends else "public_search", register=False) for row in ranked[:limit]]
                            for source in sources:
                                source["backend_query"] = backend_query
                            break
                    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException, ET.ParseError) as exc:
                        status = "blocked" if isinstance(exc, DiscoveryUnavailable) and str(exc) == "blocked" else "error"
                        attempts.append({"backend": name, "query": backend_query, "status": status, "result_count": 0,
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
                    source["fallback_used"] = source["backend"] != (active_backends[0][0] if active_backends else "none")
                    self.sources[(key, source["source_id"])] = source
                selected_backends = {source["backend"] for source in sources}
                selected = next(iter(selected_backends)) if len(selected_backends) == 1 else ("federated" if selected_backends else "none")
                data = {"tool_name": request.tool_name, "query": query, "effective_query": effective, "sources": sources,
                        "domains": domains, "max_results": limit,
                        "backend": selected, "attempts": attempts,
                        "fallback_used": len(attempts) > 1 or any(source["fallback_used"] for source in sources),
                        "coverage": "open_web_with_fallbacks", "body_fetched": False,
                        "network_used": bool(active_backends) and not self.injected_backends,
                        "retrieved_at": _now(), "truncated": False,
                        "search_status": "found" if sources else "no_relevant_results",
                        "next_action": "fetch_sources" if sources else "rewrite_query_or_report_gap"}
            elif request.tool_name == "search.fetch":
                if set(args) - {"source_id", "url", "max_bytes", "discover_links", "offset", "max_chars"} or type(args.get("discover_links", False)) is not bool:
                    raise ValueError("Unknown or invalid fetch arguments.")
                offset, max_chars = args.get("offset", 0), args.get("max_chars", 24000)
                if type(offset) is not int or not 0 <= offset <= 1000000 or type(max_chars) is not int or not 1000 <= max_chars <= 24000:
                    raise ValueError("Invalid readable text window.")
                if _is_pdf(str(args.get("url", ""))):
                    raise ValueError("PDF is outside project scope.")
                base_args = {k: v for k, v in args.items() if k not in {"discover_links", "offset", "max_chars"}}
                result = super().execute_scoped(request.model_copy(update={"arguments": base_args}))
                if not result.ok:
                    return result
                data = dict(result.data)
                data.update(body_fetched=True, source_origin="public_web_fetch" if self.fetcher in {fetch_public, fetch_research_public} else "injected_fetch",
                            retrieved_at=data.get("retrieved_at", _now()))
                text = data["text"]
                if offset > len(text):
                    raise ValueError("Offset is beyond the text available within the raw byte cap.")
                end = min(offset + max_chars, len(text))
                upstream_truncated = bool(result.truncated or data.get("truncated"))
                raw_truncated = bool(data.get("raw_truncated") or upstream_truncated)
                text_truncated = offset > 0 or end < len(text)
                data.update(text=text[offset:end], raw_truncated=raw_truncated, upstream_truncated=upstream_truncated, text_truncated=text_truncated,
                            raw_byte_limit=args.get("max_bytes", 262144),
                            truncated=raw_truncated or text_truncated,
                            readable_scope="partial" if raw_truncated or text_truncated else "full",
                            full_text_chars=None if raw_truncated else len(text), available_text_chars=len(text),
                            offset=offset, max_chars=max_chars, returned_chars=end - offset,
                            next_offset=end if end < len(text) else None,
                            extraction_note="Visible main content when identifiable; explicit navigation omitted. Character windows do not imply a complete source.")
                source = self.sources.get((key, data.get("source_id")), {})
                data.update(backend=source.get("backend", "direct_url"), query=source.get("query"),
                            fallback_used=source.get("fallback_used", False))
                hints = _reported_dates(source)
                if hints:
                    # Search metadata remains a hint. Never backfill a missing
                    # body's publication date with a search/snippet timestamp.
                    data["discovery_dates"] = {**hints, "origin": "discovery_backend_reported", "verified": False}
                if any(name in data for name in _SOURCE_DATE_FIELDS):
                    data.setdefault("date_metadata_origin", "fetcher_reported")
                    data["date_metadata_verified"] = False
                if args.get("discover_links"):
                    data["sources"] = []
                    try:
                        raw = self.discovery_fetcher(data["url"], 262144)
                        if raw.get("truncated"):
                            raise DiscoveryUnavailable("truncated")
                        parser = _Readable()
                        parser.feed(raw["text"])
                        known = set()
                        candidates = []
                        for row in parser.links:
                            try:
                                url = _public_url(urljoin(raw["url"], row["url"]))
                            except (ValueError, TypeError):
                                continue
                            if not row["title"] or not row["url"] or url == raw["url"] or url in known or _is_pdf(url):
                                continue
                            known.add(url)
                            candidates.append({"url": url, "title": row["title"][:500], "in_main": row["in_main"],
                                               "snippet": "Observed HTML link; target body not fetched."})
                        query_terms = _tokens(source.get("query", ""))
                        candidates.sort(key=lambda row: (
                            -len(query_terms & _tokens(row["title"] + " " + row["url"])),
                            -row["in_main"], -_domain_match(urlsplit(row["url"]).hostname or "", PREFERRED_DOMAINS)))
                        for row in candidates[:40]:
                            data["sources"].append(self._register(key, row, "page_links", source.get("query", ""),
                                                                  "public_html_link", raw["url"]))
                        data["link_discovery"] = {"status": "ok", "retrieved_at": raw.get("retrieved_at", _now()),
                                                  "sha256": raw.get("sha256"), "truncated": len(candidates) > 40,
                                                  "available_links": len(candidates),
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
