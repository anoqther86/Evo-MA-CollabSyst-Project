# Reviewer v4 citation-repair campaign: additional API allowance

This is a separate, explicitly authorized local development campaign for
Reviewer citation repairs and comparisons of correct and defective reports.
It adds at most **100 official DeepSeek HTTP attempts**. It neither increases
nor resets the original `experiment-v4` 150-call allowance.

## Fixed startup configuration

| Setting | Value |
| --- | --- |
| Budget profile | `reviewer-repair-v4` |
| Provider | `deepseek`, official endpoint only |
| Agent version and role | `v4`, `reviewer` only |
| Endpoint / requested model | `https://api.deepseek.com/chat/completions` / `deepseek-v4-pro` |
| Maximum HTTP attempts | 100 total, including good/bad comparisons, invalid responses, timeouts, failures and repairs |
| Persistent host ledger | `/home/aurora/evocollab-sandbox/role-b-v4-reviewer-repair-control/reviewer-repair-v4-pro-0813.json` |
| Worker ledger path | `/control/reviewer-repair-v4-pro-0813.json` |
| Fixed image | `/home/aurora/evocollab-sandbox/images/role-b-v4-reviewer-r12-python311.sif` |
| Host work/input root | `/home/aurora/evocollab-sandbox/role-b-reviewer-repair-v4/v4/deepseek/reviewer/` followed by the scope hash |
| Generation | JSON object, non-streaming, temperature 0, thinking disabled |
| Per-call limits | 128 KiB serialized input, 4,096 output tokens, 60 seconds |
| Worker timeout | 180 seconds |

No fallback to HKUST and no automatic transport retry are enabled. Each actual
request reserves one slot atomically before HTTP. An unknown outcome keeps its
reservation. A full or unavailable ledger prevents the next HTTP request; a new
process, case, comparison condition or role step cannot replenish it. The
profile binding and limits must match an existing ledger exactly. The campaign
does not allow a custom ledger override.

The official request uses the model alias shown above. The historical `pro-0813`
ledger suffix does not establish that the provider has pinned this alias to a
particular historical snapshot. The response's reported model is recorded.

## Launcher and worker

Use the existing host launch function with the new explicit profile:

```python
result = execute(
    case_file,
    real=True,
    provider="deepseek",
    agent_version="v4",
    budget_profile="reviewer-repair-v4",
    cache_layout=True,
)
```

Equivalent CLI settings are `--provider deepseek --agent-version v4
--budget-profile reviewer-repair-v4 --cache-layout on`. `--mock` is offline.
`--cache-layout off` remains available as a trusted v4 layout control; it does
not disable the provider's automatic cache or create another allowance.
`--reflect` is not available in this campaign.

Both the host launcher and worker reject a non-Reviewer task before constructing
a model client; the launcher rejects it before reading credentials or creating
execution directories. Top-level case flags or model-authored resume state
cannot choose the provider, budget, image or layout. Role restriction belongs
to these trusted startup boundaries: the low-level ModelClient protocol has no
task-role argument and is not a replacement for the launcher.

Use the existing `Invoke-RoleBWithKey.ps1 -Provider deepseek` credential helper.
Keys stay in the encrypted local credential store and child environment, not
in case files, command arguments, reports or source control. No credential
changes are necessary for this separate allowance.

## Original campaign remains intact

`experiment-v4` still selects `role-b-v4-r6-python311.sif`, its original
`role-b-v4-control/experiment-v4-pro-0813.json` ledger, original binding and
150-call maximum. It continues to allow its existing v3/v4 comparisons and
both Role B agents. The new Reviewer-only campaign uses different ledger,
control, work and image paths. A copied ledger from the other campaign is
rejected because its binding and limits do not match.

Public `ModelUsage`, `AgentReply` and `RoleExecutionResult` contracts are
unchanged. Cache telemetry retains the v4 format: optional hit/miss fields are
validated separately from ordinary token accounting, missing values remain
unknown, and the launcher exposes the worker's diagnostic list as outer
`cache_usage` metadata. See [v4 API details](ROLE_B_V4_API.md) for the field
definitions and statistical caveats.

## Verification

`tests/providers/test_reviewer_repair_v4.py` exercises the 100-request limit
across fresh clients and mixed successful/failed HTTP responses, concurrent
final-slot reservations, original-ledger preservation, cross-campaign rejection,
startup route/version/role restrictions, trusted layout dispatch, cache
telemetry, custom-ledger rejection and unchanged r6 image selection. HTTP is
mocked throughout these tests; they incur no API cost.

This document specifies startup and accounting boundaries. It does not claim
that citation repairs or good/bad report discrimination have passed live tests;
those conclusions require the separate frozen evaluation results.
