"""Verify an HKGAI OpenAI-compatible JSON response without logging credentials."""

from __future__ import annotations

import json
import os
import sys

import httpx


def main() -> int:
    key = os.environ.get("EVO_LLM_API_KEY", "")
    base_url = os.environ.get("EVO_LLM_BASE_URL", "").rstrip("/")
    model = os.environ.get("EVO_MODEL", "")
    if not key or not base_url or not model:
        print("EVO_LLM_API_KEY, EVO_LLM_BASE_URL and EVO_MODEL are required.", file=sys.stderr)
        return 2
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Return only valid JSON."},
            {"role": "user", "content": 'Return {"ok":true,"message":"probe"}.'},
        ],
        "response_format": {"type": "json_object"},
        "max_tokens": 128,
        "temperature": 0,
    }
    response = httpx.post(
        f"{base_url}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"}, json=payload, timeout=60,
    )
    data = response.json()
    safe = {
        "status_code": response.status_code,
        "model": data.get("model"),
        "content": ((data.get("choices") or [{}])[0].get("message") or {}).get("content"),
        "usage": data.get("usage"),
        "error": data.get("error"),
    }
    print(json.dumps(safe, ensure_ascii=False))
    return 0 if response.is_success else 1


if __name__ == "__main__":
    raise SystemExit(main())
