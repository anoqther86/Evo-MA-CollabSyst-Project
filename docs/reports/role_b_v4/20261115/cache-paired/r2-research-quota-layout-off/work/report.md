- Quota: Basic-plan clients may send 12 requests per minute.
- Burst: A temporary burst of 24 requests per minute is allowed only while operator approval is active, and burst approval expires after 5 minutes; paid status alone does not enable a burst.

Source: https://reference.example.org/v3/quota

## Evidence

- **C1** (line 1) → S1
  - Quote: Basic-plan clients may send 12 requests per minute.
  - Conditions: Synthetic fixture snapshot; applies to basic-plan clients under quota policy revision 3.
- **C2** (line 2) → S1
  - Quote: A temporary burst of 24 requests per minute is allowed only while operator approval is active. Burst approval expires after 5 minutes. Paid status alone does not enable a burst.
  - Conditions: Synthetic fixture snapshot; burst requires active operator approval and expires after 5 minutes.

- S1: <https://reference.example.org/v3/quota>; event: `source-event`; origin: `synthetic_fixture_snapshot`

Quotes establish provenance, not semantic support.
