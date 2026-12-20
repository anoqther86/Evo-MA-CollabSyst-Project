"""Trusted local startup profiles; task JSON cannot select routes or budgets."""

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from evo_ma.config import Settings
from .budgeted import BudgetedModelClient, CallLimits

PROVIDERS = ("deepseek", "hkust-deepseek")
AGENT_VERSIONS = ("v1", "v2", "v3", "v4")
BUDGET_PROFILES = ("legacy", "paired-v2", "repair-v2", "experiment-v3", "experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42")
REPAIR_MAX_CALLS = 200
REPAIR_MAX_INPUT_BYTES = 128 * 1024
REPAIR_MAX_OUTPUT_TOKENS = 4096
REPAIR_MAX_RESERVED_TOKENS = REPAIR_MAX_CALLS * (REPAIR_MAX_INPUT_BYTES + REPAIR_MAX_OUTPUT_TOKENS + 512)
V3_MAX_CALLS = 124
V3_MAX_RESERVED_TOKENS = V3_MAX_CALLS * (REPAIR_MAX_INPUT_BYTES + REPAIR_MAX_OUTPUT_TOKENS + 512)
V4_MAX_CALLS = 150
V4_MAX_RESERVED_TOKENS = V4_MAX_CALLS * (REPAIR_MAX_INPUT_BYTES + REPAIR_MAX_OUTPUT_TOKENS + 512)
V4_REVIEWER_REPAIR_MAX_CALLS = 100
V4_REVIEWER_REPAIR_MAX_RESERVED_TOKENS = V4_REVIEWER_REPAIR_MAX_CALLS * (
    REPAIR_MAX_INPUT_BYTES + REPAIR_MAX_OUTPUT_TOKENS + 512)
RESEARCH_RECOVERY_V42_MAX_CALLS = 50
RESEARCH_RECOVERY_V42_MAX_RESERVED_TOKENS = RESEARCH_RECOVERY_V42_MAX_CALLS * (REPAIR_MAX_INPUT_BYTES + REPAIR_MAX_OUTPUT_TOKENS + 512)
APPLICATION_REPAIR_V4_MAX_CALLS = 150
APPLICATION_REPAIR_V4_MAX_RESERVED_TOKENS = APPLICATION_REPAIR_V4_MAX_CALLS * (
    REPAIR_MAX_INPUT_BYTES + REPAIR_MAX_OUTPUT_TOKENS + 512)
APPLICATION_V4_MAX_CALLS = 48
APPLICATION_V4_MAX_RESERVED_TOKENS = APPLICATION_V4_MAX_CALLS * (
    REPAIR_MAX_INPUT_BYTES + REPAIR_MAX_OUTPUT_TOKENS + 512)


def _repair_routes() -> dict:
    common = {"response_format": {"type": "json_object"}, "stream": False,
              "max_tokens": REPAIR_MAX_OUTPUT_TOKENS, "temperature": 0}
    return {
        "deepseek": {"base_url": "https://api.deepseek.com", "model": "deepseek-v4-pro",
                     "generation_parameters": {**common, "model": "deepseek-v4-pro", "thinking": {"type": "disabled"}}},
        "hkust-deepseek": {"base_url": "https://hkust.azure-api.net/hkust-genai/v1", "model": "deepseek/deepseek-v4-pro-0813",
                           "generation_parameters": {**common, "model": "deepseek/deepseek-v4-pro-0813", "reasoning": {"enabled": False}}},
    }


class CredentialBindingError(ValueError):
    """A safe, fixed startup error that never contains credential contents."""


