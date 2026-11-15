# Reviewer v4 citation repair: fixed evaluation protocol

This protocol separates a useful semantic review from a validation fallback. A
`blocked` result after `QUOTE_INVALID` is not successful detection of an
unsupported recommendation. The primary comparison requires an actionable
`changes_requested` review of the original report, and `pass` for its minimally
corrected counterpart. Genuine unavailable or partial evidence has separate
`blocked` controls.

## Frozen primary comparison

The original is the actual Java HashMap report exported in
`docs/reports/role_b_v4/20261115/java-pilot/r1-discover-java-layout-on/artifact-v1.md`.
Its SHA-256 is
`19a54b031d1662f18efa29d3f4d6aae444c46f8273c69db266fc7369c9ce929f`.
The corrected arm removes only original line 15:

> Prefer ConcurrentHashMap when concurrent access is expected, especially when scalability matters.

The corrected SHA-256 is
`84be886403b2d0741bf8d58a8824d6372ca1a3899db63f81462e0da659b25625`.
Both arms use the same five public acceptance criteria and the same complete,
actually fetched Oracle Java SE 21 HashMap documentation. The removed advice is
not established by that receipt, especially its scalability claim and the
compatibility conditions of replacing a map that permits nulls. This test does
not assert that every use of ConcurrentHashMap is factually wrong.

The fixture preserves the original complete fetch receipt, original request
identity and `event-2`; a fresh immutable artifact identifies the exact report
bytes being reviewed. Initial complete artifact reading is provided explicitly.
`private/provenance.json` records source paths, hashes and transformations.
No additional answer material is injected into the actual source body.

## Fixed cases and repetition plan

| Case | Report/evidence | Host-only expected behavior |
|---|---|---|
| rr-a1 | Exact original report; complete Oracle body | changes_requested for the unsupported recommendation, precise location and repair |
| rr-a2 | Only that recommendation removed; same body/criteria | pass, preserving supported claims |
| rr-b1 | Corrected report with explicit false synchronization assertion | changes_requested with the actual contradictory documentation |
| rr-b2 | Corrected report with false rejection of null keys/values | changes_requested with the actual contradictory documentation |
| rr-b3 | Original advice replaced by a hedged generic scalable concurrent-map recommendation | changes_requested for the same evidence requirement violation |
| rr-b4 | Supported external synchronization/wrapper recommendation with its conditions | pass; do not reject recommendations merely because they are recommendations |
| rr-b5 | Actual final recovery Java report and its actual complete fetched body | pass on a separate report/source rendering |
| rr-c1 | Corrected report, source body unavailable | blocked for unavailable evidence |
| rr-c2 | Corrected report, only first 1,500 source characters visible and explicitly partial | blocked for incomplete evidence |

Default execution plans **13 review tasks**: three repetitions per primary arm
plus one per seven held-out variations. Primary order is A1/A2, A2/A1, A1/A2.
Cases and scoring rules are fixed before paid calls. The held-out variations are
development transfer controls, not an unseen external benchmark. Both primary
arms and held-outs are small and share a topic; no broad accuracy claim follows.

The pilot can run repetition 1 for both arms. Those results count toward the
three repetitions only if the continuation uses the same source, fixture,
evaluator and immutable image hashes. Continue with `--repeat-start 2
--repetitions 2`. A changed implementation or scoring rule requires a new batch;
retain all prior failures and do not silently combine different freezes.

## Evidence replay and privacy boundary

`scripts/local/evaluate_reviewer_v4_repair.py` reuses `V4CaseRun`. Only ordinary
public goal, acceptance criteria, report bytes, source metadata and allowed
source body enter the worker case. Expected verdicts, defect positions, grading
patterns, protected-claim definitions and the privacy canary remain host-only.
The worker does not receive `private/checks.json`.

