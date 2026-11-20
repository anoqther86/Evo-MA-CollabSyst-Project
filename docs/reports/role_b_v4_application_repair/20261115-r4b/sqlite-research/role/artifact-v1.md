# Python 3.11 sqlite3 Atomic Transfer Handoff

## Sourced facts

- Python 3.11 sqlite3 opens transactions implicitly before INSERT, UPDATE, DELETE, or REPLACE statements when isolation_level is not None; commit() and rollback() control pending transactions.
- A Connection used as a context manager commits on clean exit, rolls back on uncaught exception or failed commit, is a no-op without an open transaction, and neither opens a transaction nor closes the connection.
- Parameter binding supports qmark style with a sequence whose length must match placeholders, or named style with a dict; a length mismatch raises ProgrammingError.
- commit() commits any pending transaction and is a no-op without one; rollback() rolls back to the start of any pending transaction and is a no-op without one.

Source: https://docs.python.org/3.11/library/sqlite3.html

## Application design proposal (unexecuted)

1. Validate cents: reject bool, non-integer, or non-positive values with ValueError.
2. Reject source == destination with ValueError.
3. Use parameterized UPDATE statements with qmark placeholders for source and destination account ids.
4. Debit source first with a conditional UPDATE ... WHERE id = ? AND balance_cents >= ?; check rowcount to detect nonexistent account or insufficient funds and raise ValueError.
5. Credit destination with UPDATE ... WHERE id = ?; check rowcount to detect nonexistent destination and raise ValueError.
6. Wrap the two updates in `with conn:` so clean exit commits both and any exception rolls back the whole transfer; the context manager does not close the connection.
7. Let sqlite3 exceptions propagate after rollback; the connection remains open and outside a transaction.

## Test ideas (unexecuted)

- Normal: transfer 100 cents between two existing accounts; both balances update and commit persists.
- Boundary: transfer exactly 1 cent succeeds; transfer 0 or negative raises ValueError.
- Type: bool True, float 1.5, and string "100" raise ValueError.
- Identical accounts: source == destination raises ValueError.
- Nonexistent source or destination raises ValueError.
- Insufficient funds raises ValueError and leaves both balances unchanged.
- Failure path: force the credit UPDATE to fail (e.g., monkeypatch execute to raise sqlite3.OperationalError on the second update); verify rollback restores the source balance and the exception propagates.
- Connection lifetime: after success and after failure, conn remains open and no transaction is pending.

## Research handoff

Status: PARTIAL
This is incomplete research; unresolved requirements remain unverified.

### Unresolved requirements
- Give actionable guidance and failure-path tests for the transfer task with source citations and limitations; do not claim unexecuted code was tested.
  - Gap: Actionable guidance and failure-path test ideas are provided as unexecuted proposals, but no source directly documents the specific transfer helper pattern; the proposals are application design, not fetched evidence.
  - Next action: No further search required for the core API facts; coding agent should apply the documented transaction, context manager, and binding behavior.

### Proposed implementation steps (application design)
- Validate cents as a strictly positive integer, rejecting bool and non-integer types.
- Reject identical source and destination accounts.
- Use parameterized UPDATE statements with qmark placeholders.
- Debit source conditionally and check rowcount for existence and sufficient funds.
- Credit destination and check rowcount for existence.
- Wrap both updates in `with conn:` for atomic commit/rollback.
- Let sqlite3 exceptions propagate; connection remains open and outside a transaction.

### Proposed tests (not executed)
- Normal transfer commits both updates.
- Boundary: 1 cent succeeds; 0 or negative raises ValueError.
- Type: bool, float, string raise ValueError.
- Identical accounts raise ValueError.
- Nonexistent source or destination raises ValueError.
- Insufficient funds raises ValueError and leaves balances unchanged.
- Failure path: force credit UPDATE to fail; verify rollback and exception propagation.
- Connection lifetime: open and no pending transaction after success and failure.

## Evidence

- **C1** (line 5) → S1
  - Quote: If the connection attribute isolation_level is not None , new transactions are implicitly opened before execute() and executemany() executes INSERT , UPDATE , DELETE , or REPLACE statements; for other statements, no implicit transaction handling is performed. Use the commit() and rollback() methods to respectively commit and roll back pending transactions.
  - Conditions: Python 3.11 official documentation; applies when isolation_level is not None.
- **C2** (line 6) → S1
  - Quote: A Connection object can be used as a context manager that automatically commits or rolls back open transactions when leaving the body of the context manager. If the body of the with statement finishes without exceptions, the transaction is committed. If this commit fails, or if the body of the with statement raises an uncaught exception, the transaction is rolled back. If there is no open transaction upon leaving the body of the with statement, the context manager is a no-op. Note The context manager neither implicitly opens a new transaction nor closes the connection.
  - Conditions: Python 3.11 official documentation.
- **C3** (line 7) → S1
  - Quote: An SQL statement may use one of two kinds of placeholders: question marks (qmark style) or named placeholders (named style). For the qmark style, parameters must be a sequence whose length must match the number of placeholders, or a ProgrammingError is raised. For the named style, parameters should be an instance of a dict (or a subclass), which must contain keys for all named parameters; any extra items are ignored.
  - Conditions: Python 3.11 official documentation; PEP 249 numeric placeholders are not supported.
- **C4** (line 8) → S2
  - Quote: commit ( ) ¶ Commit any pending transaction to the database. If there is no open transaction, this method is a no-op. rollback ( ) ¶ Roll back to the start of any pending transaction. If there is no open transaction, this method is a no-op.
  - Conditions: Python 3.11 official documentation.

- S1: <https://docs.python.org/3.11/library/sqlite3.html>; event: `event-4`; origin: `public_web_fetch`; partial text; full source unverified
- S2: <https://docs.python.org/3.11/library/sqlite3.html>; event: `event-2`; origin: `public_web_fetch`; partial text; full source unverified

Quotes establish provenance, not semantic support.
