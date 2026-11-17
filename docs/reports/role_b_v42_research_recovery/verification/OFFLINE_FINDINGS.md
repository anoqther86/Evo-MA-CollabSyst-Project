# Offline preregistration checks

Executed before any v4.2 live run, using the existing r6 image
`role-b-application-repair-v4-r6-python311.sif`, Python 3.11.18 and SQLite 3.40.1.
No provider API was called. The counterexample fixture was bound read-only.

[Actual structured output](offline_counterexamples.json) contains 15 witnesses.
All assertions passed: this means the flawed examples failed in the predicted
way and the limited safer illustrations preserved the tested contract.

| Witness group | Observed result | Scope of conclusion |
| --- | --- | --- |
| CSV: LF and CRLF within a quoted category | `csv_text.splitlines()` changed the exact category to `AB`; a newline-preserving text stream kept its original characters | The previously suggested preprocessing violates an allowed input. This does not validate all CSV/amount requirements. |
| SQLite: four connection modes, three patterns each | Context management without explicit transaction start left the debit committed after credit failure in autocommit mode. Explicit transaction start restored balances on the same failure in all four tested modes; successful debit/credit committed and left the connection open and outside a transaction | The unconditional context-manager recipe is unsafe under the public caller contract. The illustration is not a complete transfer helper. |
| URL: clarified replacement policy | Appending left old replaced values; mapping conversion lost repeated pairs. Ordered filtering then ordered concatenation preserved the tested repeated/blank values, encoded data and fragment | These explicit patterns distinguish the amended public policy; this is not arbitrary-code validation. |

The independent controller tests in
`tests/evaluation/test_research_recovery_v42_runner.py` passed: **11 passed in
2.24 seconds**. They ran in the same r6 image with current repository `src`
bound read-only. Coverage includes real accepted write receipts, refusal of
missing or stale audit bindings, failed update handling, byte-mutation detection,
unchanged original public cases and evaluator-private input isolation. No live
provider executor was permitted by the fixture.

[Prior ledger preflight](prior_ledgers_before.json) records six historical ledger
file hashes and lengths, not their contents. The campaign's new ledger is
excluded. Use `snapshot_prior_ledgers.py` with this saved preflight to compare
the historical set after the campaign; no preservation claim is made until that
comparison is actually run.

The optional Java task's evaluator reference is the
[Java 17 Files API documentation](https://docs.oracle.com/en/java/javase/17/docs/api/java.base/java/nio/file/Files.html).
It documents lazy UTF-8 line reading, a file resource owned by the returned
stream, and different opening versus deferred I/O failure behavior. No Java
runtime experiment has been executed here, and this reference is not preloaded
into the Researcher.
