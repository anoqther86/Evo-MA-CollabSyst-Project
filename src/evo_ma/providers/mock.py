"""Deterministic model doubles. No network client is constructed here."""

from __future__ import annotations

from collections import deque
from copy import deepcopy
from typing import Any, Iterable

from evo_ma.contracts import Budget, ErrorInfo, ModelResult, ModelUsage


class MockModelClient:
    """Return explicitly supplied JSON values in order, without paid calls.

    An exhausted response queue is an error rather than invented model output.
    A new client should be constructed for each isolated role execution.
    """

    def __init__(self, responses: Iterable[dict[str, Any] | ModelResult] = ()) -> None:
        self._responses = deque(deepcopy(list(responses)))
        self.calls = 0
        self.usage = ModelUsage()

    def generate_json(
        self, messages: list[dict[str, Any]], schema: dict[str, Any], budget: Budget
    ) -> ModelResult:
        del messages, schema  # Mock output is data, never interpreted as instructions.
        if budget.steps_remaining <= 0 or budget.remaining_seconds <= 0:
            return ModelResult(
                ok=False,
                error=ErrorInfo(code="BUDGET_EXCEEDED", message="Mock model budget exhausted."),
            )
        self.calls += 1
        self.usage = ModelUsage(calls=self.calls)
        if not self._responses:
            return ModelResult(
                ok=False,
                error=ErrorInfo(code="MODEL_ERROR", message="No mock model response remains."),
                usage=ModelUsage(calls=1),
            )
        response = self._responses.popleft()
        if isinstance(response, ModelResult):
            return response.model_copy(update={"provider": "mock", "model": "mock"}, deep=True)
        return ModelResult(ok=True, content=response, usage=ModelUsage(calls=1))


class UnconfiguredModelClient:
    """Explicit first-stage placeholder for an allowed real provider.

    This class intentionally has no HTTP transport or fallback. Real API
    validation is a later acceptance gate; setting a key does not enable it.
    """

    def __init__(self, provider: str, model: str = "") -> None:
        if provider not in {"deepseek", "hkgai"}:
            raise ValueError("Only deepseek and hkgai are permitted real providers.")
        self.provider = provider
        self.model = model or "unconfigured"
        self.usage = ModelUsage()

    def generate_json(
        self, messages: list[dict[str, Any]], schema: dict[str, Any], budget: Budget
    ) -> ModelResult:
        del messages, schema, budget
        return ModelResult(
            ok=False,
            error=ErrorInfo(
                code="MODEL_ERROR",
                message="Real provider transport is not enabled in the A0-A6 scaffold.",
            ),
            provider=self.provider,
            model=self.model,
        )
