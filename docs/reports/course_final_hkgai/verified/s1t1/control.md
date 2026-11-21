## Research findings

The SQLite documentation describes database transaction concurrency: separate connections can read concurrently, but only one write transaction can run at a time.
Source: https://www.sqlite.org/lang_transaction.html

A booking connection trying to upgrade its read transaction can receive SQLITE_BUSY when another connection has already modified or is modifying the database.
Source: https://www.sqlite.org/lang_transaction.html

## Evidence

- **C1** (line 3) → S1
  - Quote: SQLite supports multiple simultaneous read transactions coming from separate database connections, possibly in separate threads or processes, but only one simultaneous write transaction.
- **C2** (line 6) → S1
  - Quote: If some other database connection has already modified the database or is already in the process of modifying the database, then upgrading to a write transaction is not possible and the write statement will fail with SQLITE_BUSY .

- S1: <https://www.sqlite.org/lang_transaction.html>; event: `mid-s1t1-source-1`; origin: `live_official_page_fulltext_snapshot`
