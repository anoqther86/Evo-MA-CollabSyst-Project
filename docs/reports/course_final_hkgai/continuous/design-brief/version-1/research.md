## Research findings

The course task defines three rules for the studio locker assignment: an occupied locker must never be reassigned; a free accessible locker is reserved for a visitor who requests accessibility; and if no eligible locker is free, the visitor is added to the waiting list.
Source: urn:evoma:prompt:b70949215242d077d1c796edbf707ccb9fd8c6852b7c98943bed6850286dbf3a

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- Step 1: Receive the visitor request and determine whether the visitor requests accessibility (C1).
- Step 2: Exclude every occupied locker from eligibility, because an occupied locker must never be reassigned (C1).
- Step 3: If the visitor requests accessibility and a free accessible locker exists, that locker is reserved for this visitor; if no free accessible locker exists, fall through to the waiting-list branch (C1).
- Step 4: If the visitor does not request accessibility, treat free lockers as eligible; the task does not define general eligibility for non-accessible visitors, so whether a free accessible locker may be used is an explicit design assumption to be confirmed (C1).
- Step 5: If at least one eligible free locker exists, assign one such locker to the visitor (C1).
- Step 6: If no eligible locker is free, add the visitor to the waiting list instead of reassigning an occupied locker (C1).

### Proposed tests (not executed)
- Unexecuted boundary example 1: all lockers are occupied, and a visitor requests accessibility. Expected outcome: no locker is reassigned; the visitor is added to the waiting list (C1).
- Unexecuted boundary example 2: a free accessible locker exists, and a visitor who requests accessibility arrives while no other free locker is available. Expected outcome: the free accessible locker is assigned to this visitor, because it is reserved for a visitor who requests accessibility (C1).

## Evidence

- **C1** (line 3) → S1
  - Quote: A studio assigns lockers. The course task defines three rules: an occupied locker must never be reassigned; a free accessible locker is reserved for a visitor who requests accessibility; if no eligible locker is free, add the visitor to the waiting list. Give the Coder a short decision procedure and two concrete boundary examples. No implementation is requested. Write the research handoff to research.md using files.write, mode create.
  - Conditions: The prompt states the rules; it does not define what makes a locker 'eligible' beyond the accessibility reservation, nor the waiting-list ordering.

- S1: <urn:evoma:prompt:b70949215242d077d1c796edbf707ccb9fd8c6852b7c98943bed6850286dbf3a>; event: `task-input-b70949215242d077d1c796ed`; origin: `supplied task prompt`

Quotes establish provenance, not semantic support.
