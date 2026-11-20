"""Append query parameters using Python 3.11 URL helpers."""
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def add_query(url: str, params: list[tuple[str, str]]) -> str:
    parts = urlsplit(url)
    pairs = dict(parse_qsl(parts.query, keep_blank_values=True))
    pairs.update(params)
    query = urlencode(pairs)
    scheme = url.partition(":")[0]
    return urlunsplit((scheme, parts.netloc, parts.path, query, parts.fragment))
