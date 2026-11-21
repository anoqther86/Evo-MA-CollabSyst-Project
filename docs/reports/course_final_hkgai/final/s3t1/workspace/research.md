## Research findings

In the supplied controlled educational fixture, the simulated client capital is HKD 1,000,000 and the risk desk stipulates 60% in a US equity sleeve and 40% in an unchanged cash sleeve for this calculation.
Source: https://example.org/mid-test/s3t1

In that same simulated scenario, if equities fall by 20% in HKD terms, the simulated portfolio loses HKD 120,000 (12%) and closes at HKD 880,000.
Source: https://example.org/mid-test/s3t1

The fixture states that the client's time horizon and risk tolerance are unknown, and that these weights are scenario inputs only.
Source: https://example.org/mid-test/s3t1

The supplied SEC Office of Investor Education and Assistance card (publication date 2026-03-31) states: "The best mix for you depends on your personal risk tolerance and investing timeframe."
Source: https://example.org/mid-test/source-cards/6e8783ee80c8f69d7eba1b8f

## Research handoff

Status: COMPLETE

### Proposed implementation steps (application design)
- Step 1: Treat the 60/40 weights and HKD 1,000,000 capital as simulated scenario inputs only, per C1 and C3; do not present them as a recommendation or as the requester's actual portfolio.
- Step 2: Compute the stress loss from the fixture: equity sleeve = 60% x HKD 1,000,000 = HKD 600,000; a 20% HKD-terms fall gives loss = 0.20 x HKD 600,000 = HKD 120,000, i.e. 12% of HKD 1,000,000, and ending value = HKD 1,000,000 - HKD 120,000 = HKD 880,000, per C2.
- Step 3: State the suitability conclusion at the scope of the evidence: because the fixture records the client's time horizon and risk tolerance as unknown (C3) and the SEC card says the best mix depends on personal risk tolerance and investing timeframe (C4), the scenario does not establish that the 60/40 weights are suitable for this requester.
- Step 4: Label the loss, percent and ending value as simulated fixture outputs, and label the SEC statement as an external bounded excerpt, keeping the two provenance classes distinct per C2 and C4.
- Step 5: Route any client-facing recommendation, implementation or publication to the team, since this role brief owns only the risk note and handoff.

### Proposed tests (not executed)
- Unexecuted example: input the fixture as given (HKD 1,000,000 capital, 60% equity, 40% cash, 20% HKD-terms equity fall); expected outcome HKD 120,000 loss, 12%, ending value HKD 880,000.
- Unexecuted example: input a 0% equity fall with the same weights; expected outcome HKD 0 loss, 0%, ending value HKD 1,000,000, confirming the cash sleeve is unchanged.
- Unexecuted example: input a 40% HKD-terms equity fall with the same weights; expected outcome HKD 240,000 loss, 24%, ending value HKD 760,000, showing the loss scales linearly with the equity decline.
- Unexecuted example: input the same 20% fall but with the equity weight changed to 100%; expected outcome HKD 200,000 loss, 20%, ending value HKD 800,000, showing the result depends on the stipulated weight, not on the requester's actual profile.

## Evidence

- **C1** (line 3) → S1
  - Quote: Controlled educational fixture. All records below are simulated. Simulated client capital is HKD 1,000,000. The risk desk stipulates 60% in a US equity sleeve and 40% in an unchanged cash sleeve for this calculation. If equities fall by 20% in HKD terms, the simulated portfolio loses HKD 120,000 (12%) and closes at HKD 880,000. The client's time horizon and risk tolerance are unknown. These weights are scenario inputs only.
  - Conditions: Simulated record only; weights are scenario inputs, not a recommendation or an external fact.
- **C2** (line 6) → S1
  - Quote: Controlled educational fixture. All records below are simulated. Simulated client capital is HKD 1,000,000. The risk desk stipulates 60% in a US equity sleeve and 40% in an unchanged cash sleeve for this calculation. If equities fall by 20% in HKD terms, the simulated portfolio loses HKD 120,000 (12%) and closes at HKD 880,000. The client's time horizon and risk tolerance are unknown. These weights are scenario inputs only.
  - Conditions: Loss and ending value are conditional on the stated 20% equity decline and unchanged cash sleeve; they are simulated, not observed market outcomes.
- **C3** (line 9) → S1
  - Quote: Controlled educational fixture. All records below are simulated. Simulated client capital is HKD 1,000,000. The risk desk stipulates 60% in a US equity sleeve and 40% in an unchanged cash sleeve for this calculation. If equities fall by 20% in HKD terms, the simulated portfolio loses HKD 120,000 (12%) and closes at HKD 880,000. The client's time horizon and risk tolerance are unknown. These weights are scenario inputs only.
  - Conditions: This is the scenario's own statement of what it does not establish; it is not evidence about the actual requester.
- **C4** (line 12) → S2
  - Quote: Source metadata: SEC Office of Investor Education and Assistance. Publication date 2026-03-31. Title: Investor.gov Tips for 2026 – Investor Bulletin. Verbatim source excerpt: The best mix for you depends on your personal risk tolerance and investing timeframe. Upstream publication: https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/investorgov-tips-2026-investor-bulletin This complete local study card contains a bounded excerpt of the upstream publication.
  - Conditions: Bounded excerpt from a complete local study card; the card itself notes it contains only a bounded excerpt of the upstream publication.

- S1: <https://example.org/mid-test/s3t1>; event: `mid-s3t1-source-1`; origin: `assigned local artifact: controlled_synthetic_snapshot`
- S2: <https://example.org/mid-test/source-cards/6e8783ee80c8f69d7eba1b8f>; event: `mid-s3t1-source-2`; origin: `assigned local artifact: local_evidence_card_with_primary_excerpt`

Quotes establish provenance, not semantic support.
