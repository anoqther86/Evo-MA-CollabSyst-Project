"""Shared model boundary for mock and explicitly configured allowed providers."""

from .hkgai import HKGAIModelClient
from .mock import MockModelClient, UnconfiguredModelClient

__all__ = ["HKGAIModelClient", "MockModelClient", "UnconfiguredModelClient"]
