"""Decode object or object-list configurations using Python 3.11's JSON decoder."""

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


def parse_config(text: str) -> dict | list[dict]:
    """Return an object or object list, rejecting duplicate keys and constants."""
    result = json.loads(
        text,
        object_pairs_hook=_unique_object,
        parse_constant=_reject_constant,
    )
    if isinstance(result, dict):
        return result
    if isinstance(result, list) and all(isinstance(item, dict) for item in result):
        return result
    raise ValueError("Configuration root must be an object or a list of objects")
