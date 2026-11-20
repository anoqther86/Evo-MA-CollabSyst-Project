- Lifetime: Successful responses are cached for 45 minutes.
- Exclusion: Failed responses are never cached.
- Purge: A manual purge removes cached responses immediately; it does not change the configured lifetime.

Source: https://reference.example.org/v3/cache

## Claim evidence

| Claim | Statement | Source excerpt | Source URL | Event | Conditions / limitations | Retrieval |
| --- | --- | --- | --- | --- | --- | --- |
| C1 | Successful responses are cached for 45 minutes. | Successful responses are cached for 45 minutes. | https://reference.example.org/v3/cache | source-event | Synthetic fixture snapshot; cache_reused=true; no independent live retrieval. | complete returned text |
| C2 | Failed responses are never cached. | Failed responses are never cached. | https://reference.example.org/v3/cache | source-event | Synthetic fixture snapshot; cache_reused=true; no independent live retrieval. | complete returned text |
| C3 | A manual purge removes cached responses immediately; it does not change the configured lifetime. | A manual purge removes cached responses immediately; it does not change the configured lifetime. | https://reference.example.org/v3/cache | source-event | Synthetic fixture snapshot; cache_reused=true; no independent live retrieval. | complete returned text |

Excerpt matching verifies provenance only; semantic support still requires review.
