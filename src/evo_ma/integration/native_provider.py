"""Read the provider last bound to a native group's model calls."""
import json
from pathlib import Path


def group_provider(state: dict, ledger_path: Path) -> str:
    # A migrated room's ledger records its active provider, even when an older
    # session snapshot still names the original one. Pre-selection rooms used HKGAI.
    provider = state.get("model_provider", "hkgai")
    if ledger_path.is_file():
        with ledger_path.open(encoding="utf-8") as stream:
            ledger = json.load(stream)
        provider = ledger["binding"]["provider"]
    if provider not in ("deepseek", "hkgai"):
        raise ValueError("The group has an unsupported saved model provider.")
    return provider
