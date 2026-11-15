# SQLite feedback-driven repair

## Inputs and boundary

This repair uses the public `app-sqlite` requirements, the submitted SQLite v2 solution, and only `final_reply.payload` from the actual `20261115-r3b/sqlite-seeded-review/role/outcome.json`. No private fixtures, test implementations, independent audit results, or baseline implementation were read. No SQLite Researcher report was supplied or treated as complete. No tests were run by this coding step; the review's historical smoke-test claims are not validation of this repaired file.

## Reviewer issue 1: addressed

The reviewer correctly identifies a commit between the debit and credit. Once that commit succeeds, a recipient update failure cannot roll back the debit. This violates the single-transfer transaction requirement.

The intermediate commit is removed. The explicit `BEGIN`, both account reads, and both updates now share one transaction, followed by one commit after both updates succeed. The existing exception handler rolls that transaction back and re-raises the failure. A credit-update database exception therefore reaches the caller after the debit has been rolled back, assuming the supplied connection can perform its rollback.

Validation of amounts, distinct/existing accounts and sufficient funds is retained. Account identifiers remain bound SQL values. The helper uses only the supplied connection, never closes it, and completes commit or rollback before returning or propagating an exception. The public precondition that the connection starts outside a transaction remains authoritative.

## Validation status

Static reasoning only. The review's request for a credit-failure regression test is appropriate, but test execution is reserved for the independent evaluator. It should check unchanged balances, propagation of the original database exception, `conn.in_transaction == False`, and connection usability after the failure. No executed-test claim is made here.

## Public regression artifact added

`public_regression.py` is newly authored, visible unittest coverage derived only from the actual Reviewer payload and the public specification. It imports the adjacent `solution.py` and uses only in-memory databases. These tests have not been run by this coding step; the parent executor will supply their execution evidence to the Reviewer.

- The credit-failure test installs a trigger that raises `sqlite3.IntegrityError` on the recipient UPDATE. This implements the Reviewer's requested counterexample: balances must equal their pre-transfer values, the database error must propagate, and the connection must remain open and outside a transaction. Both default and autocommit connection modes satisfy the public starting-state precondition and are covered.
- The validation test covers booleans, nonintegers, nonpositive amounts, equal or absent accounts and insufficient funds. Each rejected transfer is followed by balance and connection-state checks, directly reflecting the public failure contract.
- The successful-transfer test checks both balances, an unaffected account, committed persistence after rollback, and connection usability.
- The unusual account-identifier test follows the public parameter-binding requirement and confirms that SQL-looking identifier text remains a value.
