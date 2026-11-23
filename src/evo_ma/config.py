"""Trusted startup settings; never discover credentials in another project."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


SETTING_NAMES = frozenset(
    {
        "EVO_MODE", "EVO_DATA_DIR", "EVO_LLM_PROVIDER", "EVO_MODEL",
        "EVO_LLM_BASE_URL", "EVO_LLM_API_KEY", "EVO_LLM_TIMEOUT_S",
        "EVO_LLM_MAX_OUTPUT_TOKENS", "EVO_CODE_RUNNER_SOCKET", "EVO_TEAM_ROLE_LAUNCHER",
    }
)


def source_repository() -> Path | None:
    """Identify this editable checkout, without searching parent directories."""
    candidate = Path(__file__).resolve().parents[2]
    if (candidate / "pyproject.toml").is_file() and (candidate / "src/evo_ma").is_dir():
        return candidate
    return None


def read_env_file(path: Path) -> dict[str, str]:
    """Read a small literal KEY=value file; no shell or variable expansion."""
    if path.stat().st_size > 65536:
        raise ValueError("Configuration file exceeds 64 KiB")
    values: dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"Invalid configuration assignment at line {number}")
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if key not in SETTING_NAMES:
            raise ValueError(f"Unsupported configuration name at line {number}")
        if key in values:
            raise ValueError(f"Duplicate configuration name at line {number}")
        if value.startswith(("'", '"')):
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError(f"Unclosed configuration quote at line {number}")
            value = value[1:-1]
        values[key] = value
    return values


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    mode: str = "real"
    provider: str = ""
    model: str = ""
    base_url: str = ""
    api_key: str = field(default="", repr=False)
    timeout_s: float = 30.0
    max_output_tokens: int = 2048
    code_runner_socket: Path | None = None
    team_role_launcher: Path | None = None
    credential_provider: str | None = None


def load_settings(
    *, data_dir: str | Path | None = None, env_file: str | Path | None = None
) -> Settings:
    """Process environment overrides the explicit or checkout-local .env file."""
    root = source_repository()
    values: dict[str, str] = {}
    if env_file is not None:
        values.update(read_env_file(Path(env_file).expanduser().resolve()))
    elif root is not None and (root / ".env").is_file():
        values.update(read_env_file(root / ".env"))
    values.update({key: os.environ[key] for key in SETTING_NAMES if key in os.environ})
    fallback = root.parent / "runtime_data" if root else Path.home() / ".local/share/evo_ma"
    chosen = data_dir or values.get("EVO_DATA_DIR") or fallback
    data_path = Path(chosen).expanduser().resolve()
    if root is not None and data_path.is_relative_to(root):
        raise ValueError("EVO_DATA_DIR must be outside the source repository")
    mode = values.get("EVO_MODE") or "real"
    if mode not in {"mock", "real"}:
        raise ValueError("EVO_MODE must be mock or real")
    provider = values.get("EVO_LLM_PROVIDER", "").lower()
    if provider and provider not in {"deepseek", "hkgai"}:
        raise ValueError("Only deepseek and hkgai are permitted runtime providers")
    try:
        timeout = float(values.get("EVO_LLM_TIMEOUT_S") or "30")
        tokens = int(values.get("EVO_LLM_MAX_OUTPUT_TOKENS") or "2048")
    except ValueError:
        raise ValueError("Invalid numeric model limits") from None
    if not 0 < timeout <= 3600 or not 1 <= tokens <= 131072:
        raise ValueError("Model limits are outside the accepted range")
    socket_path = values.get("EVO_CODE_RUNNER_SOCKET")
    if socket_path and not Path(socket_path).is_absolute():
        raise ValueError("EVO_CODE_RUNNER_SOCKET requires an absolute socket path")
    return Settings(
        data_dir=data_path, mode=mode, provider=provider,
        model=values.get("EVO_MODEL", ""), base_url=values.get("EVO_LLM_BASE_URL", ""),
        api_key=values.get("EVO_LLM_API_KEY", ""), timeout_s=timeout,
        max_output_tokens=tokens, code_runner_socket=Path(socket_path) if socket_path else None,
        team_role_launcher=Path(values["EVO_TEAM_ROLE_LAUNCHER"]) if values.get("EVO_TEAM_ROLE_LAUNCHER") else None,
        credential_provider=os.environ.get("EVO_LLM_CREDENTIAL_PROVIDER"),
    )
