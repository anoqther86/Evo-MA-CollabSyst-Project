# Client retries

- Retrying: The client retries idempotent GET requests at most 2 times after a transient network failure.
- Exclusion: POST requests are never retried automatically, even after a transient failure. Authentication errors are not retried.

Source: https://reference.example.org/v3/retries

## Evidence

- **C1** (line 3) → S1
  - Quote: The client retries idempotent GET requests at most 2 times after a transient network failure.
  - Conditions: Synthetic fixture snapshot; applies to revision 2 of the retry policy.
- **C2** (line 4) → S1
  - Quote: POST requests are never retried automatically, even after a transient failure.
  - Conditions: Synthetic fixture snapshot; applies to revision 2 of the retry policy.
- **C3** (line 4) → S1
  - Quote: Authentication errors are not retried.
  - Conditions: Synthetic fixture snapshot; applies to revision 2 of the retry policy.

- S1: <https://reference.example.org/v3/retries>; event: `source-event`; origin: `synthetic_fixture_snapshot`

Quotes establish provenance, not semantic support.
