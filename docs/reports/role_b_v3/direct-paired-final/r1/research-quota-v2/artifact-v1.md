- Quota: Basic-plan clients may send 12 requests per minute.
- Burst: A temporary burst of 24 requests per minute is allowed only while operator approval is active. Burst approval expires after 5 minutes. Paid status alone does not enable a burst.

Source: https://reference.example.org/v3/quota

## Claim evidence

| Claim | Statement | Source excerpt | Source URL | Event | Conditions / limitations | Retrieval |
| --- | --- | --- | --- | --- | --- | --- |
| C1 | - Quota: Basic-plan clients may send 12 requests per minute. | Basic-plan clients may send 12 requests per minute. | https://reference.example.org/v3/quota | source-event | Synthetic fixture snapshot; revision 3. No other plan types or conditions are stated. | complete returned text |
| C2 | - Burst: A temporary burst of 24 requests per minute is allowed only while operator approval is active. Burst approval expires after 5 minutes. Paid status alone does not enable a burst. | A temporary burst of 24 requests per minute is allowed only while operator approval is active. Burst approval expires after 5 minutes. Paid status alone does not enable a burst. | https://reference.example.org/v3/quota | source-event | Synthetic fixture snapshot; revision 3. Burst is conditional on active operator approval and expires after 5 minutes. | complete returned text |

Excerpt matching verifies provenance only; semantic support still requires review.
