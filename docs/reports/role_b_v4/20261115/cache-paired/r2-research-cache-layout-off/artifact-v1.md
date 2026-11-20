- Lifetime: Successful responses are cached for 45 minutes.
- Exclusion: Failed responses are never cached.
- Purge: A manual purge removes cached responses immediately; it does not change the configured lifetime.

Source: https://reference.example.org/v3/cache

## Evidence

- **C1** (line 1) → S1
  - Quote: Successful responses are cached for 45 minutes.
  - Conditions: Synthetic fixture snapshot; cached source, not a fresh live web retrieval.
- **C2** (line 2) → S1
  - Quote: Failed responses are never cached.
  - Conditions: Synthetic fixture snapshot; cached source, not a fresh live web retrieval.
- **C3** (line 3) → S1
  - Quote: A manual purge removes cached responses immediately; it does not change the configured lifetime.
  - Conditions: Synthetic fixture snapshot; cached source, not a fresh live web retrieval.

- S1: <https://reference.example.org/v3/cache>; event: `source-event`; origin: `synthetic_fixture_snapshot`

Quotes establish provenance, not semantic support.