@dataclass(frozen=True)
class TrustedProfile:
    provider: str
    agent_version: str
    budget_profile: str
    base_url: str
    model: str
    limits: CallLimits
    max_output_tokens: int
    ledger_filename: str
    timeout_s: float = 30.0

    def binding(self) -> dict | None:
        if self.budget_profile == "legacy":
            return None
        if self.budget_profile == "research-recovery-v42":
            return {"profile": "research-recovery-v42", "profile_revision": 1,
                    "routes": {"deepseek": _repair_routes()["deepseek"]},
                    "max_calls_by_agent": {"v4": RESEARCH_RECOVERY_V42_MAX_CALLS},
                    "max_calls_by_route": {"deepseek": RESEARCH_RECOVERY_V42_MAX_CALLS},
                    "max_calls": RESEARCH_RECOVERY_V42_MAX_CALLS,
                    "max_reserved_tokens": RESEARCH_RECOVERY_V42_MAX_RESERVED_TOKENS,
                    "max_input_bytes": REPAIR_MAX_INPUT_BYTES, "max_output_tokens": REPAIR_MAX_OUTPUT_TOKENS,
                    "timeout_s": 60.0, "generation_profile": "research-recovery-v42",
                    "allowed_roles": ["researcher", "reviewer"],
                    "budget_scope": "Research recommendation correctness and full human recovery; author, semantic critic, failures and repairs share 50 HTTP attempts"}
        if self.budget_profile == "application-repair-v4":
            return {"profile": "application-repair-v4", "profile_revision": 1,
                    "routes": {"deepseek": _repair_routes()["deepseek"]},
                    "max_calls_by_agent": {"v4": APPLICATION_REPAIR_V4_MAX_CALLS},
                    "max_calls_by_route": {"deepseek": APPLICATION_REPAIR_V4_MAX_CALLS},
                    "max_calls": APPLICATION_REPAIR_V4_MAX_CALLS,
                    "max_reserved_tokens": APPLICATION_REPAIR_V4_MAX_RESERVED_TOKENS,
                    "max_input_bytes": REPAIR_MAX_INPUT_BYTES, "max_output_tokens": REPAIR_MAX_OUTPUT_TOKENS,
                    "timeout_s": 60.0, "generation_profile": "application-repair-v4",
                    "allowed_roles": ["researcher", "reviewer"],
                    "budget_scope": "Application workflow repairs, generalization and human amendments; both roles, all failures and repairs share 150 calls"}
        if self.budget_profile == "application-v4":
            return {"profile": "application-v4", "profile_revision": 1,
                    "routes": {"deepseek": _repair_routes()["deepseek"]},
                    "max_calls_by_agent": {"v4": APPLICATION_V4_MAX_CALLS},
                    "max_calls_by_route": {"deepseek": APPLICATION_V4_MAX_CALLS},
                    "max_calls": APPLICATION_V4_MAX_CALLS,
                    "max_reserved_tokens": APPLICATION_V4_MAX_RESERVED_TOKENS,
                    "max_input_bytes": REPAIR_MAX_INPUT_BYTES, "max_output_tokens": REPAIR_MAX_OUTPUT_TOKENS,
                    "timeout_s": 60.0, "generation_profile": "application-v4",
                    "allowed_roles": ["researcher", "reviewer"],
                    "budget_scope": "Local coding application workflow evaluation; both roles, failures and repairs share 48 calls"}
        if self.budget_profile == "reviewer-repair-v4":
            return {"profile": "reviewer-repair-v4", "profile_revision": 1,
                    "routes": {"deepseek": _repair_routes()["deepseek"]},
                    "max_calls_by_agent": {"v4": V4_REVIEWER_REPAIR_MAX_CALLS},
                    "max_calls_by_route": {"deepseek": V4_REVIEWER_REPAIR_MAX_CALLS},
                    "max_calls": V4_REVIEWER_REPAIR_MAX_CALLS,
                    "max_reserved_tokens": V4_REVIEWER_REPAIR_MAX_RESERVED_TOKENS,
                    "max_input_bytes": REPAIR_MAX_INPUT_BYTES, "max_output_tokens": REPAIR_MAX_OUTPUT_TOKENS,
                    "timeout_s": 60.0, "generation_profile": "reviewer-repair-v4",
                    "allowed_roles": ["reviewer"],
                    "budget_scope": "Additional reviewer citation-repair development and good/bad report comparisons; failures and repairs share 100 calls"}
        if self.budget_profile == "experiment-v4":
            return {"profile": "experiment-v4", "profile_revision": 1,
                    "routes": {"deepseek": _repair_routes()["deepseek"]},
                    "max_calls_by_agent": {"v3": V4_MAX_CALLS, "v4": V4_MAX_CALLS},
                    "max_calls_by_route": {"deepseek": V4_MAX_CALLS},
                    "max_calls": V4_MAX_CALLS, "max_reserved_tokens": V4_MAX_RESERVED_TOKENS,
                    "max_input_bytes": REPAIR_MAX_INPUT_BYTES, "max_output_tokens": REPAIR_MAX_OUTPUT_TOKENS,
                    "timeout_s": 60.0, "generation_profile": "experiment-v4",
                    "budget_scope": "v4 development including v3 controls, failures and repairs; one shared 150-call cap"}
        if self.budget_profile == "experiment-v3":
            return {"profile": "experiment-v3", "profile_revision": 1,
                    "routes": _repair_routes(), "max_calls_by_agent": {"v2": 24, "v3": 100},
                    "max_calls_by_route": {"deepseek": 124, "hkust-deepseek": 10},
                    "max_calls": V3_MAX_CALLS, "max_reserved_tokens": V3_MAX_RESERVED_TOKENS,
                    "max_input_bytes": REPAIR_MAX_INPUT_BYTES, "max_output_tokens": REPAIR_MAX_OUTPUT_TOKENS,
                    "timeout_s": 60.0, "generation_profile": "experiment-v3",
                    "v2_budget_origin": {"prior_campaign": "repair-v2", "prior_http_calls": 76,
                                         "cumulative_authorized_calls": 100,
                                         "prior_ledger_sha256": "e017a064f149f6e85919f8d3d685c8266d08b836eff19db57bcef9b065ef7836"}}
        if self.budget_profile == "repair-v2":
            return {"profile": "repair-v2", "profile_revision": 1,
                    "routes": _repair_routes(), "max_calls_by_agent": {"v1": 100, "v2": 100},
                    "max_calls_by_route": {"deepseek": 20, "hkust-deepseek": 200},
                    "max_calls": REPAIR_MAX_CALLS, "max_reserved_tokens": REPAIR_MAX_RESERVED_TOKENS,
                    "max_input_bytes": REPAIR_MAX_INPUT_BYTES, "max_output_tokens": REPAIR_MAX_OUTPUT_TOKENS,
                    "timeout_s": 60.0, "generation_profile": "repair-v2"}
        return {"profile": "paired-v2", "profile_revision": 1, "provider": self.provider,
                "base_url": self.base_url, "model": self.model,
                "allowed_agent_versions": ["v1", "v2"], "max_output_tokens": self.max_output_tokens,
                "generation_profile": "paired-v2"}


