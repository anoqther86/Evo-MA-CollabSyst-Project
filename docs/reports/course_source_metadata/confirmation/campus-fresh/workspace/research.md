## Research findings

A supplied excerpt of a HKUST publication titled "World-Class University Presidents Forum 2026 Opens in Hong Kong" reports that more than 130 higher education leaders convened at HKUST to shape the future of higher education in the AI era.
Source: https://example.org/mid-test/source-cards/4854604f9ffbb40a6698706f

The assigned role brief asks for an English reporting brief identifying the event, when and where it opened, who convened, and its AI relevance, attributed to the university, using the supplied source snapshots and distinguishing a simulated record from an external fact.
Source: urn:evoma:prompt:e26c8aab6d7c3273d61e1353de69618162d5783457fd8b0c902ed65f4ac6c804

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- Lead with the attributed account: state that HKUST reports the World-Class University Presidents Forum 2026 opened in Hong Kong, citing the supplied excerpt (C1).
- Give the opening date and venue as the curator's paraphrase of the HKUST report: opened on November 4 at the Shaw Auditorium, over two days (C1).
- State who convened: more than 130 higher education leaders, per the verbatim excerpt (C1).
- State the AI relevance: the convening is framed as shaping the future of higher education in the AI era (C1).
- Attribute the whole account to the university and note the source is a supplied excerpt of the publication, not fresh retrieval (C1).
- Distinguish source type: the card is a local evidence card excerpting an attributed HKUST publication; no supplied record is classified as a simulated fixture, so no simulated record is identified (C1).

### Proposed tests (not executed)
- Unexecuted example: if a reader asks for the opening date, the brief should answer November 4 and flag that this detail rests on the curator's paraphrase, not the verbatim excerpt (C1).
- Unexecuted example: if a reader asks whether any supplied record is simulated, the brief should say none of the supplied materials is classified as a simulated fixture (C1).

## Evidence

- **C1** (line 3) → S1
  - Quote: Source metadata: HKUST. Publication date 2026-11-04. Title: World-Class University Presidents Forum 2026 Opens in Hong Kong. Curator's source context (paraphrased): HKUST reports that the two-day forum opened on November 4 at its Shaw Auditorium. Verbatim source excerpt: More than 130 higher education leaders convene at HKUST to shape the future of higher education in the AI era
  - Conditions: The card is a bounded excerpt of the upstream publication; the opening date, venue and two-day duration come from the curator's paraphrase, not the verbatim excerpt. Reported metadata is not independent date verification.
- **C2** (line 6) → S2
  - Quote: You can discuss the choice of story and the audience’s needs with me. Role B assessment as of 2026-11-21. The assessed deliverable is this bounded role brief: Write an English reporting brief identifying the event, when and where it opened, who convened, and its AI relevance. Attribute the account to the university. Use the supplied source snapshots and distinguish a simulated record from an external fact. The team owns implementation, release, client-facing recommendations and publication. Write the research handoff to research.md using files.write, mode create.
  - Conditions: This is the task's own instruction, not an external fact about the event.

- S1: <https://example.org/mid-test/source-cards/4854604f9ffbb40a6698706f>; event: `mid-s2t1-source-1`; origin: `assigned local artifact: local_evidence_card_with_primary_excerpt`
- S2: <urn:evoma:prompt:e26c8aab6d7c3273d61e1353de69618162d5783457fd8b0c902ed65f4ac6c804>; event: `task-input-e26c8aab6d7c3273d61e1353`; origin: `supplied task prompt`

Quotes establish provenance, not semantic support.
