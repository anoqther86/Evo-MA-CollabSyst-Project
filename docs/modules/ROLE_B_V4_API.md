# Role B v4: API budget, cache telemetry and trusted startup

This local development campaign keeps the public `ModelUsage`, `AgentReply`, and
`RoleExecutionResult` contracts unchanged. No v1-v3 campaign ledger is reset or
reused. The worker still calls Chat Completions and returns the same role-step
contract; new cache diagnostics are separate metadata.

## One shared development budget

| Setting | v4 value |
| --- | --- |
| Trusted budget profile | `experiment-v4` |
| Provider | Official DeepSeek only, `deepseek` |
| Endpoint | `https://api.deepseek.com/chat/completions` |
| Requested model | `deepseek-v4-pro` |
| Agent versions | `v4`, or `v3` as a v4 experiment control |
| Maximum HTTP attempts | **150 total**, shared by both roles, both versions, repairs and failures |
| Persistent host ledger | `/home/aurora/evocollab-sandbox/role-b-v4-control/experiment-v4-pro-0813.json` |
| Worker ledger mount | `/control/experiment-v4-pro-0813.json` |
| Fixed runtime image | `/home/aurora/evocollab-sandbox/images/role-b-v4-r6-python311.sif` |
| Generation | JSON object, non-streaming, temperature 0, thinking disabled |
| Per-call limits | 128 KiB serialized input, 4,096 output tokens, 60 seconds |

There is no automatic provider fallback or transport retry. Reservations occur
before HTTP and survive timeout, malformed response, crash, or unsuccessful
finalization. Every attempt counts against the same 150-call limit. A refused
reservation sends no HTTP request. An atomic exclusive lock prevents concurrent
overspend; an unavailable or stale lock fails closed rather than being removed.

The per-version ceilings are also 150, but **do not grant separate allowances**:
the shared file's total ceiling is 150. A v3 control in `experiment-v4` spends
the new v4 development allowance. Its earlier `experiment-v3` allowance and
ledger remain unchanged. The fixed profile does not admit HKUST, so unrelated
HKUST use cannot consume this campaign's API calls.

The ledger filename retains `pro-0813` for continuity with the project's matched
deployment family. The official request uses `deepseek-v4-pro`; its returned
model string is recorded separately. A filename is not proof that the provider
has pinned its alias to a historical model snapshot.

## Running a step

The host launcher accepts these trusted settings:

```python
result = execute(
    case_file,
    real=True,
    provider="deepseek",
    agent_version="v4",
    budget_profile="experiment-v4",
    cache_layout=True,
)
```

The CLI equivalent uses `--agent-version v4 --budget-profile experiment-v4
--provider deepseek --cache-layout on`. Use the existing Windows
`Invoke-RoleBWithKey.ps1` helper to inject the encrypted official credential into
the child environment. Never put a key in a case, command argument, output, or
repository file. `--mock` runs offline without a credential.

`cache_layout=False` / `--cache-layout off` is a trusted experiment control for
v4 only. It changes prompt arrangement while retaining v4 policy and supplied
context. It is not an API cache-disable flag: provider caching remains
automatic in both arms. Task JSON, context text, and model output cannot choose
the provider, budget profile, image, ledger, or cache-layout control. Top-level
case flags are omitted from the launch snapshot; a similarly named context
field remains ordinary untrusted content.

`agent_version="v3"` with `experiment-v4` is an optional behavioral baseline.
It uses the same new image and shared budget. Cache-layout ablation is rejected
for v3, and old v3 profile behavior is unchanged.

## Cache telemetry

DeepSeek caching is automatic and depends on reuse of persisted prompt prefixes.
Common-prefix detection may require multiple requests before reuse, and cache
construction can take seconds. Hits are best effort, not guaranteed. Keep the
schema and role policy at the stable beginning, with changing task and step
content after them. These constraints come from the
[official context caching guide](https://api-docs.deepseek.com/guides/kv_cache/).

The provider reads `usage.prompt_cache_hit_tokens`,
`usage.prompt_cache_miss_tokens`, and, when returned,
`usage.prompt_tokens_details.cached_tokens`. Usage fields are documented in the
[Chat Completions API](https://api-docs.deepseek.com/api/create-chat-completion/).
Only recognized, nonnegative integer fields are retained in `provider_usage`;
booleans, strings, negative counts, arbitrary provider text, and authentication
data are excluded. Normal prompt/completion/total accounting is validated
separately and remains usable even when cache telemetry is invalid.

Each ledger call adds `provider_usage` and `cache_usage`. The worker prints one
`provider_cache_usage` event to stderr at completion. The launcher copies its
call list to the outer result's `cache_usage` field. The worker's stdout still
validates as `RoleExecutionResult` without additional fields.

```json
{
  "cache_layout": true,
  "cache_usage": [
    {
      "request_id": "ledger-reservation-id",
      "status": "ok",
      "provider_usage": {
        "prompt_tokens": 100,
        "completion_tokens": 10,
        "total_tokens": 110,
        "prompt_cache_hit_tokens": 80,
        "prompt_cache_miss_tokens": 20
      },
      "cache_usage": {
        "status": "known",
        "hit_tokens": 80,
        "miss_tokens": 20,
        "cached_tokens": null,
        "prompt_tokens": 100
      }
    }
  ]
}
```

| Cache status | Meaning |
| --- | --- |
| `known` | Both hit and miss are valid and sum exactly to prompt tokens. |
| `partial` | Some valid cache counters exist, but do not fully account for input; no missing value is inferred. |
| `unknown` | No cache counters were returned, including HTTP errors or absent usage. Missing counters stay `null`. |
| `invalid` | A count has an invalid type/value, exceeds prompt tokens, conflicts with another count, or lacks a valid prompt denominator. Normal API usage and the attempt remain recorded. |

Hit + miss may not exceed prompt tokens. If both hit and compatible cached
counts appear, they must agree; cached + miss also may not exceed prompt tokens.
Recognized integer source values are retained for audit even when contradictory;
the normalized invalid counters are `null` and must be excluded from ratios.
If the worker is terminated before emitting its event, the launcher list can be
empty even though an HTTP reservation exists. The persistent ledger remains
authoritative for attempt counts and unknown-charge cases.

For a fully observed batch report, use `sum(hit) / (sum(hit) + sum(miss))` over
`known` calls and also show the number of known/partial/unknown/invalid calls.
Do not convert missing cache data to zero or compare ratios with different
coverage as if they described the same population. Historical account totals
mix different tasks and versions and are contextual, not a controlled v4 score.

## Validation

`tests/providers/test_v4_provider.py` checks the shared 150-attempt boundary,
concurrent final reservations, old-ledger isolation, rejected routes, cache
validation, malformed responses, stable schema prefix, and absence of provider
text in diagnostic fields. `tests/providers/test_v4_launcher.py` checks trusted
layout dispatch, task-flag isolation, the fixed new control mount, extraction of
cache metadata, and unchanged public output validation. All HTTP in these tests
is deterministic mock transport; they incur no API cost.

The focused v4 and existing provider/launcher regression set passed **145 tests**
in the existing local Python 3.11 Apptainer environment with the working source
mounted read-only (2026-11-15). This is offline validation, not evidence of a live
cache hit-rate improvement; the separate v4 evaluation report records live runs.
