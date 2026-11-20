"""Decode an object-root JSON configuration."""
import json


def _reject_constant(value):
    raise ValueError("Nonstandard JSON numeric token: " + value)


def _reject_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate object key: " + repr(key))
        result[key] = value
    return result


def parse_config(text: str) -> dict:
    result = json.loads(
        text,
        object_pairs_hook=_reject_duplicates,
        parse_constant=_reject_constant,
    )
    if not isinstance(result, dict):
        raise ValueError("Configuration root must be an object")
    return result
