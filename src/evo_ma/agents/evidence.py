"""Mechanical source/quote provenance checks, never semantic entailment scoring."""

from dataclasses import dataclass
import ipaddress
from urllib.parse import urlsplit

from evo_ma.contracts import AgentContext, ToolResult
from .local_materials import valid_material


def normalize_whitespace(text: str) -> str:
    return " ".join(text.split())


def quote_matches(quote: str, text: str) -> bool:
    """Accept only a nonempty exact excerpt, allowing whitespace differences."""
    return (isinstance(quote, str) and isinstance(text, str)
            and bool(normalize_whitespace(quote))
            and normalize_whitespace(quote) in normalize_whitespace(text))


def _public_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if parts.scheme not in {"http", "https"} or not host or parts.username or parts.password:
            return None
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            return None
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            return None
    except ValueError:
        return None
    return value


@dataclass(frozen=True)
class FetchedSource:
    url: str
    urls: frozenset[str]
    text: str
    evidence_event_ids: frozenset[str]
    partial: bool
    request_id: str
    date_metadata: tuple[tuple[str, str], ...] = ()


def source_evidence(context: AgentContext) -> list[FetchedSource]:
    """Read successful fetches or supplied immutable material, bound to their events.

    Snapshot origin is intentionally preserved by the surrounding observation;
    a controlled synthetic snapshot is not represented as a live web fetch here.
    This helper does not perform DNS/network access or authorize arbitrary URLs.
    """
    from .temporal_evidence import source_date_metadata
    sources = []
    for observation in context.observations:
        if (observation.type != "tool" or observation.status not in {"success", "ok"}
                or not observation.evidence_event_ids):
            continue
        try:
            result = ToolResult.model_validate(observation.payload)
        except ValueError:
            continue
        if not result.ok or result.request_id != observation.request_id:
            continue
        data = result.data
        url = _public_url(data.get("url"))
        text = data.get("text")
        if data.get("tool_name") == "task.material":
            if not valid_material(data) or result.truncated or data.get("truncated", False) is not False:
                continue
            sources.append(FetchedSource(url=data["url"], urls=frozenset((data["url"],)), text=text,
                evidence_event_ids=frozenset(observation.evidence_event_ids), partial=data.get("source_partial", False) is not False,
                request_id=result.request_id, date_metadata=source_date_metadata(data)))
            continue
        if (data.get("tool_name") != "search.fetch" or data.get("status") != "fetched"
                or url is None or not isinstance(text, str) or not text.strip()):
            continue
        aliases = {url}
        requested = _public_url(data.get("requested_url"))
        if requested:
            aliases.add(requested)
        # A malformed truncation flag cannot make incomplete text look complete.
        partial = result.truncated or data.get("truncated", False) is not False
        sources.append(FetchedSource(url=url, urls=frozenset(aliases), text=text,
            evidence_event_ids=frozenset(observation.evidence_event_ids), partial=partial,
            request_id=result.request_id, date_metadata=source_date_metadata(data)))
    return sources


def match_source_evidence(sources: list[FetchedSource], *, source_url: str,
                          quote: str, evidence_event_id: str) -> FetchedSource:
    """Find a quote in the exact URL/event receipt or reject the association."""
    if (not isinstance(source_url, str) or not isinstance(quote, str)
            or not isinstance(evidence_event_id, str)):
        raise ValueError("Source URL, quote and evidence event must be text.")
    matches = [source for source in sources if source_url in source.urls
               and evidence_event_id in source.evidence_event_ids
               and quote_matches(quote, source.text)]
    if not matches:
        raise ValueError("The claim quote, source URL and evidence event do not match a fetched body.")
    return min(matches, key=lambda source: (source.partial, source.request_id))