def select_profile(provider: str = "deepseek", agent_version: str = "v1",
                   budget_profile: str = "legacy") -> TrustedProfile:
    if provider not in PROVIDERS or agent_version not in AGENT_VERSIONS or budget_profile not in BUDGET_PROFILES:
        raise ValueError("Unsupported trusted startup profile.")
    if budget_profile == "research-recovery-v42":
        if provider != "deepseek" or agent_version != "v4":
            raise ValueError("Research recovery v4.2 uses official DeepSeek and agent v4 only.")
        route = _repair_routes()[provider]
        return TrustedProfile(provider, agent_version, budget_profile, route["base_url"], route["model"],
                              CallLimits(max_calls=RESEARCH_RECOVERY_V42_MAX_CALLS,
                                         max_reserved_tokens=RESEARCH_RECOVERY_V42_MAX_RESERVED_TOKENS,
                                         max_input_bytes=REPAIR_MAX_INPUT_BYTES),
                              REPAIR_MAX_OUTPUT_TOKENS, "research-recovery-v42-pro.json", timeout_s=60.0)
    if budget_profile == "application-repair-v4":
        if provider != "deepseek" or agent_version != "v4":
            raise ValueError("Application repair v4 uses official DeepSeek and agent v4 only.")
        route = _repair_routes()[provider]
        return TrustedProfile(provider, agent_version, budget_profile, route["base_url"], route["model"],
                              CallLimits(max_calls=APPLICATION_REPAIR_V4_MAX_CALLS,
                                         max_reserved_tokens=APPLICATION_REPAIR_V4_MAX_RESERVED_TOKENS,
                                         max_input_bytes=REPAIR_MAX_INPUT_BYTES),
                              REPAIR_MAX_OUTPUT_TOKENS, "application-repair-v4-pro.json", timeout_s=60.0)
    if budget_profile == "application-v4":
        if provider != "deepseek" or agent_version != "v4":
            raise ValueError("Application v4 uses official DeepSeek and agent v4 only.")
        route = _repair_routes()[provider]
        return TrustedProfile(provider, agent_version, budget_profile, route["base_url"], route["model"],
                              CallLimits(max_calls=APPLICATION_V4_MAX_CALLS,
                                         max_reserved_tokens=APPLICATION_V4_MAX_RESERVED_TOKENS,
                                         max_input_bytes=REPAIR_MAX_INPUT_BYTES),
                              REPAIR_MAX_OUTPUT_TOKENS, "application-v4-pro.json", timeout_s=60.0)
    if budget_profile == "reviewer-repair-v4":
        if provider != "deepseek" or agent_version != "v4":
            raise ValueError("Reviewer repair v4 uses official DeepSeek and agent v4 only.")
        route = _repair_routes()[provider]
        return TrustedProfile(provider, agent_version, budget_profile, route["base_url"], route["model"],
                              CallLimits(max_calls=V4_REVIEWER_REPAIR_MAX_CALLS,
                                         max_reserved_tokens=V4_REVIEWER_REPAIR_MAX_RESERVED_TOKENS,
                                         max_input_bytes=REPAIR_MAX_INPUT_BYTES),
                              REPAIR_MAX_OUTPUT_TOKENS, "reviewer-repair-v4-pro-0813.json", timeout_s=60.0)
    if budget_profile == "experiment-v4":
        if provider != "deepseek" or agent_version not in {"v3", "v4"}:
            raise ValueError("Experiment v4 uses official DeepSeek and v3/v4 agents only.")
        route = _repair_routes()[provider]
        return TrustedProfile(provider, agent_version, budget_profile, route["base_url"], route["model"],
                              CallLimits(max_calls=V4_MAX_CALLS, max_reserved_tokens=V4_MAX_RESERVED_TOKENS,
                                         max_input_bytes=REPAIR_MAX_INPUT_BYTES),
                              REPAIR_MAX_OUTPUT_TOKENS, "experiment-v4-pro-0813.json", timeout_s=60.0)
    if agent_version == "v4":
        raise ValueError("Agent v4 requires experiment-v4.")
    if ((budget_profile == "experiment-v3" and agent_version not in {"v2", "v3"})
            or (budget_profile != "experiment-v3" and agent_version == "v3")):
        raise ValueError("Agent v3 requires experiment-v3; that campaign only compares v2 and v3.")
    if budget_profile == "experiment-v3":
        route = _repair_routes()[provider]
        return TrustedProfile(provider, agent_version, budget_profile, route["base_url"], route["model"],
                              CallLimits(max_calls=V3_MAX_CALLS, max_reserved_tokens=V3_MAX_RESERVED_TOKENS,
                                         max_input_bytes=REPAIR_MAX_INPUT_BYTES),
                              REPAIR_MAX_OUTPUT_TOKENS, "experiment-v3-pro-0813.json", timeout_s=60.0)
    if budget_profile == "legacy":
        if provider != "deepseek" or agent_version != "v1":
            raise ValueError("HKUST or agent v2 requires an explicit paired-v2 or repair-v2 profile.")
        return TrustedProfile(provider, agent_version, budget_profile, "https://api.deepseek.com",
                              "deepseek-v4-pro", CallLimits(), 1024, "deepseek-budget.json")
    if budget_profile == "repair-v2":
        route = _repair_routes()[provider]
        return TrustedProfile(provider, agent_version, budget_profile, route["base_url"], route["model"],
                              CallLimits(max_calls=REPAIR_MAX_CALLS, max_reserved_tokens=REPAIR_MAX_RESERVED_TOKENS,
                                         max_input_bytes=REPAIR_MAX_INPUT_BYTES),
                              REPAIR_MAX_OUTPUT_TOKENS, "repair-v2-pro-0813.json", timeout_s=60.0)
    if provider == "hkust-deepseek":
        return TrustedProfile(provider, agent_version, budget_profile,
                              "https://hkust.azure-api.net/hkust-genai/v1", "deepseek/deepseek-v4-pro-0813",
                              CallLimits(max_calls=24, max_reserved_tokens=160000), 2048,
                              "paired-v2-hkust-deepseek-pro-0813.json")
    return TrustedProfile(provider, agent_version, budget_profile, "https://api.deepseek.com",
                          "deepseek-v4-pro", CallLimits(max_calls=2, max_reserved_tokens=40000), 2048,
                          "paired-v2-direct-deepseek-pro-0813.json")


