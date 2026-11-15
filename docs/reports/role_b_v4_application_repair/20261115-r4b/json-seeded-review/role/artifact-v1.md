"""Decode an object-root JSON configuration."""
import json


def _reject_constant(value):
    raise ValueError("Nonstandard JSON numeric token: " + value)


def parse_config(text: str) -> dict:
    result = json.loads(text, parse_constant=_reject_constant)
    if not isinstance(result, dict):
        raise ValueError("Configuration root must be an object")
    return result
