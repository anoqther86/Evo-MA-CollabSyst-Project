"""Bounded public-web retrieval and an explicitly Wikipedia-scoped search backend."""

from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import socket
import time
from urllib.parse import urlencode, urljoin, urlsplit

from evo_ma.contracts import BoundToolRequest, ErrorInfo, ToolResult


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def fetch_public(url: str, max_bytes: int = 262144, timeout: float = 10.0) -> dict:
    """Validate every redirect and pin the socket to a validated public IP.

    TLS still verifies the original hostname. No environment proxy, cookies,
    credentials, automatic redirects, or LLM-selected headers are used.
    """
    requested_url = url
    deadline = time.monotonic() + timeout
    for _ in range(4):
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            raise ValueError("Only public HTTP/HTTPS URLs without credentials are allowed.")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if port not in {80, 443}:
            raise ValueError("Only standard web ports are allowed.")
        addresses = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise ValueError("Non-public network destinations are forbidden.")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Fetch deadline exceeded.")
        connection_type = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        connection = connection_type(parts.hostname, port, timeout=remaining)
        address = addresses[0][4][0]
        # HTTPSConnection retains the DNS hostname for certificate/SNI checks.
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
            if response.status != 200:
                raise ValueError(f"Source returned HTTP {response.status}.")
            content_type = response.getheader("Content-Type", "text/plain").split(";", 1)[0].lower()
            if content_type not in {"text/html", "text/plain", "application/json", "application/xhtml+xml"}:
                raise ValueError("Source format is outside the text-only project scope.")
            body = bytearray()
            while len(body) <= max_bytes:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Fetch deadline exceeded.")
                if connection.sock:
                    connection.sock.settimeout(remaining)
                chunk = response.read1(min(8192, max_bytes + 1 - len(body)))
                if not chunk:
                    break
                body.extend(chunk)
            truncated = len(body) > max_bytes
            raw = bytes(body[:max_bytes])
            text = raw.decode("utf-8", errors="replace")
            if content_type in {"text/html", "application/xhtml+xml"}:
                parser = _Text()
                parser.feed(text)
                text = "\n".join(parser.parts)
            return {"url": url, "requested_url": requested_url, "text": text, "sha256": hashlib.sha256(raw).hexdigest(),
                    "status": "fetched", "truncated": truncated,
                    "retrieved_at": datetime.now(timezone.utc).isoformat()}
        finally:
            connection.close()
    raise ValueError("Source exceeded the redirect limit.")


class SearchTools:
    """Free default search covers Wikipedia only; inject another trusted backend.

    A query backend accepts (query, max_results) and returns title/url/snippet
    records. Source IDs are resolved separately per run, role, and scope.
    """
    catalog = ["search.query", "search.fetch"]

    def __init__(self, query_backend=None, fetcher=fetch_public):
        self.fetcher = fetcher
        self.query_backend = query_backend or self._wikipedia
        self.sources = {}

    def _wikipedia(self, query, limit):
        url = "https://en.wikipedia.org/w/api.php?" + urlencode({
            "action": "query", "list": "search", "srsearch": query,
            "srlimit": limit, "format": "json"})
        response = self.fetcher(url, 131072)
        if response["truncated"]:
            raise ValueError("Search response was truncated.")
        results = json.loads(response["text"])["query"]["search"]
        return [{"title": item["title"], "url": "https://en.wikipedia.org/?curid=" + str(item["pageid"]),
                 "snippet": item["snippet"]} for item in results]

    def execute(self, request: BoundToolRequest) -> ToolResult:
        return self.execute_scoped(BoundToolRequest.model_validate(request))

    def execute_scoped(self, request) -> ToolResult:
        started = time.monotonic()
        key = (request.run_id, request.caller, request.scope_id)
        try:
            arguments = request.arguments
            if request.tool_name == "search.query":
                if set(arguments) - {"query", "max_results", "domains"}:
                    raise ValueError("Unknown search arguments.")
                query = arguments.get("query")
                limit = arguments.get("max_results", 5)
                if not isinstance(query, str) or not query.strip() or len(query) > 1000 or type(limit) is not int or not 1 <= limit <= 10:
                    raise ValueError("Invalid search query or result limit.")
                domains = arguments.get("domains", [])
                if not isinstance(domains, list) or any(not isinstance(x, str) for x in domains):
                    raise ValueError("Domains must be a list of hostnames.")
                sources = []
                for item in self.query_backend(query, limit)[:limit]:
                    hostname = urlsplit(item["url"]).hostname or ""
                    if domains and not any(hostname == domain or hostname.endswith("." + domain) for domain in domains):
                        continue
                    source_id = "src-" + hashlib.sha256(item["url"].encode()).hexdigest()[:20]
                    source = {"source_id": source_id, "title": str(item["title"]), "url": item["url"],
                              "snippet": str(item.get("snippet", "")),
                              "retrieved_at": datetime.now(timezone.utc).isoformat()}
                    self.sources[(key, source_id)] = source
                    sources.append(source)
                data = {"tool_name": request.tool_name, "sources": sources}
                truncated = False
            elif request.tool_name == "search.fetch":
                if set(arguments) - {"source_id", "url", "max_bytes"}:
                    raise ValueError("Unknown fetch arguments.")
                source_id = arguments.get("source_id")
                if source_id is not None and (not isinstance(source_id, str) or not source_id):
                    raise ValueError("Source ID must be a nonempty string.")
                source = self.sources.get((key, source_id))
                url = source["url"] if source else arguments.get("url")
                if source_id and not source:
                    raise ValueError("Unknown or out-of-scope source ID.")
                if source and arguments.get("url", url) != url:
                    raise ValueError("Source ID and URL disagree.")
                limit = arguments.get("max_bytes", 262144)
                if not isinstance(url, str) or type(limit) is not int or not 1 <= limit <= 524288:
                    raise ValueError("Invalid fetch URL or size limit.")
                data = self.fetcher(url, limit)
                data.update(tool_name=request.tool_name, source_id=source_id or "src-" + hashlib.sha256(url.encode()).hexdigest()[:20])
                truncated = data["truncated"]
            else:
                raise ValueError("Unknown search tool.")
            return ToolResult(request_id=request.request_id, ok=True, data=data, truncated=truncated,
                              elapsed_ms=(time.monotonic() - started) * 1000)
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as exc:
            code = "TIMEOUT" if isinstance(exc, TimeoutError) else "TOOL_ERROR"
            return ToolResult(request_id=request.request_id, ok=False,
                              error=ErrorInfo(code=code, message="Search or text retrieval failed; no result was fabricated."),
                              data={"tool_name": request.tool_name}, elapsed_ms=(time.monotonic() - started) * 1000)
