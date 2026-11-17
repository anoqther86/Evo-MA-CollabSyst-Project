# r5 feedback-continuation addendum — 2026-11-17

Registered before r5 live calls, at the same **26/50** campaign boundary. The
original r5 amendment and its registration hash remain unchanged.

The controller approved a concrete response to the r4 finding that valid critic
issues disappeared at the end of the author's bounded repair. When a validated
critique exhausts an author step, the role may return a bounded
`pending_research_revision` advisory packet containing the actual issues and,
when it fits the input bound, the complete prior candidate.

Bind that packet to the task identity, current requirements/source fingerprints,
prior report hash and critic version. It is neither source evidence nor approval,
and it must not establish a successful write. Strip or replace model-injected
versions; invalidate the prior packet after a requirement or source change.

Offline tests must demonstrate a later step receives the same genuine critique
and candidate, as well as rejection/invalidation of stale or invented packets.
Live reporting must state whether this path was actually exercised. Offline
two-step coverage alone is not proof that the real model completed rework.

This change does not authorize further continuation of the exhausted original
CSV chain. The next CSV run remains a fresh attempt under the original public
task and the unchanged shared 50-request ledger.