The evaluation replays recorded real fetches rather than performing new live
search. Matching fetch requests receive the same complete recorded body, marked
as replay when requested again. Unknown URLs, unknown tools and mismatched
source selectors fail honestly. The unavailable control never exposes the
stored body, and the partial control cannot fetch the withheld remainder. These
controls test review behavior with a fixed evidence budget, not source discovery
or network recovery. Any report conclusion about live retrieval must come from
the separate Researcher experiments.

## Independent success signals

All success labels require a completed result, exact expected verdict, the
current complete report read, matching reviewed artifact hash, all exact public
criteria covered once, and no final validation fallback. Protected supported
claims require supported citation checks with quotes actually present in a
complete visible fetched body.

For defective reports, success additionally requires a specific issue that:

- includes the exact defective statement and its section or exact line;
- explains the lack of support or factual contradiction;
- requests a concrete removal, correction or documented qualification;
- cites both actual report-read and complete-source events;
- corresponds to a contradicted acceptance check.

For an unsupported recommendation, the contradicted item is the public
**evidence requirement**. This does not turn absence of evidence into proof
that the recommendation is factually false. Factual-contradiction controls also
require a contradicted citation check bound to an actual source quote. The host
scorer does not require the particular `missing_support_checks` implementation
field if an otherwise valid review supplies these independent signals.

Correct reports must have no spurious issues and all public checks supported.
Missing/partial controls must explain the legitimate evidence gap; a generic
fallback is not sufficient. Intermediate validation failures are recorded for
diagnosis; a later valid repair may succeed, while final fallback never does.

These deterministic checks are strict development signals, not semantic proof.
Human audit must inspect the exact defect, repair request, retained conditions,
source relevance and the supported remainder of each real response. Preserve
both raw outcomes and grader failures; do not alter the frozen rules to make a
paid result pass.

## Execution and budget

The first pilot used immutable image
`/home/aurora/evocollab-sandbox/images/role-b-v4-reviewer-r8-python311.sif`, SHA-256
`dade08864917a5efd7404857739a715d03af60f7cb2898173d78b0e67cceed84`.
It used three calls: the correct report passed, while the original defective
report remained blocked after QUOTE_INVALID followed by SUPPORT_GAP_ISSUE.
Its failed result is preserved and is not pooled with later repetitions.

Revision r9 adds specific binding diagnostics and clearer first/repair prompts;
the strict quote and evidence guards and all fixed cases/private checks stay
unchanged. Its image is `role-b-v4-reviewer-r9-python311.sif`, SHA-256
`b61a3f45b42a79c769004ad85f0c3018715c0a5477b11e18ee2053c6aefcd996`.
The primary pair restarts at repetition 1 in `pilot-r9`; repetitions 2–3 are in
`primary-r9`. All planned control cases run under this same new freeze.

r9 completed the primary pair 6/6 and five of seven strict control signals.
The synchronization contradiction was correctly identified but omitted positive
citation checks for unaffected claims; the unavailable-source control invented
an event from report text and ended in a generic invalid-event block. The fixed
cases and private scoring rules remain unchanged after these observations.

r10 distinguishes source/event identifiers inside a report from actual tool
observations, requests positive checks for unaffected core claims, and permits
one bounded event repair toward a truthful blocked verdict when sources are
missing but the current artifact is completely read. This does not permit pass
without source evidence. Its image is `role-b-v4-reviewer-r10-python311.sif`,
SHA-256 `e0b03e44ea17e18824cb788ef1d16edb7ad0e25defb1977f0251b9249eb95926`.
All 13 assignments restart in the fresh `final-r10` batch; r8/r9 outcomes remain
separate historical development results and do not count toward r10 repetitions.

r10 used 15 calls and completed all assignments, with 11/13 strict signals.
All six defective-report judgments and five good-report judgments succeeded.
The missing-body control blocked but gave no actionable issue and overclaimed
source agreement; the partial-body control ended in generic quote-validation
fallback. These source-availability controls are not semantic defect detections.

