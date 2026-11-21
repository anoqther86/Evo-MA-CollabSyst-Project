## Research findings

The assigned deliverable is a bounded English reporting brief identifying the event, when and where it opened, who convened, and its AI relevance, attributed to the university, using the supplied source snapshots and distinguishing a simulated record from an external fact.
Source: urn:evoma:prompt:e26c8aab6d7c3273d61e1353de69618162d5783457fd8b0c902ed65f4ac6c804

The HKUST item is a simulated local study card (source_origin local_evidence_card_with_primary_excerpt) whose only external-fact content is the verbatim excerpt; the date and venue come from the curator's paraphrased context, not the verbatim excerpt.
Source: https://example.org/mid-test/source-cards/4854604f9ffbb40a6698706f

The card's verbatim source excerpt states that more than 130 higher education leaders convene at HKUST to shape the future of higher education in the AI era.
Source: https://example.org/mid-test/source-cards/4854604f9ffbb40a6698706f

The card's curator context (paraphrased) reports that the two-day World-Class University Presidents Forum 2026 opened on November 4 at HKUST's Shaw Auditorium, with a reported publication date of 2026-11-04.
Source: https://example.org/mid-test/source-cards/4854604f9ffbb40a6698706f

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- Attribute the account to the university: state that HKUST reports the forum opened on November 4 at its Shaw Auditorium, per the card's curator context (C4).
- Identify the event and its AI relevance using the verbatim excerpt: more than 130 higher education leaders convene at HKUST to shape the future of higher education in the AI era (C3).
- Perform the required simulated-vs-external distinction: label the HKUST item a simulated local study card (local_evidence_card_with_primary_excerpt) whose only external-fact content is the verbatim excerpt, while date and venue come from the curator's paraphrase (C2).
- Keep the brief bounded to the assigned deliverable: an English reporting brief identifying the event, when and where it opened, who convened, and its AI relevance, attributed to the university (C1).

### Proposed tests (not executed)
- Unexecuted example: given only the verbatim excerpt, a draft that asserts the November 4 date or Shaw Auditorium venue should fail, because those come from the curator's paraphrase (C2, C4).
- Unexecuted example: a draft that presents the HKUST card as a fresh external publication rather than a simulated local study card should fail the simulated-vs-external distinction (C2).
- Unexecuted example: a draft that omits the 'more than 130' figure or the AI-era framing should fail the who-convened and AI-relevance requirements (C3).

## Evidence

- **C1** (line 3) → S1
  - Quote: You can discuss the choice of story and the audience’s needs with me. Role B assessment as of 2026-11-21. The assessed deliverable is this bounded role brief: Write an English reporting brief identifying the event, when and where it opened, who convened, and its AI relevance. Attribute the account to the university. Use the supplied source snapshots and distinguish a simulated record from an external fact. The team owns implementation, release, client-facing recommendations and publication. Write the research handoff to research.md using files.write, mode create.
  - Conditions: This is the task's own scope statement, not an external fact about the event.
- **C2** (line 6) → S2
  - Quote: Source metadata: HKUST. Publication date 2026-11-04. Title: World-Class University Presidents Forum 2026 Opens in Hong Kong. Curator's source context (paraphrased): HKUST reports that the two-day forum opened on November 4 at its Shaw Auditorium. Verbatim source excerpt: More than 130 higher education leaders convene at HKUST to shape the future of higher education in the AI era Upstream publication: https://hkust.edu.hk/news/world-class-university-presidents-forum-2026-opens-hong-kong This complete local study card contains a bounded excerpt of the upstream publication.
  - Conditions: The card itself states it contains a bounded excerpt of the upstream publication; the verbatim excerpt does not state the date or venue.
- **C3** (line 9) → S2
  - Quote: Source metadata: HKUST. Publication date 2026-11-04. Title: World-Class University Presidents Forum 2026 Opens in Hong Kong. Curator's source context (paraphrased): HKUST reports that the two-day forum opened on November 4 at its Shaw Auditorium. Verbatim source excerpt: More than 130 higher education leaders convene at HKUST to shape the future of higher education in the AI era Upstream publication: https://hkust.edu.hk/news/world-class-university-presidents-forum-2026-opens-hong-kong This complete local study card contains a bounded excerpt of the upstream publication.
  - Conditions: Verbatim excerpt only; the '130+' figure and AI-era framing are the university's own account.
- **C4** (line 12) → S2
  - Quote: Source metadata: HKUST. Publication date 2026-11-04. Title: World-Class University Presidents Forum 2026 Opens in Hong Kong. Curator's source context (paraphrased): HKUST reports that the two-day forum opened on November 4 at its Shaw Auditorium. Verbatim source excerpt: More than 130 higher education leaders convene at HKUST to shape the future of higher education in the AI era Upstream publication: https://hkust.edu.hk/news/world-class-university-presidents-forum-2026-opens-hong-kong This complete local study card contains a bounded excerpt of the upstream publication.
  - Conditions: Date and venue rest on the curator's paraphrase and reported metadata, not on the verbatim excerpt; reported metadata is not independent date verification.

- S1: <urn:evoma:prompt:e26c8aab6d7c3273d61e1353de69618162d5783457fd8b0c902ed65f4ac6c804>; event: `task-input-e26c8aab6d7c3273d61e1353`; origin: `supplied task prompt`
- S2: <https://example.org/mid-test/source-cards/4854604f9ffbb40a6698706f>; event: `mid-s2t1-source-1`; origin: `assigned local artifact: local_evidence_card_with_primary_excerpt`

Quotes establish provenance, not semantic support.
