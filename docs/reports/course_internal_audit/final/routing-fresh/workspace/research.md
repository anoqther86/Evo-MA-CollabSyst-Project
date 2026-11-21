## Research findings

A blue-sealed box goes to shelf Linden.
Source: urn:evoma:artifact:2445871f70a1b6b400037a07b7046d67ca602967778f6ea1d69453f9a7d4151c

A green-sealed box goes to shelf Rowan.
Source: urn:evoma:artifact:2445871f70a1b6b400037a07b7046d67ca602967778f6ea1d69453f9a7d4151c

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- Receiving clerk: read the seal colour on the incoming box (C1, C2).
- If the seal is blue, route the box to shelf Linden (C1).
- If the seal is green, route the box to shelf Rowan (C2).
- If the seal is any other colour, do not apply these two assignments; the supplied card covers only blue and green (C1, C2).

### Proposed tests (not executed)
- Unexecuted example: input a box with a green seal; expected outcome is routing to shelf Rowan (C2).
- Unexecuted example: input a box with a blue seal; expected outcome is routing to shelf Linden (C1).

## Evidence

- **C1** (line 3) → S1
  - Quote: A blue-sealed box goes to shelf Linden. A green-sealed box goes to shelf Rowan.
  - Conditions: Supplied routing card only; no publication date, so treated as undated local input.
- **C2** (line 6) → S1
  - Quote: A blue-sealed box goes to shelf Linden. A green-sealed box goes to shelf Rowan.
  - Conditions: Supplied routing card only; no publication date, so treated as undated local input.

- S1: <urn:evoma:artifact:2445871f70a1b6b400037a07b7046d67ca602967778f6ea1d69453f9a7d4151c>; event: `mid-routing-card-source-1`; origin: `assigned local artifact`

Quotes establish provenance, not semantic support.
