# Researcher v4.2: correctness and full recovery

**v4.2 snapshot: r6. Campaign stopped at 48/50 official DeepSeek
requests. Research correctness and complete recovery are not yet achieved.**
No production deployment or separate live Reviewer run is claimed.

The work adds a trusted opt-in proposal audit, source/requirement-bound write
receipts, bounded structured repair, explicit human-resolution handling, typed
checkpoint restoration and bounded pending rework. The installed r6 image passed
**1689 offline tests**. Actual live results remain below; a failing run is not
reclassified because a later revision passes offline checks.

| Attempt or chain | Actual requests, without overlap | Observed result | Independent assessment |
| --- | ---: | --- | --- |
| Original CSV, r1 → r3 → r4 | 15 = 8 + 2 + 5 | FAILED; no write/export; recovery limit exhausted | Source/critic/coverage failures; multiline category advice still wrong; valid r4 critique did not lead to successful rework |
| Fresh SQLite, r1 | 9 | DONE, partial report, actual write/export/submit | **Unsafe advice falsely passed**: `with conn:` alone cannot ensure atomic transfer for an allowed autocommit connection |
| SQLite audit-only diagnostics, r2/r3 | 2 = 1 + 1 | r2 unavailable; r3 valid revise | r3 detects secondary evidence issues but still misses atomicity; these are not full task reruns |
| URL actual human chain, r5 → r6 | 15 = 3 + 9 + 3 | Real WAITING_HUMAN → clarification → resumed fetches → FAILED; no write/export | Current human policy retained; schema/quote/version defects and incorrect percent-decoding claim prevent a trustworthy final report |
| Fresh CSV, r5 | 7 | FAILED before write | Correct Python 3.11 page fetched, but newline-loss advice, incomplete claim support and invalid critic task quote remain |
| Java transfer / source-assisted SQLite | 0 | Not run | No generalization or fresh SQLite repair claim |

The failed original CSV task was never reset. The later CSV attempt is explicitly
fresh. URL clarification was supplied only after the agent actually asked; it
was not preloaded into the initial prompt. Original public cases and evaluator
rubrics remained fixed, and private checks were not projected to the roles.

## What improved, and what remains

The live human path now preserves the same task, explicitly resolves the earlier
conflict and performs actual subsequent source fetches. Failed and malformed
audits block artifact writes. Request and recovery histories survive continuations.
Independent evaluation exposed an internal false pass and incorrect critic advice,
instead of treating well-formed JSON or DONE as proof of correctness.

The remaining problem is substantial: no CSV or URL attempt finished the full
research loop, and the sole completed SQLite report remains unsafe. Critic repair
repeats invalid fields; genuine source defects are mixed with incorrect demands
or incorrect suggested fixes. The final URL attempt uses `supported` in a
criterion field requiring a different enum, repeats a wrong source attachment,
and still claims complete coverage without target-version evidence.

Final r6's pending-advice size handling, preservation across recoverable failures,
restored source-ID registry and lone-negative-verdict repair have offline coverage.
The final live run did not exercise those particular success paths. It only
demonstrated same-task audit-failure restoration followed by another blocked
proposal. They must not be described as live-proven full recovery.

Next work should simplify and unify the critic's structured assessment vocabulary,
separate coverage from support, and include whitelist-derived allowed values in
bounded field-repair diagnostics. Replay the frozen failures offline before more
live calls. Add independent executable premise/effect checks for high-impact
advice and critic-proposed repairs while retaining genuine citation/version gaps.
Do not merely relax validation or normalize an invalid judgment to pass. A new
application probe is still needed to test transfer beyond the fixed cases. The
production Dispatcher and audited-write gateway require explicit integration.

## Budget and reproducibility

The shared ledger records **48 requests: 47 provider-success responses and 1
invalid/failed response**. All 48 have reported token/cache usage. Provider
success does not mean a valid role answer or passing research audit.

| Reported counter | Total |
| --- | ---: |
| Input tokens | 882,552 |
| Output tokens | 60,355 |
| Total tokens | 942,907 |
| Input cache hit | 454,912 |
| Input cache miss | 427,640 |

Currency charges were not queried and are not inferred. Two authorized requests
remain unused; no further API run is planned in this campaign. Exact request-ID
set differences account for every stage once, rather than adding cumulative
checkpoint counters multiple times.

All ten run manifests record unchanged freezes for their own runs. Final r6's
94 recorded source/script/fixture hashes and installed image hash were checked;
the original protocol/fixture hashes and all six historical ledger hashes match.
Intentional changes between r1–r6 are separate from mutations during a run.
Final image SHA-256:
`e7b2253a17b40506ba7b9b4526d67272ed1d5a44e5736cc0e473939b908f2b9e`.

- [Accounting and archive hashes](verification/campaign_accounting.json),
  [final campaign ledger](verification/campaign_ledger_final.json), and
  [historical ledger after-check](verification/prior_ledgers_after.json).
- [Installed r6 offline suite](verification/offline-suite-r6.txt) and
  [independent offline findings](verification/OFFLINE_FINDINGS.md).
- [Integration handoff](INTEGRATION_HANDOFF.md): gate remains trusted opt-in and
  default-off; the internal Researcher critic is not `ReviewerAgentV4`.

## Independent audits and preregistration

- CSV: [r1](CSV_R1_AUDIT.md), [r3 continuation](CSV_R3_RECOVERY_AUDIT.md),
  [r4 exhausted chain](CSV_R4_RECOVERY_AUDIT.md), [fresh r5](CSV_R5_FRESH_AUDIT.md).
- SQLite: [r1 false pass](SQL_R1_AUDIT.md),
  [r2 audit-only](SQL_R2_DIAGNOSTIC_AUDIT.md),
  [r3 audit-only](SQL_R3_DIAGNOSTIC_AUDIT.md).
- URL: [r5 human clarification](URL_R5_HUMAN_AUDIT.md),
  [final r6 continuation](URL_R6_RECOVERY_AUDIT.md).
- [Original protocol](PROTOCOL.md) and
  [registered fixture manifest](../../../fixtures/dev_eval/role_b_v42_research_recovery/protocol_manifest.json).
- Preregistered amendments: [r2](AMENDMENT_R2.md), [r3](AMENDMENT_R3.md),
  [r4](AMENDMENT_R4.md), [r5](AMENDMENT_R5.md),
  [r5 feedback](AMENDMENT_R5_FEEDBACK_ADDENDUM.md),
  [r5 execution order](AMENDMENT_R5_ORDER_AND_SQL_MODE.md),
  [r6](AMENDMENT_R6.md), [r6 advisory addendum](AMENDMENT_R6_ADVISORY_ADDENDUM.md).

Each live directory preserves raw sanitized worker results, source observations,
manifests and before/after ledger snapshots, including unsuccessful proposals.
No executable cache or credential files are part of the allowlisted archive.
