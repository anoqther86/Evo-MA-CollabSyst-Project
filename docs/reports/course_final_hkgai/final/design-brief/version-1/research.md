## Research findings

The course task defines three rules for locker assignment: an occupied locker must never be reassigned; a free accessible locker is reserved for a visitor who requests accessibility; and if no eligible locker is free, the visitor is added to the waiting list.
Source: urn:evoma:prompt:b70949215242d077d1c796edbf707ccb9fd8c6852b7c98943bed6850286dbf3a

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- Step 1: Receive the visitor request and note whether the visitor requests accessibility (claim C1).
- Step 2: If the visitor requests accessibility, look for a free accessible locker; if one exists, assign it and stop (claim C1).
- Step 3: If the visitor does not request accessibility, look for a free non-accessible locker; if one exists, assign it and stop. Do not assign a free accessible locker to a non-requesting visitor, because it is reserved for requesters (claim C1).
- Step 4: If no eligible free locker exists, do not reassign any occupied locker; add the visitor to the waiting list and stop (claim C1).

### Proposed tests (not executed)
- Unexecuted boundary example 1: all lockers occupied, visitor requests accessibility — expected outcome: no reassignment of any occupied locker; visitor is added to the waiting list (claim C1).
- Unexecuted boundary example 2: a free accessible locker exists and the visitor requests accessibility — expected outcome: the free accessible locker is assigned to the visitor, not held back or given to a non-requesting visitor (claim C1).

## Evidence

- **C1** (line 3) → S1
  - Quote: A studio assigns lockers. The course task defines three rules: an occupied locker must never be reassigned; a free accessible locker is reserved for a visitor who requests accessibility; if no eligible locker is free, add the visitor to the waiting list.
  - Conditions: The prompt states the rules; it does not define what makes a locker 'eligible' beyond accessibility, nor the waiting-list ordering.

- S1: <urn:evoma:prompt:b70949215242d077d1c796edbf707ccb9fd8c6852b7c98943bed6850286dbf3a>; event: `task-input-b70949215242d077d1c796ed`; origin: `supplied task prompt`

Quotes establish provenance, not semantic support.
