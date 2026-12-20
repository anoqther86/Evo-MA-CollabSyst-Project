"""Explicit, bounded DeepSeek/HKGAI transport for trusted role startup."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
import time
import uuid

import httpx

from evo_ma.config import Settings
from evo_ma.contracts import Budget, ErrorInfo, ModelResult, ModelUsage, canonical_json


DEEPSEEK_MODELS = frozenset({"deepseek-flash", "deepseek-v4-pro"})
HKUST_MODELS = frozenset({
    "deepseek/deepseek-v4-flash", "deepseek/deepseek-v4-flash-0731",
    "deepseek/deepseek-v4-pro", "deepseek/deepseek-v4-pro-0813",
})
CAMPAIGN_PROFILES = frozenset({"repair-v2", "experiment-v3", "experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42"})
CACHE_TELEMETRY_PROFILES = frozenset({"experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42", "team"})


def validated_cache_usage(raw_usage) -> tuple[dict, dict]:
    """Keep optional cache telemetry independent of ordinary token accounting.

    Missing values remain unknown. Never infer a miss count from a hit count, or
    accept bools, strings, negatives, contradictory totals, or arbitrary provider
    text. This makes these diagnostics safe to persist and expose to evaluators.
    """
    provider_usage = {}
    result = {"status": "unknown", "hit_tokens": None, "miss_tokens": None,
              "cached_tokens": None, "prompt_tokens": None}
    if not isinstance(raw_usage, dict):
        return provider_usage, result
    for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
        value = raw_usage.get(name)
        if type(value) is int and value >= 0:
            provider_usage[name] = value
    fields = {"hit_tokens": raw_usage.get("prompt_cache_hit_tokens"),
              "miss_tokens": raw_usage.get("prompt_cache_miss_tokens")}
    present = {"hit_tokens": "prompt_cache_hit_tokens" in raw_usage,
               "miss_tokens": "prompt_cache_miss_tokens" in raw_usage}
    details = raw_usage.get("prompt_tokens_details")
    present["cached_tokens"] = isinstance(details, dict) and "cached_tokens" in details
    fields["cached_tokens"] = details.get("cached_tokens") if isinstance(details, dict) else None
    invalid = any(present[name] and (type(value) is not int or value < 0)
                  for name, value in fields.items())
    for name, value in fields.items():
        if present[name] and type(value) is int and value >= 0:
            if name == "cached_tokens":
                provider_usage["prompt_tokens_details"] = {"cached_tokens": value}
            else:
                provider_usage["prompt_cache_" + name] = value
    prompt = provider_usage.get("prompt_tokens")
    result["prompt_tokens"] = prompt
    observed = [value for name, value in fields.items() if present[name]]
    if not observed:
        return provider_usage, result
    if prompt is None:
        invalid = True
    if not invalid:
        hit, miss, cached = (fields[name] for name in ("hit_tokens", "miss_tokens", "cached_tokens"))
        invalid = (any(value > prompt for value in observed)
                   or (hit is not None and miss is not None and hit + miss > prompt)
                   or (hit is not None and cached is not None and hit != cached)
                   or (miss is not None and cached is not None and miss + cached > prompt))
    if invalid:
        result["status"] = "invalid"
        return provider_usage, result
    result.update(fields)
    complete = fields["hit_tokens"] is not None and fields["miss_tokens"] is not None
    result["status"] = "known" if complete and fields["hit_tokens"] + fields["miss_tokens"] == prompt else "partial"
    return provider_usage, result


@dataclass(frozen=True)
class CallLimits:
    max_calls: int | None = 6
    max_reserved_tokens: int | None = 40000
    max_input_bytes: int = 24000

    def __post_init__(self):
        values = [self.max_input_bytes]
        values.extend(limit for limit in (self.max_calls, self.max_reserved_tokens) if limit is not None)
        for value in values:
            if type(value) is not int or value < 1:
                raise ValueError("Call limits must be positive integers.")


class BudgetLedger:
    """Single-machine atomic reservations, retained on errors and process crashes.

    A lock left after an interrupted writer causes a closed failure until the
    developer verifies the owner has stopped. Never silently remove such a lock.
    The token reservation is a conservative estimate, not a currency guarantee.
    """

    def __init__(self, path: Path, limits: CallLimits, binding: dict | None = None):
        self.path = Path(path)
        self.limits = limits
        self.binding = json.loads(canonical_json(binding))

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock = self.path.with_suffix(self.path.suffix + ".lock")
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            os.write(descriptor, str(os.getpid()).encode("ascii"))
            yield
        finally:
            os.close(descriptor)
            lock.unlink()

    def _binding_matches(self, data, finishing):
        return data.get("binding") == self.binding

    def _read(self, *, finishing=None) -> dict:
        if self.path.is_symlink():
            raise ValueError("Invalid budget ledger file.")
        if not self.path.exists():
            data = {"version": 1, "calls": [], "max_calls": self.limits.max_calls,
                    "max_reserved_tokens": self.limits.max_reserved_tokens}
            if self.binding is not None:
                data["binding"] = self.binding
            return data
        if self.limits.max_calls is not None and self.path.stat().st_size > 1024 * 1024:
            raise ValueError("Invalid budget ledger file.")
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("calls"), list):
            raise ValueError("Invalid budget ledger structure.")
        if not self._binding_matches(data, finishing):
            raise ValueError("Existing ledger route/profile binding differs from startup.")
        self._check_limits(data)
        for call in data["calls"]:
            if not isinstance(call, dict) or type(call.get("reserved_tokens")) is not int or call["reserved_tokens"] < 1:
                raise ValueError("Invalid reservation in budget ledger.")
            if self.binding and self.binding.get("profile") in CAMPAIGN_PROFILES:
                self._campaign_identity(call.get("provider"), call.get("model"), call.get("metadata"))
        return data

    def _check_limits(self, data: dict) -> None:
        if ("max_calls" not in data or "max_reserved_tokens" not in data
                or data["max_calls"] != self.limits.max_calls
                or data["max_reserved_tokens"] != self.limits.max_reserved_tokens):
            raise ValueError("Existing ledger limits differ from startup limits.")

    def _campaign_identity(self, provider: str, model: str, metadata: dict | None) -> tuple[str, str]:
        """Validate the identities used by campaign quotas before counting them."""
        if not isinstance(metadata, dict) or provider != "deepseek":
            raise ValueError("Repair campaign requires bound request metadata.")
        version, route = metadata.get("agent_version"), metadata.get("provider_route")
        binding = self.binding
        if not isinstance(version, str) or version not in binding["max_calls_by_agent"]:
            raise ValueError("Unknown campaign agent version.")
        if not isinstance(route, str) or route not in binding["routes"]:
            raise ValueError("Unknown campaign provider route.")
        expected = binding["routes"][route]
        if model != expected["model"] or metadata.get("generation_parameters") != expected["generation_parameters"]:
            raise ValueError("Campaign model or generation parameters differ from the fixed profile.")
        return version, route

    def _write(self, data: dict) -> None:
        descriptor, name = tempfile.mkstemp(prefix=".budget-", dir=self.path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)

    @staticmethod
    def _charged_tokens(call: dict) -> int:
        usage = call.get("usage")
        if call.get("status") == "ok" and isinstance(usage, dict):
            names = ("prompt_tokens", "completion_tokens", "total_tokens")
            if (all(type(usage.get(name)) is int and usage[name] >= 0 for name in names)
                    and usage["total_tokens"] > 0
                    and usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"]):
                return usage["total_tokens"]
        return call["reserved_tokens"]

    def reserve(self, reserved_tokens: int, provider: str, model: str, metadata: dict | None = None) -> str:
        if type(reserved_tokens) is not int or reserved_tokens < 1:
            raise ValueError("Reservation must be a positive integer.")
        with self._locked():
            data = self._read()
            if self.binding and self.binding.get("profile") in CAMPAIGN_PROFILES:
                version, route = self._campaign_identity(provider, model, metadata)
                # All attempts count, including HTTP errors, timeouts and crashes.
                # Both platforms reserve against this same locked file.
                version_calls = sum(call["metadata"]["agent_version"] == version for call in data["calls"])
                route_calls = sum(call["metadata"]["provider_route"] == route for call in data["calls"])
                if (version_calls >= self.binding["max_calls_by_agent"][version]
                        or route_calls >= self.binding["max_calls_by_route"][route]):
                    raise ValueError("Persistent campaign version or route quota exhausted.")
            if self.limits.max_calls is not None and len(data["calls"]) >= self.limits.max_calls:
                raise ValueError("Persistent model-call budget exhausted.")
            if self.limits.max_reserved_tokens is not None:
                reserved = sum(self._charged_tokens(call) for call in data["calls"])
                if reserved + reserved_tokens > self.limits.max_reserved_tokens:
                    raise ValueError("Persistent model-call budget exhausted.")
            request_id = uuid.uuid4().hex
            data["calls"].append({"request_id": request_id, "provider": provider,
                                  "model": model, "reserved_tokens": reserved_tokens,
                                  "reserved_at_utc": datetime.now(timezone.utc).isoformat(),
                                  "status": "reserved", "usage": None})
            if metadata is not None:
                data["calls"][-1]["metadata"] = json.loads(canonical_json(metadata))
            self._write(data)
            return request_id

    def finish(self, request_id: str, status: str, usage: ModelUsage | None,
               reported_model: str | None = None, reasoning_tokens: int | None = None,
               provider_usage: dict | None = None, cache_usage: dict | None = None,
               timeout_phase: str | None = None) -> None:
        with self._locked():
            data = self._read(finishing=request_id)
            for call in data["calls"]:
                if call["request_id"] == request_id:
                    call["status"] = status
                    call["usage"] = usage.model_dump() if usage is not None else None
                    call["reported_model"] = reported_model
                    if reasoning_tokens is not None:
                        call["reasoning_tokens"] = reasoning_tokens
                    if provider_usage is not None:
                        call["provider_usage"] = provider_usage
                    if cache_usage is not None:
                        call["cache_usage"] = cache_usage
                    if timeout_phase is not None:
                        call["timeout_phase"] = timeout_phase
                    call["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
                    self._write(data)
                    return
            raise ValueError("Missing budget reservation.")


class BudgetedModelClient:
    """Existing ModelClient protocol with no fallback and one HTTP attempt/call."""

    def __init__(self, settings: Settings, ledger_path: Path, *,
                 limits: CallLimits | None = None,
                 transport: httpx.BaseTransport | None = None,
                 approved_hkgai_models: tuple[str, ...] = (),
                 credential_provider: str | None = None,
                 ledger_binding: dict | None = None,
                 generation_profile: str = "legacy", agent_version: str | None = None):
        if settings.mode != "real" or not settings.api_key.strip():
            raise ValueError("Real startup and a configured API key are required.")
        max_tokens = 8192 if generation_profile == "team" else 4096
        if not 0 < settings.timeout_s <= 120 or not 1 <= settings.max_output_tokens <= max_tokens:
            raise ValueError(f"This profile requires timeout <=120s and output <={max_tokens} tokens.")
        base = settings.base_url.rstrip("/")
        self.direct_deepseek = base in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}
        if settings.provider == "deepseek" and self.direct_deepseek:
            self.provider_route = "deepseek"
            allowed = DEEPSEEK_MODELS
            self.auth_header = "Authorization"
            self.auth_value = "Bearer " + settings.api_key
        elif settings.provider == "deepseek" and base == "https://hkust.azure-api.net/hkust-genai/v1":
            self.provider_route = "hkust-deepseek"
            allowed = HKUST_MODELS
            self.auth_header = "api-key"
            self.auth_value = settings.api_key
        elif settings.provider == "hkgai" and base == "https://studio-api.hkchat.app/models/v1":
            self.provider_route = "hkgai"
            allowed = frozenset(approved_hkgai_models)
            if any(not model.lower().startswith("hkgai") for model in allowed):
                raise ValueError("HKGAI model IDs require a verified HKGAI deployment name.")
            self.auth_header = "Authorization"
            self.auth_value = "Bearer " + settings.api_key
        else:
            raise ValueError("Provider endpoint is not in the verified local allowlist.")
        if settings.model not in allowed:
            raise ValueError("Model is not approved for the configured provider endpoint.")
        if credential_provider is not None and credential_provider != self.provider_route:
            raise ValueError("Credential provider does not match the selected endpoint.")
        if generation_profile not in {"legacy", "team", "paired-v2", *CAMPAIGN_PROFILES}:
            raise ValueError("Unknown generation profile.")
        if generation_profile == "team" and (credential_provider != "deepseek" or not self.direct_deepseek
                                             or not ledger_binding):
            raise ValueError("A live DeepSeek team requires the official bound credential and ledger.")
        allowed_versions = ({"v4"} if generation_profile in {"reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42"} else
                            {"v3", "v4"} if generation_profile == "experiment-v4" else
                            {"v2", "v3"} if generation_profile == "experiment-v3" else {"v1", "v2"})
        if generation_profile not in {"legacy", "team"} and (credential_provider is None or agent_version not in allowed_versions
                                                  or ledger_binding is None or self.provider_route == "hkgai"):
            raise ValueError("Paired evaluation requires a bound provider, agent version, and ledger.")
        if generation_profile in CAMPAIGN_PROFILES and ledger_binding.get("profile") != generation_profile:
            raise ValueError("Evaluation requires its fixed campaign binding.")
        self.settings = settings
        self.endpoint = base + "/chat/completions"
        self.limits = limits or CallLimits()
        self.ledger = BudgetLedger(ledger_path, self.limits, ledger_binding)
        self.generation_profile = generation_profile
        self.agent_version = agent_version
        self.transport = transport
        self.usage = ModelUsage()
        self.cache_usage = []
        self.last_transport_error: str | None = None
        self.last_timeout_phase: str | None = None
        if generation_profile in CAMPAIGN_PROFILES:
            binding = self.ledger.binding
            if (self.limits.max_calls != binding.get("max_calls")
                    or self.limits.max_reserved_tokens != binding.get("max_reserved_tokens")
                    or self.limits.max_input_bytes != binding.get("max_input_bytes")
                    or settings.timeout_s != binding.get("timeout_s")
                    or base != binding["routes"][self.provider_route]["base_url"]):
                raise ValueError("Repair startup limits or endpoint differ from the fixed campaign.")
            self.ledger._campaign_identity(settings.provider, settings.model,
                                           {"agent_version": agent_version, "provider_route": self.provider_route,
                                            "generation_parameters": self.generation_parameters()})

    def generation_parameters(self) -> dict:
        """Exact nonsecret generation parameters sent; prompts/auth are excluded."""
        parameters = {"model": self.settings.model, "response_format": {"type": "json_object"},
                      "stream": False, "max_tokens": self.settings.max_output_tokens}
        if self.direct_deepseek:
            parameters["thinking"] = {"type": "disabled"}
        if self.generation_profile in {"team", "paired-v2", *CAMPAIGN_PROFILES}:
            parameters["temperature"] = 0
            if self.provider_route == "hkust-deepseek":
                # OpenRouter documents this field; HKUST forwarding still needs
                # an integration probe. Never silently remove it and retry.
                parameters["reasoning"] = {"enabled": False}
        return parameters

    def _error(self, code: str, message: str, started: float,
               usage: ModelUsage | None = None, *, recoverable=False) -> ModelResult:
        return ModelResult(ok=False, error=ErrorInfo(code=code, message=message, recoverable=recoverable),
                           provider=self.settings.provider, model=self.settings.model,
                           usage=usage or ModelUsage(), elapsed_ms=(time.monotonic() - started) * 1000)

    def generate_json(self, messages: list[dict], schema: dict, budget: Budget) -> ModelResult:
        self.last_transport_error = None
        self.last_timeout_phase = None
        started = time.monotonic()
        if budget.steps_remaining <= 0 or budget.remaining_seconds <= 0:
            return self._error("BUDGET_EXCEEDED", "Role budget exhausted.", started)
        try:
            formatted = [{"role": "system", "content": "Return exactly one JSON object matching this schema.\n" + canonical_json(schema)}, *messages]
            input_bytes = len(canonical_json(formatted).encode("utf-8"))
            if input_bytes > self.limits.max_input_bytes:
                return self._error("BUDGET_EXCEEDED", "Model input exceeds the local byte cap.", started)
            request_id = self.ledger.reserve(input_bytes + self.settings.max_output_tokens + 512,
                                             self.settings.provider, self.settings.model,
                                             {"agent_version": self.agent_version,
                                              "provider_route": self.provider_route,
                                              "generation_parameters": self.generation_parameters()})
        except (OSError, ValueError, TypeError):
            return self._error("BUDGET_EXCEEDED", "Model ledger unavailable, inconsistent, or exhausted.", started)
        usage = ModelUsage(calls=1)
        reported_usage = None
        reported_model = None
        reasoning_tokens = None
        provider_usage, cache_usage = validated_cache_usage(None)
        status = "unknown"
        timeout_phase = None
        self.usage = ModelUsage(calls=self.usage.calls + 1,
                                prompt_tokens=self.usage.prompt_tokens,
                                completion_tokens=self.usage.completion_tokens,
                                total_tokens=self.usage.total_tokens)
        payload = {**self.generation_parameters(), "messages": formatted}
        timeout = min(self.settings.timeout_s, budget.remaining_seconds)
        try:
            with httpx.Client(transport=self.transport, timeout=timeout, follow_redirects=False,
                              trust_env=False) as client:
                with client.stream("POST", self.endpoint, json=payload,
                                   headers={self.auth_header: self.auth_value}) as response:
                    if response.status_code != 200:
                        self.last_transport_error = f"http_{response.status_code}"
                        status = self.last_transport_error if self.generation_profile == "team" else "http_error"
                        return self._error("MODEL_ERROR", f"Provider HTTP status {response.status_code}; no retry performed.", started, usage)
                    body = bytearray()
                    for chunk in response.iter_bytes(chunk_size=16384):
                        if time.monotonic() - started >= timeout:
                            raise TimeoutError
                        body.extend(chunk)
                        if len(body) > 256 * 1024:
                            raise ValueError("Provider response exceeds size limit.")
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("Expected a response object.")
            if isinstance(data.get("model"), str) and 0 < len(data["model"]) <= 128:
                reported_model = data["model"]
            raw_usage = data.get("usage", {})
            if self.generation_profile in CACHE_TELEMETRY_PROFILES:
                provider_usage, cache_usage = validated_cache_usage(raw_usage)
            if isinstance(raw_usage, dict):
                details = raw_usage.get("completion_tokens_details")
                if isinstance(details, dict) and type(details.get("reasoning_tokens")) is int and details["reasoning_tokens"] >= 0:
                    reasoning_tokens = details["reasoning_tokens"]
            if (isinstance(raw_usage, dict)
                    and all(type(raw_usage.get(name)) is int and raw_usage[name] >= 0
                            for name in ("prompt_tokens", "completion_tokens", "total_tokens"))
                    and raw_usage["total_tokens"] > 0
                    and raw_usage["total_tokens"] == raw_usage["prompt_tokens"] + raw_usage["completion_tokens"]):
                usage = ModelUsage(calls=1, **{name: raw_usage[name] for name in
                                   ("prompt_tokens", "completion_tokens", "total_tokens")})
                reported_usage = usage
                self.usage = ModelUsage(calls=self.usage.calls,
                                        prompt_tokens=self.usage.prompt_tokens + usage.prompt_tokens,
                                        completion_tokens=self.usage.completion_tokens + usage.completion_tokens,
                                        total_tokens=self.usage.total_tokens + usage.total_tokens)
            choice = data["choices"][0]
            if self.generation_profile == "team" and isinstance(choice, dict) and choice.get("finish_reason") == "length":
                self.last_transport_error = status = "output_truncated"
                return self._error("BUDGET_EXCEEDED", ModelResult.OUTPUT_LIMIT_MESSAGE, started, usage, recoverable=True)
            if not isinstance(choice, dict) or choice.get("finish_reason") != "stop":
                raise ValueError("Model response did not complete normally.")
            if self.generation_profile == "team":
                from .team_json import decode, InvalidTeamJSON
                try:
                    content = decode(choice["message"]["content"])
                except InvalidTeamJSON as exc:
                    self.last_transport_error = status = exc.status
                    return self._error("MODEL_ERROR", exc.status, started, usage, recoverable=True)
            else:
                content = json.loads(choice["message"]["content"])
            if not isinstance(content, dict):
                raise ValueError("Expected a JSON object.")
            canonical_json(content)
            status = "ok"
            return ModelResult(ok=True, content=content, usage=usage,
                               provider=self.settings.provider, model=self.settings.model,
                               elapsed_ms=(time.monotonic() - started) * 1000)
        except (httpx.TimeoutException, TimeoutError) as exc:
            self.last_transport_error = "timeout"
            self.last_timeout_phase = timeout_phase = type(exc).__name__
            status = "timeout" if self.generation_profile == "team" else "timeout_unknown_charge"
            return self._error("TIMEOUT", "Provider request timed out; reservation retained.", started, usage)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError, RecursionError) as exc:
            self.last_transport_error = "transport_error" if isinstance(exc,httpx.HTTPError) else "invalid_json"
            status = "invalid_or_failed_response"
            return self._error("MODEL_ERROR", "Provider request failed or returned invalid JSON; reservation retained.", started, usage)
        finally:
            if self.generation_profile in CACHE_TELEMETRY_PROFILES:
                self.cache_usage.append({"request_id": request_id, "status": status,
                                         "provider_usage": provider_usage, "cache_usage": cache_usage})
            try:
                self.ledger.finish(request_id, status, reported_usage, reported_model, reasoning_tokens,
                                   provider_usage if self.generation_profile in CACHE_TELEMETRY_PROFILES else None,
                                   cache_usage if self.generation_profile in CACHE_TELEMETRY_PROFILES else None,
                                   timeout_phase)
            except (OSError, ValueError, TypeError, KeyError):
                # The durable reservation still prevents a silent budget refund.
                pass
