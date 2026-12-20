"""Read the provider last bound to a native group's model calls."""
from dataclasses import replace
import json
from pathlib import Path

from evo_ma.config import Settings
from evo_ma.providers.course import LEGACY_BASE_URL, LEGACY_MODEL, MODEL as COURSE_MODEL, course_endpoint


def checked_base_url(settings: Settings) -> str:
    """Check the controller route before storing it or sending a credential."""
    if settings.credential_provider and settings.credential_provider != settings.provider:
        raise ValueError("The saved credential belongs to a different provider.")
    base = settings.base_url.rstrip("/")
    if settings.provider == "hkgai":
        course_endpoint(base, settings.model)
        if settings.model == COURSE_MODEL and settings.credential_provider != "hkgai":
            raise ValueError("Use the school's bound HKGAI credential for this gateway.")
    elif settings.provider == "deepseek":
        if base not in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}:
            raise ValueError("Expected the official DeepSeek service for this team.")
    else:
        raise ValueError("Only DeepSeek and HKGAI are supported.")
    return base


def _binding(state: dict, ledger_path: Path):
    # A migrated room's ledger records its active provider, even when an older
    # session snapshot still names the original one. Pre-selection rooms used HKGAI.
    provider = state.get("model_provider", "hkgai")
    # Before per-group model selection, every official DeepSeek room used V4 Pro.
    model = state.get("model_name") or ("deepseek-v4-pro" if provider == "deepseek" else None)
    base_url = state.get("model_base_url")
    if ledger_path.is_file():
        if ledger_path.is_symlink():
            raise ValueError("Invalid group model ledger.")
        with ledger_path.open(encoding="utf-8") as stream:
            ledger = json.load(stream)
        provider = ledger["binding"]["provider"]
        model = ledger["binding"].get("model")
        base_url = ledger["binding"].get("base_url")
    if provider not in ("deepseek", "hkgai"):
        raise ValueError("The group has an unsupported saved model provider.")
    return provider, model, base_url


def group_route(state: dict, ledger_path: Path) -> tuple[str, str | None]:
    return _binding(state, ledger_path)[:2]


def group_settings(settings: Settings, state: dict, ledger_path: Path) -> Settings:
    """Resume a saved route without migrating a room or rewriting its ledger."""
    provider, model, base = _binding(state, ledger_path)
    if provider != settings.provider:
        raise ValueError("The configured provider does not match the provider bound to this group.")
    if provider == "hkgai":
        # Before the new gateway, uncalled rooms omitted the base URL, and
        # some also omitted the model. Never silently relabel them as Flash.
        model = model or LEGACY_MODEL
        base = base or LEGACY_BASE_URL
    bound = replace(settings, model=model or settings.model, base_url=base or settings.base_url)
    checked_base_url(bound)
    return bound


def group_provider(state: dict, ledger_path: Path) -> str:
    return group_route(state, ledger_path)[0]
