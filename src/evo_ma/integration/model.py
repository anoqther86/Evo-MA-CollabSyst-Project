"""One trusted project transport and one persistent allowance across team sessions."""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
from pathlib import Path

import httpx

from evo_ma.config import Settings
from evo_ma.contracts import Budget, ErrorInfo, ModelResult, ModelUsage, canonical_json
from evo_ma.providers.budgeted import BudgetedModelClient, BudgetLedger, CallLimits
from evo_ma.providers.hkgai import HKGAIModelClient
from evo_ma.runtime.store import atomic_json


class _SessionLedger(BudgetLedger):
    """Use B's reservation format, a process lock, and the framework's durable replace."""

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(self.path.suffix + ".lock").open("a+b") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def _check_limits(self, data: dict) -> None:
        # The original FENG campaign used a 30-call limit and a derived token ceiling.
        # BudgetLedger has checked the binding and holds the lock; reserve/finish
        # persists this upgrade together with its normal atomic ledger write.
        if (self.limits.max_calls is None and data.get("max_calls") == 30
                and type(data.get("max_reserved_tokens")) is int and data["max_reserved_tokens"] > 0):
            data.update(max_calls=None, max_reserved_tokens=None)
        super()._check_limits(data)

    def _write(self, data: dict) -> None:
        atomic_json(self.path, data)


class TrustedModelClient:
    """Explicit real mode; each attempt consumes one slot before any network I/O.

    All role instances and jobs for one authorized campaign must receive the same
    ledger path from the controller. HTTP redirects and transport retries are disabled.
    The default is uncapped. Explicit finite caps and route bindings are validated.
    """

    def __init__(self, settings: Settings, ledger_path: Path, *, max_calls: int | None = None,
                 transport: httpx.BaseTransport | None = None):
        if max_calls is not None and (type(max_calls) is not int or max_calls < 1):
            raise ValueError("An explicit integration model allowance must be a positive integer.")
        if settings.mode != "real" or not settings.api_key.strip() or not settings.model.strip():
            raise ValueError("Real mode, a configured model and its project credential are required.")
        self.settings = settings
        self._transport = transport
        self.last_transport_error: str | None = None
        self.usage = ModelUsage()
        base = settings.base_url.rstrip("/")
        limits = CallLimits(max_calls=max_calls, max_input_bytes=256 * 1024,
                            max_reserved_tokens=(max_calls * (256 * 1024 + settings.max_output_tokens + 512)
                                                if max_calls is not None else None))
        self.ledger = _SessionLedger(Path(ledger_path), limits, {
            "profile": "feng-integration", "provider": settings.provider,
            "model": settings.model, "base_url": base,
        })
        self._deepseek = None
        if settings.provider == "hkgai":
            if base not in {"https://api1.hkgai.net", "https://api1.hkgai.net/v1"}:
                raise ValueError("Expected the authorized HKGAI course gateway.")
        elif settings.provider == "deepseek":
            self._deepseek = BudgetedModelClient(
                settings, Path(ledger_path), limits=limits, ledger_binding=self.ledger.binding,
                transport=transport,
            )
            self._deepseek.ledger = self.ledger
        else:
            raise ValueError("Only DeepSeek and HKGAI are supported.")

    def _failure(self, code, message, *, calls=0):
        return ModelResult(ok=False, provider=self.settings.provider, model=self.settings.model,
                           usage=ModelUsage(calls=calls), error=ErrorInfo(code=code, message=message))

    @property
    def last_output_truncated(self) -> bool:
        return self.last_transport_error == "output_truncated"

    def generate_json(self, messages: list[dict], schema: dict, budget: Budget) -> ModelResult:
        self.last_transport_error = None
        if budget.steps_remaining <= 0 or budget.remaining_seconds <= 0:
            return self._failure("BUDGET_EXCEEDED", "Role budget exhausted.")
        normalized = [{"role": item["role"], "content": item["content"] if isinstance(item["content"], str)
                       else canonical_json(item["content"])} for item in messages]
        if self._deepseek is not None:
            result = self._deepseek.generate_json(normalized, schema, budget)
            self.usage = self._deepseek.usage
            return result

        size = len(canonical_json([normalized, schema]).encode("utf-8"))
        if size > self.ledger.limits.max_input_bytes:
            return self._failure("BUDGET_EXCEEDED", "Model input exceeds the byte limit.")
        try:
            reservation = self.ledger.reserve(size + self.settings.max_output_tokens + 512,
                                              "hkgai", self.settings.model)
        except (OSError, ValueError, TypeError):
            return self._failure("BUDGET_EXCEEDED", "Shared model-call ledger unavailable or exhausted.")

        # No catch-all retry: a lost response can still incur a charge.
        timeout = min(self.settings.timeout_s, budget.remaining_seconds)
        with httpx.Client(headers={"Authorization": "Bearer " + self.settings.api_key},
                          transport=self._transport, timeout=timeout,
                          follow_redirects=False, trust_env=False) as http:
            client = HKGAIModelClient(base_url="https://api1.hkgai.net", model=self.settings.model,
                                      api_key=self.settings.api_key, max_output_tokens=self.settings.max_output_tokens,
                                      client=http)
            try:
                result = client.generate_json(normalized, schema, budget)
            except (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
                result = self._failure("MODEL_ERROR", "Malformed provider response.", calls=1)
        self.usage = ModelUsage(**{key: getattr(self.usage, key) + amount
                                   for key, amount in result.usage.model_dump().items()})
        self.last_transport_error = client.last_error
        status = "ok" if result.ok else (client.last_error or result.error.code)
        # A reserved, uncompleted entry remains charged if the process is interrupted.
        self.ledger.finish(reservation, status, result.usage if result.usage.total_tokens else None,
                           result.model if result.ok else None, cache_usage=client.last_cache_usage)
        return result
