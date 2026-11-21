## Research findings

The Semiconductor Industry Association reported that global semiconductor sales were $517.7 billion in the third quarter of 2026, an increase of 24.1% compared with the second quarter of 2026.
Source: https://example.org/mid-test/source-cards/2fb38d5de0e8aab69d385d1d

World Semiconductor Trade Statistics forecast that the global semiconductor market would grow a further 27 percent in 2027, reaching approximately USD 1.9 trillion.
Source: https://example.org/mid-test/source-cards/e459d5daa106556c65231765

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- Step 1: Present C1 as the measured quarter finding, stating the period (Q3 2026), the unit (US$517.7 billion) and the comparator (an increase of 24.1% versus Q2 2026), per C1.
- Step 2: Present C2 as the forward-looking finding, labeling it explicitly as a WSTS forecast for 2027 (not an observed result), with the growth rate (27 percent) and approximate level (about USD 1.9 trillion), per C2.
- Step 3: Keep the two provenance classes distinct: label C1 as the industry association's measured quarter and C2 as a dated forecast, and note that both are bounded excerpts from supplied local study cards rather than fresh web retrieval, per C1 and C2 limitations.
- Step 4: Route any client-facing recommendation, release or publication to the team, since this role brief owns only the two slide-ready findings and the handoff.

### Proposed tests (not executed)
- Unexecuted example: if a slide states the Q3 2026 sales figure without the Q2 2026 comparator, the expected outcome is a criterion failure because the brief requires the measured quarter with its comparator (C1).
- Unexecuted example: if a slide presents the 2027 WSTS figure as an observed result rather than a forecast, the expected outcome is a criterion failure because the brief requires forecast uncertainty to be preserved (C2).

## Evidence

- **C1** (line 3) → S1
  - Quote: Source metadata: Semiconductor Industry Association. Publication date 2026-11-03. Title: Global Semiconductor Sales Increase 24.1% from Q2 2026 to Q3 2026. Verbatim source excerpt: global semiconductor sales were $517.7 billion during the third quarter of 2026, an increase of 24.1% compared to the second quarter of 2026. Upstream publication: https://www.semiconductors.org/global-semiconductor-sales-increase-24-1-from-q2-2026-to-q3-2026/ This complete local study card contains a bounded excerpt of the upstream publication.
  - Conditions: Bounded excerpt from a local study card; the card is a simulated record, not independent verification of the upstream publication.
- **C2** (line 6) → S2
  - Quote: Source metadata: World Semiconductor Trade Statistics. Publication date 2026-06-02. Title: Global Semiconductor Market Surges Beyond USD 1.5 Trillion in 2026 Driven by Extraordinary Memory Expansion. Verbatim source excerpt: For 2027, WSTS forecasts the global semiconductor market to grow a further 27 percent, reaching approximately USD 1.9 trillion. Upstream publication: https://www.wsts.org/esraCMS/extension/media/f/WST/7618/WSTS_FC-Release-2026-May.pdf This complete local study card contains a bounded excerpt of the upstream publication.
  - Conditions: This is a dated forecast (card publication date 2026-06-02), not an observed outcome; the figure is approximate and the forecast may not materialize.

- S1: <https://example.org/mid-test/source-cards/2fb38d5de0e8aab69d385d1d>; event: `mid-s3t2-source-1`; origin: `assigned local artifact: local_evidence_card_with_primary_excerpt`
- S2: <https://example.org/mid-test/source-cards/e459d5daa106556c65231765>; event: `mid-s3t2-source-2`; origin: `assigned local artifact: local_evidence_card_with_primary_excerpt`

Quotes establish provenance, not semantic support.