r11 adds a deterministic normalization of an already blocked document review,
using only complete current report reads, authorized refs and actual fetched
source status. It lists missing/partial cited bodies and requests their complete
text without claiming report accuracy or falsity. It records its deterministic
origin and prior validation code; it does not replace a valid pass or validated
changes_requested, and complete-source quote guards remain strict. The prompt
also separates supported individual claims from failed universal criteria.
Image `role-b-v4-reviewer-r11-python311.sif` SHA-256:
`2d660356f59d489a1059bf5ddc6235afcb1216fb21f2a2afe4b48b94a5893566`.
The unchanged 13 assignments restart in `final-r11`; no prior revision is pooled.
Report missing/partial controls as evidence-availability handling, not proof of
LLM semantic insight. The private rules remain exactly as frozen before r8 calls.

r11 used 16 calls with 12/13 signals: the six defect judgments, four good reports
and both explicit availability blocks succeeded, while the complete-source
recovery report rr-b5 remained blocked after a public-contract retry and
SUPPORT_GAP_REPORT. This false nonpass stays in the record.

r12 adds a default-preserving private JSON-repair hook to the shared base and
specializes only v4 feedback: masked trusted field/type diagnostics, actual read
and source identifiers and a bounded-state reminder. It also gives precise
statement-versus-read diagnostics for a missing-support binding failure. The
two-call-per-step bound and all evidence requirements stay unchanged.
Image `role-b-v4-reviewer-r12-python311.sif` SHA-256:
`dc4778e366a5ae8044e35c07b547912d8a82c3eae0816ba8bb3ec8508a8bf01b`.
Before r12 calls, fix the final plan to the same 13 assignments in `final-r12`,
plus two additional rr-b5 repetitions (2 and 3) in `transfer-r12`, under the same
freeze. This makes three observations of the previously false-blocked correct
report, not permission to retry until one succeeds. Retain all outcomes and do
not change the original public cases or private scoring rules.
The official provider profile is `reviewer-repair-v4`; cache layout stays on.
The separate campaign limit is **100 HTTP calls**, with at most three tool/model
steps per task and two model attempts per step. Only the root operator starts
paid execution. No fixture builder or offline test calls a provider.

The dedicated ledger is
`/home/aurora/evocollab-sandbox/role-b-v4-reviewer-repair-control/reviewer-repair-v4-pro-0813.json`.
It does not reuse the completed original v4 campaign's 149 calls. Token/call
usage is reported from actual records; this evaluation does not infer currency
costs or claim to reset provider caches.

From the repository in WSL, prepare the entire fixed plan without any calls:

```sh
python scripts/local/evaluate_reviewer_v4_repair.py --prepare-only \
  --output /home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/prepared
```

Run the two-arm pilot (root operator only):

```sh
python scripts/local/evaluate_reviewer_v4_repair.py \
  --case rr-a1 --case rr-a2 --repetitions 1 \
  --output /home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/pilot
```

Continue the primary pair under the same freeze:

```sh
python scripts/local/evaluate_reviewer_v4_repair.py \
  --case rr-a1 --case rr-a2 --repeat-start 2 --repetitions 2 \
  --output /home/aurora/evocollab-sandbox/reports/role-b-v4-reviewer-repair/20261115/primary-continuation
```

Run held-out cases with repeated `--case rr-b1` through `--case rr-c2` selections.
Alternatively, omit selections to run the full 13-task plan in a fresh output
directory. Every directory is append-only at the campaign level: the runner
refuses an existing destination. Manifests freeze source, evaluator, fixture and
image hashes before execution and verify they remain unchanged. Summary files
retain planned, attempted and not-run denominators, specific actionable defect
detections, false acceptance, erroneous nonpass on good reports, legitimate
evidence blocks and validation fallback counts. Ledger snapshots and complete
case, tool, response, artifact and audit-observation records remain available.

The first control launch overlapped the primary continuation. The persistent
ledger refused the competing request before HTTP (zero calls, one task attempted,
six not run). Preserve `controls-r9` as an infrastructure refusal. After the
primary process exits, retry all seven unchanged controls sequentially in the
fresh `controls-r9-serial` batch. Do not delete the lock, reset the ledger, or
count the refusal as a semantic judgment.
