"""HKGAI OpenAI-compatible JSON client verified against api1.hkgai.net."""

from __future__ import annotations

import json
import time
from urllib.parse import urlparse

import httpx

from evo_ma.contracts import Budget, ErrorInfo, ModelResult, ModelUsage, canonical_json


class HKGAIModelClient:
    def __init__(self, *, base_url: str, api_key: str, model: str,
                 timeout_s: float = 30.0, max_output_tokens: int = 2048,
                 client: httpx.Client | None = None) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.query or parsed.fragment:
            raise ValueError("HKGAI base_url must be a trusted HTTPS origin.")
        if not api_key or not model:
            raise ValueError("HKGAI API key and model are required.")
        self.base_url, self.model = base_url.rstrip("/"), model
        self.last_model = model
        self.last_error = None
        self.last_content = None
        self.max_output_tokens = max_output_tokens
        self._client = client or httpx.Client(
            timeout=timeout_s, headers={"Authorization": f"Bearer {api_key}"}
        )
        self.usage = ModelUsage()

    def generate_json(self, messages: list[dict], schema: dict, budget: Budget) -> ModelResult:
        if budget.steps_remaining <= 0 or budget.remaining_seconds <= 0:
            return ModelResult(ok=False, error=ErrorInfo(code="BUDGET_EXCEEDED", message="Model budget exhausted."),
                               provider="hkgai", model=self.model)
        started = time.monotonic()
        normalized = [{"role": item["role"], "content": item["content"] if isinstance(item["content"], str)
                       else canonical_json(item["content"])} for item in messages]
        normalized.insert(0, {
            "role": "system",
            "content": "Return only one valid JSON object matching this JSON Schema: " + canonical_json(schema),
        })
        try:
            response = self._client.post(
                f"{self.base_url}/v1/chat/completions",
                json={"model": self.model, "messages": normalized,
                      "response_format": {"type": "json_object"},
                      "max_tokens": self.max_output_tokens, "temperature": 0},
            )
            response.raise_for_status()
            envelope = response.json()
            raw = envelope["choices"][0]["message"]["content"]
            content = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(content, dict):
                raise ValueError("Model JSON response is not an object.")
            self.last_content = content
            reported = envelope.get("usage") or {}
            usage = ModelUsage(calls=1, prompt_tokens=int(reported.get("prompt_tokens") or 0),
                               completion_tokens=int(reported.get("completion_tokens") or 0),
                               total_tokens=int(reported.get("total_tokens") or 0))
            self.usage = ModelUsage(
                calls=self.usage.calls + 1,
                prompt_tokens=self.usage.prompt_tokens + usage.prompt_tokens,
                completion_tokens=self.usage.completion_tokens + usage.completion_tokens,
                total_tokens=self.usage.total_tokens + usage.total_tokens,
            )
            self.last_model = str(envelope.get("model") or self.model)
            self.last_error = None
            return ModelResult(ok=True, content=content, usage=usage, provider="hkgai",
                               model=self.last_model,
                               elapsed_ms=(time.monotonic() - started) * 1000)
        except httpx.TimeoutException:
            self.last_content = None
            self.last_error = "timeout"
            error = ErrorInfo(code="TIMEOUT", message="HKGAI request timed out.", recoverable=True)
        except httpx.HTTPStatusError as exc:
            self.last_content = None
            self.last_error = f"http_{exc.response.status_code}"
            error = ErrorInfo(code="MODEL_ERROR", message="HKGAI HTTP request was rejected.", recoverable=True)
        except httpx.HTTPError:
            self.last_content = None
            self.last_error = "transport_error"
            error = ErrorInfo(code="MODEL_ERROR", message="HKGAI transport failed.", recoverable=True)
        except (KeyError, TypeError):
            self.last_content = None
            self.last_error = "protocol_error"
            error = ErrorInfo(code="MODEL_ERROR", message="HKGAI response envelope failed validation.", recoverable=True)
        except (ValueError, json.JSONDecodeError):
            self.last_content = None
            self.last_error = "invalid_json"
            error = ErrorInfo(code="MODEL_ERROR", message="HKGAI request or JSON response failed validation.", recoverable=True)
        self.usage = self.usage.model_copy(update={"calls": self.usage.calls + 1})
        return ModelResult(ok=False, error=error, usage=ModelUsage(calls=1), provider="hkgai",
                           model=self.model, elapsed_ms=(time.monotonic() - started) * 1000)
