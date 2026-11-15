"""Replace matching query keys with ordered pairs using Python 3.11 URL helpers."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def add_query(url: str, params: list[tuple[str, str]]) -> str:
    """Remove matching old keys, then append form-encoded pairs in input order."""
    parts = urlsplit(url)
    new_keys = {key for key, _ in params}
    pairs = [
        pair
        for pair in parse_qsl(parts.query, keep_blank_values=True)
        if pair[0] not in new_keys
    ]
    pairs.extend(params)
    query = urlencode(pairs)
    scheme = url.partition(":")[0]
    return urlunsplit((scheme, parts.netloc, parts.path, query, parts.fragment))
