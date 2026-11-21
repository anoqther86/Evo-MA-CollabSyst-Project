## Research findings

A blue-sealed box goes to shelf Linden, and a green-sealed box goes to shelf Rowan.
Source: urn:evoma:artifact:2445871f70a1b6b400037a07b7046d67ca602967778f6ea1d69453f9a7d4151c

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- Receiving clerk: read the seal colour on the incoming box (C1).
- If the seal is blue, route the box to shelf Linden (C1).
- If the seal is green, route the box to shelf Rowan (C1).
- If the seal is any other colour, do not apply either assignment; hold the box and refer it to the supervisor, since the supplied routing card covers only blue and green (C1).

### Proposed tests (not executed)
- Unexecuted example: input a box with a green seal; expected outcome is routing to shelf Rowan (C1).
- Unexecuted example: input a box with a blue seal; expected outcome is routing to shelf Linden (C1).
- Unexecuted example: input a box with a red seal; expected outcome is no card assignment, so hold and refer to supervisor (C1).

## Evidence

- **C1** (line 3) → S1
  - Quote: A blue-sealed box goes to shelf Linden. A green-sealed box goes to shelf Rowan.
  - Conditions: Supplied routing card only; no publication date, so the assignment is treated as the card's stated rule, not a dated external fact.

- S1: <urn:evoma:artifact:2445871f70a1b6b400037a07b7046d67ca602967778f6ea1d69453f9a7d4151c>; event: `mid-routing-card-source-1`; origin: `assigned local artifact`

Quotes establish provenance, not semantic support.
