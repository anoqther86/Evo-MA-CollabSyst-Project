"""Shared model boundary; all current executions are explicitly mock."""

from .mock import MockModelClient, UnconfiguredModelClient

__all__ = ["MockModelClient", "UnconfiguredModelClient"]
