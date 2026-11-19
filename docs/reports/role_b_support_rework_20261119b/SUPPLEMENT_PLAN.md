# Post-hoc diagnostic plan, separate from the r2 main comparison

The main comparison has finished and remains immutable. Its reports, reviewer
outputs, independent scores and 22 actual HTTP reservations are archived under
`results/` and rendered in `ACTUAL_OUTPUTS.md`. The follow-up diagnoses fixes on
those exact generated report bytes; it does not regenerate a better report or
replace an unsuccessful main outcome.

| Topic | Main calls | Diagnostic | Additional ceiling | Combined ceiling |
|---|---:|---|---:|---:|
| Java synchronized iteration | 8 | New critic audits the actual r2 candidate diagnostic draft | 2 | 10 |
| W3C image accessibility | 8 | Replay the original first Reviewer result locally, then permit a new bounded repair | 2 | 10 |
| Python 3.12 NamedTemporaryFile | 6 | New critic audits the actual r2 candidate report; independently, a fresh Reviewer reads that same report and sources | 2 per phase, 4 shared | 10 |

Each topic has a separate new diagnostic ledger. Both Python phases use the same
ledger. Every reservation checks the exact hash and call count of the unchanged
original topic ledger, then checks the combined topic ceiling and the phase cap
inside the new ledger's exclusive lock. Timeouts, invalid responses, HTTP errors
and interrupted reservations retain their allowance. No HTTP retries or alternate
provider route are used.

The W3C replay is not a fresh first response from the new Reviewer. Its first
recorded model result is replayed with zero HTTP requests; only subsequent bridge
requests are charged. Both the replay count and original result hash are recorded.
The original result's token metadata is not counted as new diagnostic usage.

The fresh Python Reviewer receives only the original task, actual generated
report, successful read receipt and public source snapshots. It receives neither
the new critic's judgment nor the private independent assessment. The critic
receives the exact observed author claims, handoff and report content; no author
call or file write is performed.

All diagnostic inputs, scripts, original result hashes and the separate diagnostic image
hash are pinned in new manifests before execution. The diagnostic phase is named
r3; its final image snapshot is revision r4 after the last offline correction.
`images.json`, `inputs-r3`,
the main campaign ledgers, and the frozen main rubric remain unchanged. Offline
smokes use only synthetic credentials and mock HTTP; the parent controller alone
may launch authorized real calls after all checks pass.

Use `support_rework_supplement.py --mode <mode> --prepare --images <separate-r3-config>`
to prepare. Preparing either Python mode prepares both Python inputs together.
Then use `--offline-smoke` or, only after authorization and freeze, `--run`.
Modes are `java-audit`, `w3c-review-replay`, `python-audit`, and `python-review`.

The maximum remains 30 actual HTTP requests across the three topics, including
the original 22. Actual diagnostic counts may be lower. Results from this
post-hoc diagnosis must be reported separately from the main paired comparison
and do not establish end-to-end search, report regeneration, export, submission,
or a Coder revision loop.
