"""One HTTP attempt per numbered receipt, bound to the course assessment gateway."""
import json
import os
import time
from pathlib import Path

import httpx

from evo_ma.contracts import ErrorInfo, ModelResult, ModelUsage, canonical_json
from .budgeted import validated_cache_usage
from .profiles import bound_key


ENDPOINT = "https://api1.hkgai.net/v1/chat/completions"
MODEL = "t2_hkgai-v3_fp8_1m_e10"
MAX_OUTPUT_TOKENS = 8192


class Client:
    model = MODEL

    def __init__(self, directory, max_calls, key, transport=None, *, seconds=540):
        if type(max_calls) is not int or max_calls < 1 or not key or seconds <= 0:
            raise ValueError("Expected a course credential, a positive attempt budget and a deadline.")
        self.receipts = Path(directory) / "provider"
        self.receipts.mkdir(parents=True, exist_ok=True)
        self.limit = max_calls
        self.calls = len(list(self.receipts.glob("attempt-*.json")))
        self._key = key
        self._transport = transport
        self.fatal = False
        self.deadline = time.monotonic() + seconds
        self.usage = ModelUsage()
        self.cache_usage = []

    @classmethod
    def from_env(cls, output_dir, max_calls):
        return cls(output_dir, max_calls, bound_key(os.environ, "hkgai"))

    def generate_json(self, messages, schema, budget, *, max_output_tokens=MAX_OUTPUT_TOKENS):
        """Allow a trusted caller to lower the output cap on this HTTP attempt only."""
        if type(max_output_tokens) is not int or not 1 <= max_output_tokens <= MAX_OUTPUT_TOKENS:
            raise ValueError(f"Expected an integer output cap between 1 and {MAX_OUTPUT_TOKENS}.")
        started = time.monotonic()
        usage = ModelUsage()
        def failure(code, message, *, recoverable=False):
            return ModelResult(ok=False, error=ErrorInfo(code=code, message=message, recoverable=recoverable),
                               provider="hkgai", model=MODEL, usage=usage,
                               elapsed_ms=1000 * (time.monotonic() - started))
        remaining = min(budget.remaining_seconds, self.deadline - started)
        if self.fatal or budget.steps_remaining <= 0 or remaining <= 0:
            return failure("BUDGET_EXCEEDED", "Request unavailable under the current assessment budget.")
        framed = [{"role":"system", "content":"Answer directly with one concise JSON object matching the schema. "
                   "Include the required evidence. Omit explanations outside the JSON.\n" + canonical_json(schema)}, *messages]
        if len(canonical_json(framed).encode()) > 150000:
            return failure("BUDGET_EXCEEDED", "Input exceeded the local size limit.")
        data = {"requested":MODEL, "schema":schema.get("title"), "status":"reserved",
                "max_output_tokens":max_output_tokens}
        for idx in range(1, self.limit + 1):
            path = self.receipts / f"attempt-{idx:02d}.json"
            try:
                with path.open("x", encoding="utf8") as f:
                    json.dump(data, f)
                break
            except FileExistsError:
                continue
        else:
            return failure("BUDGET_EXCEEDED", "Per-question HTTP attempt limit reached.")
        self.calls = idx
        usage = ModelUsage(calls=1)
        try:
            with httpx.Client(trust_env=False, follow_redirects=False, transport=self._transport,
                              timeout=min(100, remaining)) as client:
                res = client.post(ENDPOINT, headers={"Authorization":"Bearer " + self._key},
                                  json={"model":MODEL, "messages":framed, "temperature":0, "stream":False,
                                        "response_format":{"type":"json_object"}, "max_tokens":max_output_tokens,
                                        "chat_template_kwargs":{"enable_thinking":False}})
            data["http_status"] = res.status_code
            if res.status_code != 200:
                self.fatal = res.status_code in {400,401,403,404,429}
                data["status"] = "http_error"
                try:
                    e = res.json()["error"]
                    data["error"] = str(e.get("message", ""))[:400].replace(self._key,"[redacted]")
                except (TypeError, ValueError, KeyError, AttributeError):
                    pass
                return failure("MODEL_ERROR", f"Course gateway returned HTTP {res.status_code}.")
            raw = res.json()
            data["reported"] = raw.get("model")
            usage_data = raw.get("usage") or {}
            totals, cache = validated_cache_usage(usage_data)
            data["cache"] = cache
            self.cache_usage.append(cache)
            data["usage"] = {k:totals[k] for k in ("prompt_tokens","completion_tokens","total_tokens") if k in totals}
            details = usage_data.get("completion_tokens_details") if isinstance(usage_data, dict) else None
            if isinstance(details, dict) and type(details.get("reasoning_tokens")) is int:
                data["reasoning_tokens"] = details["reasoning_tokens"]
            usage = ModelUsage(calls=1, **data["usage"])
            choice = raw["choices"][0]
            if not isinstance(choice, dict):
                raise ValueError("Expected a completion choice.")
            data["finish_reason"] = choice.get("finish_reason")
            message = choice.get("message")
            body = message.get("content") if isinstance(message, dict) else None
            if isinstance(body,str):
                data["model_text"] = body.replace(self._key,"[redacted]")
            if data["finish_reason"] == "length":
                data["status"] = "output_limit"
                return failure("BUDGET_EXCEEDED", ModelResult.OUTPUT_LIMIT_MESSAGE, recoverable=True)
            if choice.get("finish_reason") != "stop":
                data["status"] = "unfinished"
                return failure("MODEL_ERROR", "Completion did not finish with stop.")
            value = json.loads(body)
            if not isinstance(value,dict):
                raise ValueError("Model output must be an object.")
            data["status"] = "ok"
            return ModelResult(ok=True,content=value,provider="hkgai",model=MODEL,usage=usage,
                               elapsed_ms=1000 * (time.monotonic() - started))
        except httpx.TimeoutException:
            data["status"] = "timeout_unknown_charge"
            return failure("TIMEOUT", "Course gateway timed out; the attempt remains counted.", recoverable=True)
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            data["status"] = type(exc).__name__
            return failure("MODEL_ERROR", "Course response or transport error: " + type(exc).__name__)
        finally:
            self.usage = ModelUsage(**{k: getattr(self.usage, k) + getattr(usage, k)
                                       for k in ModelUsage.model_fields})
            data["elapsed_s"] = round(time.monotonic() - started,3)
            path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
