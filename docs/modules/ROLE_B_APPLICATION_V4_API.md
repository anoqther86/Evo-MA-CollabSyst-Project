# Local coding application evaluation: API startup

The user requested actual coding application workflows with Researcher and
Reviewer calls. This campaign has its own conservative **48 HTTP attempt cap**,
shared across both roles, unsuccessful responses and repairs. This is a local
controller limit, not a claim that the user specified a new 48-call allowance.
It does not consume, increase or reset prior development ledgers.

| Setting | Value |
| --- | --- |
| Trusted profile | `application-v4` |
| Roles / version | `researcher`, `reviewer` / `v4` |
| Provider / model | Official DeepSeek only / `deepseek-v4-pro` |
| Persistent host ledger | `/home/aurora/evocollab-sandbox/role-b-application-v4-control/application-v4-pro.json` |
| Worker ledger | `/control/application-v4-pro.json` |
| Immutable image | `/home/aurora/evocollab-sandbox/images/role-b-application-v4-r1-python311.sif` |
| Work prefix | `/home/aurora/evocollab-sandbox/role-b-application-v4/v4/deepseek/` |
| Per call | 128 KiB input, 4,096 output tokens, 60-second timeout |
| Worker process | 180-second timeout, one CPU, 512 MiB, 64 processes |

```python
execute(case_file, real=True, provider="deepseek", agent_version="v4",
        budget_profile="application-v4", cache_layout=True)
```

Use the existing `Invoke-RoleBWithKey.ps1 -Provider deepseek` helper. It injects
the stored encrypted credential into the child environment. Never store keys
in cases, arguments, outputs or source files. No new key entry is needed.

Both roles share one ledger; changing tasks, scopes, role or worker processes
does not create another allowance. Run actual calls sequentially: the ledger
uses exclusive reservations and refuses concurrent writers. There is no
automatic retry, HKUST fallback or custom ledger override. Failed or unknown
attempts retain their reservations. Cache usage is recorded as in the existing
v4 profiles. Old `experiment-v4` and `reviewer-repair-v4` bindings and image paths
remain unchanged.

This adds a trusted execution profile only. Coordinator/Coder duties in the
application evaluation are assisted by the current chat and its host harness;
it does not establish that the project's native dispatcher or Coder agent is
integrated. Code test receipts must come from actual execution and identify the
exact current code artifacts; a Coder's assertion that tests passed is not a
test receipt.
