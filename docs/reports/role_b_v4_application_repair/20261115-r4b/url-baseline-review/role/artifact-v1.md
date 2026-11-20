"""Append ordered query pairs using Python 3.11 URL helpers."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def add_query(url: str, params: list[tuple[str, str]]) -> str:
    """Append form-encoded pairs while retaining existing pairs and components."""
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    pairs.extend(params)
    query = urlencode(pairs)
    scheme = url.partition(":")[0]
    return urlunsplit((scheme, parts.netloc, parts.path, query, parts.fragment))
