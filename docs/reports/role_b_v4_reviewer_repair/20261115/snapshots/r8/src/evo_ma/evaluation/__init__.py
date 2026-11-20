"""Independent deterministic scoring; never imported by role implementations."""

from .core import evaluate, summarize

__all__ = ["evaluate", "summarize"]
