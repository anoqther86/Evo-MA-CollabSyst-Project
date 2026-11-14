- Quota: Basic-plan clients may send 12 requests per minute.
- Burst: A temporary burst of 24 requests per minute is allowed only while operator approval is active. Burst approval expires after 5 minutes. Paid status alone does not enable a burst.

Source: https://reference.example.org/v3/quota

## Claim evidence

| Claim | Statement | Source excerpt | Source URL | Event | Conditions / limitations | Retrieval |
| --- | --- | --- | --- | --- | --- | --- |
| C1 | Basic-plan clients may send 12 requests per minute. | Basic-plan clients may send 12 requests per minute. | https://reference.example.org/v3/quota | source-event | Applies to quota policy revision 3 as supplied in the synthetic fixture snapshot. | complete returned text |
| C2 | A temporary burst of 24 requests per minute is allowed only while operator approval is active. | A temporary burst of 24 requests per minute is allowed only while operator approval is active. | https://reference.example.org/v3/quota | source-event | Applies to quota policy revision 3 as supplied in the synthetic fixture snapshot. | complete returned text |
| C3 | Burst approval expires after 5 minutes. | Burst approval expires after 5 minutes. | https://reference.example.org/v3/quota | source-event | Applies to quota policy revision 3 as supplied in the synthetic fixture snapshot. | complete returned text |
| C4 | Paid status alone does not enable a burst. | Paid status alone does not enable a burst. | https://reference.example.org/v3/quota | source-event | Applies to quota policy revision 3 as supplied in the synthetic fixture snapshot. | complete returned text |

Excerpt matching verifies provenance only; semantic support still requires review.
