"""HKGAI OpenAI-compatible JSON client verified against api1.hkgai.net."""

from __future__ import annotations

import json
import time
from urllib.parse import urlparse

import httpx

from evo_ma.contracts import Budget, ErrorInfo, ModelResult, ModelUsage, canonical_json
from .budgeted import validated_cache_usage
from .course import MODEL as COURSE_MODEL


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
        self.last_cache_usage = None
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
        usage = ModelUsage(calls=1)
        success = None
        self.last_model = self.model
        self.last_error = None
        self.last_content = None
        self.last_cache_usage = None
        try:
            payload = {"model": self.model, "messages": normalized, "response_format": {"type": "json_object"},
                       "max_tokens": self.max_output_tokens, "temperature": 0}
            if self.model == COURSE_MODEL:
                payload["chat_template_kwargs"] = {"enable_thinking": False}
            response = self._client.post(
                f"{self.base_url}/v1/chat/completions",
                json=payload,
            )
            response.raise_for_status()
            envelope = response.json()
            if not isinstance(envelope, dict):
                raise TypeError("Expected a response envelope.")
            reported = envelope.get("usage")
            _, self.last_cache_usage = validated_cache_usage(reported)
            if reported is not None:
                if not isinstance(reported, dict):
                    raise TypeError("Expected a usage object.")
                counts = {name: reported[name] for name in
                          ("prompt_tokens", "completion_tokens", "total_tokens")
                          if reported.get(name) is not None}
                if any(isinstance(count, bool) for count in counts.values()):
                    raise TypeError("Invalid token count.")
                try:
                    usage = ModelUsage(calls=1, **counts)
                except ValueError as exc:
                    raise TypeError("Invalid token count.") from exc
            if isinstance(envelope.get("model"), str) and envelope["model"]:
                self.last_model = envelope["model"]
            choices = envelope["choices"]
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                raise TypeError("Expected a model choice.")
            choice = choices[0]
            if choice.get("finish_reason") == "length":
                self.last_error = "output_truncated"
                error = ErrorInfo(code="BUDGET_EXCEEDED", message=ModelResult.OUTPUT_LIMIT_MESSAGE,
                                  recoverable=True)
            elif choice.get("finish_reason") != "stop":
                self.last_error = "unfinished"
                error = ErrorInfo(code="MODEL_ERROR", message="HKGAI did not return a finished completion.")
            else:
                raw = choice["message"]["content"]
                content = json.loads(raw) if isinstance(raw, str) else raw
                if not isinstance(content, dict):
                    raise ValueError("Expected a JSON object.")
                success = ModelResult(ok=True, content=content, usage=usage, provider="hkgai",
                                      model=self.last_model, elapsed_ms=(time.monotonic() - started) * 1000)
                self.last_content = success.content
        except httpx.TimeoutException:
            self.last_error = "timeout"
            error = ErrorInfo(code="TIMEOUT", message="HKGAI request timed out.", recoverable=True)
        except httpx.HTTPStatusError as exc:
            self.last_error = f"http_{exc.response.status_code}"
            error = ErrorInfo(code="MODEL_ERROR", message="HKGAI HTTP request was rejected.", recoverable=True)
        except httpx.HTTPError:
            self.last_error = "transport_error"
            error = ErrorInfo(code="MODEL_ERROR", message="HKGAI transport failed.", recoverable=True)
        except (KeyError, TypeError):
            self.last_error = "protocol_error"
            error = ErrorInfo(code="MODEL_ERROR", message="HKGAI response envelope failed validation.", recoverable=True)
        except (ValueError, RecursionError):
            self.last_error = "invalid_json"
            error = ErrorInfo(code="MODEL_ERROR", message="HKGAI request or JSON response failed validation.", recoverable=True)
        self.usage = ModelUsage(**{key: getattr(self.usage, key) + count
                                   for key, count in usage.model_dump().items()})
        if success is not None:
            return success
        return ModelResult(ok=False, error=error, usage=usage,
                           provider="hkgai", model=self.last_model, elapsed_ms=(time.monotonic() - started) * 1000)
