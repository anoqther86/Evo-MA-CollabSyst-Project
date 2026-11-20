## Research findings

Returns a synchronized (thread-safe) list backed by the specified list.
Source: https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html

## Evidence

- **C1** (line 3) → S1
  - Quote: Returns a synchronized (thread-safe) list backed by the specified list.
  - Conditions: documented list wrapper

- S1: <https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html>; event: `fetch-event-1`; origin: `snapshot`
