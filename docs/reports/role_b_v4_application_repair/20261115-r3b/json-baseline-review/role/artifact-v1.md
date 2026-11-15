"""Decode object-root configurations using Python 3.11's JSON decoder."""

import json


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate object key: {key!r}")
        result[key] = value
    return result


def _reject_constant(token):
    raise ValueError(f"Nonstandard JSON numeric token: {token}")


def parse_config(text: str) -> dict:
    """Return an object configuration, rejecting duplicate keys and constants."""
    result = json.loads(
        text,
        object_pairs_hook=_unique_object,
        parse_constant=_reject_constant,
    )
    if not isinstance(result, dict):
        raise ValueError("Configuration root must be an object")
    return result
