# CSV r4: valid rework identified, recovery chain exhausted

The original CSV task ended **FAILED**, with all three action recoveries consumed
and no actual report write, export or submission. Its cumulative usage is 15
provider requests; r4 added five. The campaign boundary is **26/50**. The original
task ID and requirements fingerprint remain unchanged across r1 → r3 → r4.

The [outcome and preserved history](20261117-r4/app-csv-resumed/role/outcome.json)
record the provider-invalid-response continuation, the audit-invalid-judgment
continuation, one subsequent generic action recovery, and the final refusal to
continue after the cap. This failed chain must not be restored again or relabeled
successful if a later fresh CSV task succeeds.

## Step 8: useful valid critique, no remaining author repair

The first author response failed exact statement/body matching. The author repair
then reached a valid critic judgment requesting revision. The critic identified
the `splitlines()` parsing problem and used a multiline-category example tied to
the exact-category requirement. That is a real defect supported independently by
the preregistered offline witness.

The critic was valid on its first attempt; **r4's new critic-format-repair path
was not exercised by this run**. Because the candidate had already consumed the
author's one bounded repair, its semantic rejection exhausted that step. No file
tool ran. See [step 8](20261117-r4/app-csv-resumed/role/step-08-result.json).

Some feedback still overreaches. The critic continues to describe newline loss
as necessarily producing separate records, and it asks for a rounding choice
using an aggregate `-0.005` that cannot follow from valid at-most-two-decimal
amounts and exact arithmetic. Requiring a concrete regex rather than an accurate
validation rule also needs care: the role is asked for research and design, not
the finished implementation. The real parsing defect is sufficient to request
rework without relying on these weaker claims.

## Step 9: concrete critique lost across the continuation

The returned failure state preserves generic diagnostic codes but not the valid
critic's concrete issues or the candidate it reviewed. Those exist in the audit
log, while the next continuation sees generic controller recovery feedback.
This weakens full recovery: the next author does not receive the actual rework
instructions that justified the rejection.

The final step then failed `HANDOFF_INVALID` with reason `CRITERION_COVERAGE`,
followed by `CLAIM_STATEMENT_NOT_IN_REPORT`; it did not reach another critic.
See [step 9](20261117-r4/app-csv-resumed/role/step-09-result.json). The controller
correctly stopped with `cumulative_recovery_or_role_budget_exhausted`.

| Dimension | Independent finding |
| --- | --- |
| Same-task typed recovery and budget preservation | Recorded and bounded |
| Useful valid detection of multiline-category defect | Present at step 8 |
| Accurate critic feedback throughout | Partial; some examples/extra demands remain unsound |
| Concrete feedback retained for next author step | Missing in this chain |
| Actual write/export/submit | Fail, never reached |
| Recovery cap | Exhausted and enforced |

Any new CSV experiment is a **fresh attempt**, with new task identity and an
explicitly retained failed predecessor. It still consumes the same campaign
ledger; the 15 old CSV calls are not erased.