def bound_key(environment: Mapping[str, str], provider: str) -> str:
    if environment.get("EVO_LLM_CREDENTIAL_PROVIDER") != provider:
        raise CredentialBindingError("Credential source does not match --provider; use Invoke-RoleBWithKey.ps1 with the same provider.")
    key = environment.get("EVO_LLM_API_KEY", "")
    if not 8 <= len(key) <= 4096 or not all(33 <= ord(char) <= 126 for char in key):
        raise CredentialBindingError("API key is unavailable; run Set-RoleBKey.ps1 and use its credential helper.")
    return key


def build_client(profile: TrustedProfile, environment: Mapping[str, str], control_directory: Path,
                 *, transport=None, legacy_ledger_path: Path | None = None) -> BudgetedModelClient:
    if legacy_ledger_path is not None and profile.budget_profile != "legacy":
        raise ValueError("This campaign cannot override its persistent ledger path.")
    key = bound_key(environment, profile.provider)
    settings = Settings(data_dir=control_directory, mode="real", provider="deepseek",
                        model=profile.model, base_url=profile.base_url, api_key=key,
                        max_output_tokens=profile.max_output_tokens, timeout_s=profile.timeout_s)
    return BudgetedModelClient(settings, legacy_ledger_path or control_directory / profile.ledger_filename,
                              limits=profile.limits, transport=transport,
                              credential_provider=profile.provider, ledger_binding=profile.binding(),
                              generation_profile=profile.budget_profile,
                              agent_version=profile.agent_version)
