# Python 3.11 sqlite3 atomic transfer research

Use `conn.commit()` to commit a pending transaction; if no transaction is open, it is a no-op.

Use `conn.rollback()` to roll back to the start of a pending transaction; if no transaction is open, it is a no-op.

A `Connection` used as a context manager commits on normal exit and rolls back if the body raises an uncaught exception or the commit fails.

The context manager neither implicitly opens a new transaction nor closes the connection.

Use qmark placeholders (`?`) with a sequence of parameters, or named placeholders with a dict.

`sqlite3.Error` is the base class of the module's exceptions and can be used to catch all sqlite3 errors.

Source: https://docs.python.org/3.11/library/sqlite3.html

## Evidence

- **C1** (line 3) → S1
  - Quote: Commit any pending transaction to the database. If there is no open transaction, this method is a no-op.
  - Conditions: Python 3.11 sqlite3 documentation; applies to the supplied connection's pending transaction.
- **C2** (line 5) → S1
  - Quote: Roll back to the start of any pending transaction. If there is no open transaction, this method is a no-op.
  - Conditions: Python 3.11 sqlite3 documentation; applies to the supplied connection's pending transaction.
- **C3** (line 7) → S2
  - Quote: If the body of the with statement finishes without exceptions, the transaction is committed. If this commit fails, or if the body of the with statement raises an uncaught exception, the transaction is rolled back.
  - Conditions: Python 3.11 sqlite3 documentation; context manager behavior applies when leaving the with body.
- **C4** (line 9) → S2
  - Quote: The context manager neither implicitly opens a new transaction nor closes the connection.
  - Conditions: Python 3.11 sqlite3 documentation; the connection remains open and must be closed manually.
- **C5** (line 11) → S2
  - Quote: An SQL statement may use one of two kinds of placeholders: question marks (qmark style) or named placeholders (named style). For the qmark style, parameters must be a sequence whose length must match the number of placeholders, or a ProgrammingError is raised. For the named style, parameters should be an instance of a dict (or a subclass), which must contain keys for all named parameters; any extra items are ignored.
  - Conditions: Python 3.11 sqlite3 documentation; PEP 249 numeric placeholders are not supported.
- **C6** (line 13) → S3
  - Quote: The base class of the other exceptions in this module. Use this to catch all errors with one single except statement.
  - Conditions: Python 3.11 sqlite3 documentation; sqlite3.Error is a subclass of Exception.

- S1: <https://docs.python.org/3.11/library/sqlite3.html>; event: `event-2`; origin: `public_web_fetch`; partial text; full source unverified
- S2: <https://docs.python.org/3.11/library/sqlite3.html>; event: `event-4`; origin: `public_web_fetch`; partial text; full source unverified
- S3: <https://docs.python.org/3.11/library/sqlite3.html>; event: `event-3`; origin: `public_web_fetch`; partial text; full source unverified

Quotes establish provenance, not semantic support.
