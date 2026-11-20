"""Development execution backends.

The local backend is deliberately labelled as unverified: it is useful for
module tests but does not claim the OS isolation required by the project.
"""

from .local import LocalSandboxBackend

__all__ = ["LocalSandboxBackend"]
