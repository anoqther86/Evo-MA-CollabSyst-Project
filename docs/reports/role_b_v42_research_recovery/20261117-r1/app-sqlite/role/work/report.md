# Python 3.11 sqlite3 Atomic Transfer Research Handoff

## Sourced facts

- A Connection object can be used as a context manager that automatically commits or rolls back open transactions when leaving the body of the context manager.
- If the body of the with statement finishes without exceptions, the transaction is committed; if this commit fails, or if the body of the with statement raises an uncaught exception, the transaction is rolled back.
- The context manager neither implicitly opens a new transaction nor closes the connection.
- If there is no open transaction upon leaving the body of the with statement, the context manager is a no-op.
- An SQL statement may use one of two kinds of placeholders: question marks (qmark style) or named placeholders (named style); for the qmark style, parameters must be a sequence whose length must match the number of placeholders, or a ProgrammingError is raised.
- ProgrammingError is raised for sqlite3 API programming errors, for example supplying the wrong number of bindings to a query, or trying to operate on a closed Connection.

Source: https://docs.python.org/3.11/library/sqlite3.html

## Application design proposals (unexecuted)

These are proposed implementation steps for the coding agent, not documented facts or executed tests.

1. Validate `cents` as a strictly positive `int` and reject `bool` explicitly before any SQL operation; this follows the requirement that only a strictly positive integer amount is accepted.
2. Validate `source != destination` and reject identical accounts with `ValueError` before SQL execution.
3. Use one cursor on the caller-supplied connection and parameterize account identifiers as SQL values with qmark placeholders, e.g. `UPDATE accounts SET balance_cents = balance_cents - ? WHERE id = ?` and `UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?`; this applies the parameter-binding fact in C5.
4. Wrap the two updates in `with conn:` so a successful body commits both updates together and an uncaught database exception rolls back the whole transfer; this applies the context-manager facts in C1 and C2.
5. Check `cursor.rowcount` after each update to detect nonexistent accounts and raise `ValueError`; this is an application design proposal based on the documented rowcount behavior, not a fetched claim in this report.
6. Enforce insufficient funds with a guarded debit, e.g. `UPDATE accounts SET balance_cents = balance_cents - ? WHERE id = ? AND balance_cents >= ?`, then check `rowcount`; this is an application design proposal, not a fetched claim in this report.
7. Do not call `conn.close()`; the context manager neither opens a new transaction nor closes the connection, so the caller's connection remains open and outside a transaction after success or failure.

## Proposed failure-path tests (unexecuted)

- Nonpositive, noninteger, and `bool` amounts raise `ValueError` before any SQL operation.
- Identical source and destination raise `ValueError`.
- Nonexistent source or destination raises `ValueError`.
- Insufficient source balance raises `ValueError` and leaves both balances unchanged.
- A database exception during the recipient credit propagates and rolls back the source debit.
- After success, both updates are committed and the connection remains open outside a transaction.
- After failure, the connection remains open outside a transaction.

## Limitations

- The fetched documentation is Python 3.11 official documentation, but the retrieved body is partial; the transaction-control section is cut off at the end of the available window, so the complete wording of the remaining transaction-control explanation was not inspected.
- The report does not claim that any code was executed or tested.

## Research handoff

Status: PARTIAL
This is incomplete research; unresolved requirements remain unverified.

### Unresolved requirements
- Give actionable guidance and failure-path tests for the transfer task with source citations and limitations; do not claim unexecuted code was tested.
  - Gap: The report provides actionable guidance and failure-path test ideas, but the complete transaction-control explanation was not inspected because the fetched body is partial and the final window ends before the full transaction-control section.
  - Next action: Fetch the remaining transaction-control section if a further window is available, or explicitly retain this limitation in the final report.

### Proposed implementation steps (application design)
- Validate cents as a strictly positive int and reject bool before SQL.
- Validate source != destination.
- Use one cursor and qmark parameter binding for account identifiers.
- Wrap the two updates in with conn: for atomic commit/rollback.
- Check rowcount to detect nonexistent accounts and insufficient funds.
- Do not close the caller's connection.

### Proposed tests (not executed)
- Nonpositive, noninteger, and bool amounts raise ValueError.
- Identical accounts raise ValueError.
- Nonexistent accounts raise ValueError.
- Insufficient funds raise ValueError and leave balances unchanged.
- Database exception during recipient credit propagates and rolls back source debit.
- After success, both updates are committed and connection remains open outside a transaction.
- After failure, connection remains open outside a transaction.

## Evidence

- **C1** (line 5) → S1
  - Quote: A Connection object can be used as a context manager that automatically commits or rolls back open transactions when leaving the body of the context manager.
  - Conditions: Python 3.11 official sqlite3 documentation; retrieved body is partial.
- **C2** (line 6) → S1
  - Quote: If the body of the with statement finishes without exceptions, the transaction is committed. If this commit fails, or if the body of the with statement raises an uncaught exception, the transaction is rolled back.
  - Conditions: Python 3.11 official sqlite3 documentation; retrieved body is partial.
- **C3** (line 7) → S1
  - Quote: The context manager neither implicitly opens a new transaction nor closes the connection.
  - Conditions: Python 3.11 official sqlite3 documentation; retrieved body is partial.
- **C4** (line 8) → S1
  - Quote: If there is no open transaction upon leaving the body of the with statement, the context manager is a no-op.
  - Conditions: Python 3.11 official sqlite3 documentation; retrieved body is partial.
- **C5** (line 9) → S1
  - Quote: An SQL statement may use one of two kinds of placeholders: question marks (qmark style) or named placeholders (named style). For the qmark style, parameters must be a sequence whose length must match the number of placeholders, or a ProgrammingError is raised.
  - Conditions: Python 3.11 official sqlite3 documentation; retrieved body is partial.
- **C6** (line 10) → S2
  - Quote: Exception raised for sqlite3 API programming errors, for example supplying the wrong number of bindings to a query, or trying to operate on a closed Connection .
  - Conditions: Python 3.11 official sqlite3 documentation; retrieved body is partial.

- S1: <https://docs.python.org/3.11/library/sqlite3.html>; event: `event-4`; origin: `public_web_fetch`; partial text; full source unverified
- S2: <https://docs.python.org/3.11/library/sqlite3.html>; event: `event-3`; origin: `public_web_fetch`; partial text; full source unverified

Quotes establish provenance, not semantic support.
