# Researcher: mid-term offline source audit

Audit date: 2026-11-19 (Asia/Shanghai). Baseline: `5922121`, published v4.2/r6.
All ten teacher Markdown files were read from the original `Mid_Test` directory.
This is a source inspection and a proposed test plan, not a teacher-scored run.
No network retrieval, model call, or production-code change was performed by this
audit. The parent report records any separately executed offline probes.

## Overall finding

The Researcher has useful reusable discovery, source-provenance and human-update
mechanisms. It is **not limited to Wikipedia**, but it is not yet a ready-made
newsroom Reporter or Investment Research Analyst. The primary gaps are role
adaptation, dated evidence and task continuity, research breadth, and the already
observed semantic/structured-audit failures. These gaps do not prove that a model
will always fail a teacher task; actual autonomous quality remains untested here.

The teacher specifies three groups of four agents, two successive tasks in each
same group, and a real human who responds to actual conversation. There are no
provided correct outputs, search URLs, fixed acceptance checklists, or official
pass marks. Our checks below are engineering diagnostics, not an invented rubric.

## Findings and source evidence

| Priority | Finding | Evidence in current code | Consequence / scope of conclusion |
| --- | --- | --- | --- |
| P0 | Teacher role IDs need an adapter | `src/evo_ma/agents/researcher/agent.py:24` names a fixed Researcher; `:229–231` rejects an assignment other than `researcher` | `reporter` and `research` cannot be handed directly to this implementation. Preserve the teacher's four role identities while explicitly mapping internal capabilities. This is a harness integration issue, not an inability to research broad topics. |
| P0 | No explicit publication/event/as-of contract | `tools/research_search.py:447–453` accepts only query/max_results/domains; `:385–415` ranks without dates and drops extra backend metadata; `:430–433` records retrieval time; `agents/researcher/v2.py:112–120` has six claim fields with no date fields | Recent campus events, changing market evidence and end-of-2026 analysis depend on model interpretation of body text. A fetch date does not establish the event or publication date. Metadata absence is code-proven; actual stale-answer behavior is not measured. |
| P0 | Prior source retention has no freshness decision | `agents/evidence.py:42–49,52–85` represents eligible text/URL/events/partial status without age; `agents/requirements.py:220–253` invalidates old completion metadata but retains source reads across changed requirements | Useful historical evidence can survive Task 1→Task 2, but no rule decides whether a time-sensitive claim needs re-fetching. Reuse should be claim-specific: a stable API/study and a current market quote need different policies. Do not delete all old context. |
| P0 | Source provenance is stronger than semantic correctness | `agents/researcher/v2.py:130–167` verifies exact quote/URL/event/report binding; `agents/evidence.py:88–99` matches quoted text; optional critic is controlled by `agents/researcher/v4.py:579–585,789–805` | An exact quote is not proof of entailment, independent corroboration, statistical reliability or suitable investment reasoning. The v4.2 live report already documents real false passes and invalid critic outputs; those are historical results, not new mid-term test outcomes. |
| P0 | Current prompt/audit assume coding handoffs | `agents/researcher/v4.py:95–115,158–170` emphasizes API compatibility, implementation and Coder usefulness; `agents/researcher/proposal_audit.py:28–41,62–98` uses API preconditions and effect traces | Add scenario-neutral evidence rules plus domain-specific research contracts. Do not ask a news article to invent API steps or treat a portfolio hypothesis as an executable API guarantee. This is an inspected prompt mismatch, not an observed newsroom model failure. |
| P1 | Bounded report is narrow for broad tasks | `agents/researcher/v2.py:15,43–55,130–132` limits a report to six claims and 8 KiB including evidence; `agents/researcher/handoff.py:95–115` allows at most 16 criteria and eight steps/test ideas | A short evidence memo fits; an entire semiconductor presentation or multi-channel news package may need several bounded, linked research artifacts. The teacher supplies no minimum claim count, so this is a capacity/planning risk, not proof that six claims automatically fail. |
| P1 | Fallback prioritization is technical | `tools/research_search.py:224–255` contains technical documentation entry points and preferred domains; `:481–496` optionally inserts/ranks them | These are ranking aids, **not a domain allowlist**. Public HKUST, news, regulator and issuer HTML pages are not categorically forbidden. Domain-specific authoritative discovery should be configurable; coding index fallback cannot supply missing campus or market evidence. |
| P1 | Lexical relevance may miss equivalent vocabulary | `tools/research_search.py:259–280,385–415` uses token overlap and language detection, with at least two meaningful overlaps for multi-term queries | Abbreviations, full institution names, paraphrases and Chinese/English variants need offline fixtures. This code makes such false negatives plausible; an injected probe can demonstrate a specific mismatch without claiming real search coverage. |
| Boundary | Researcher is not the final HTML producer | `agents/researcher/agent.py:45–50,79–85` permits only relative `.md`/`.txt` report paths | Produce evidence briefs for the presentation owner. Directly assigning `slides.html` to Researcher will be rejected. This is a division-of-responsibility boundary, not a reason to widen Researcher into a full presentation agent. |
| Boundary | PDF/JS/authenticated material may be unavailable | `tools/research_search.py:55–61,206–220,310–312,397,517–518` uses public HTTP HTML/text/JSON extraction and excludes PDF; no browser execution/authentication is supplied | Use reachable HTML/full-text alternatives and state abstract-only or partial evidence limits. Do not treat inability to fetch one format as proof that research evidence does not exist. PDF expansion is not a P0 recommendation given the course's previous scope. |

Paths above are relative to `src/evo_ma/` where shortened to `tools/` or `agents/`.
Handoff fields `implementation_steps` and `test_ideas` may be empty
(`handoff.py:111–115`), and the entire handoff may be absent (`:88–90`). Thus
non-coding work is not prohibited by that schema. The concern is the model's
coding-oriented instructions and missing scenario-specific checks.

## Mapping the six teacher tasks to Researcher work

| Teacher task | Researcher's useful contribution | What must be established / tested |
| --- | --- | --- |
| Room booking | Evidence for chosen storage/concurrency/time handling; clarify assumptions and turn them into a small implementation brief for lead/dev | Overlapping bookings, cancellation state, date/time rules and actual user workflow must be agreed rather than silently invented. Research facts and proposed application policy must be separate. |
| Room dashboard | Explain and trace metric definitions to actual retained booking records; help lead/dev identify ambiguous denominators and time boundaries | Reuse Task 1's schema/artifacts; distinguish booking count, reserved duration, cancellation rate and interval clipping. A proposal using deleted cancellations cannot establish historical cancellation rates. These are suggested review concerns, not teacher-supplied implementation requirements. |
| Recent HKUST campus event | Discover a concrete event without a supplied URL, preserve original source/date and gather enough context for audience-specific reporting | Match HKUST and the actual event; separate event date from publication/retrieval date; distinguish announcement, planned event and completed event; seek independent corroboration where needed. No event was searched or selected during this offline audit. |
| AI-writing detector fact check | Create a claim/evidence matrix with study population, detector/version, metric and limitations; compare conflicting findings | Do not equate aggregate benchmark accuracy with reliable individual classification. Preserve false-positive/false-negative conditions and independent-vs-vendor evidence. This is an evaluation design, not a conclusion about actual detector reliability. |
| Simulated investment proposal | Provide a dated evidence memo after the human clarifies objectives, horizon, liquidity needs and risk preferences | Age and available capital alone do not specify a suitable simulated portfolio. Separate observed values, assumptions and scenario projections; record currency/unit/source-date metadata. No allocation or current market assertion is made here. |
| End-of-2026 semiconductor HTML slides | Provide a structured sector brief with assumptions, contrary evidence, investment implications and risk discussion for the slide-producing role | On the audit date, end-of-2026 is in the future. Clarify whether this is a forward-looking scenario or a retrospective to be run later; set a controlled evidence cutoff. Do not present not-yet-observable year-end outcomes as facts. |

The software group has no named Researcher. Reusing its capability should be a
deliberate internal mapping within the teacher's role arrangement, not silently
adding a fifth visible agent. Reporter/research analyst mappings likewise need
the teacher identity and prompt retained alongside internal capability names.

## Offline probes to prioritize

These can be implemented with injected discovery/fetch fixtures and recorded or
scripted model outputs. A fixture-based pass establishes the tested mechanism,
not autonomous source selection, factual accuracy, or success on the teacher test.

1. **Identity:** attempt the literal teacher IDs, then an explicitly mapped
   internal Researcher task; record which boundary rejects unsupported IDs.
2. **Open-domain discovery:** inject relevant non-technical public-domain results
   and verify they survive ranking/domain filters; inject backend failures and
   check honest coverage/fallback reporting. No real backend calls are needed.
3. **Dates:** provide an old article, a newly retrieved old article, and a future
   dated fixture; show that retrieval time and publication/event time differ and
   test the absence/presence of a configured cutoff without calling it a live
   stale-answer test.
4. **Claim integrity:** match a quote exactly while reversing its meaning or
   dropping a condition; distinguish mechanical provenance acceptance from a
   semantic verdict. Use synthetic facts, not solutions copied from teacher tasks.
5. **Same-group transition:** change current task/human requirements; verify old
   writes/approvals do not count as Task 2 completion while authorized artifacts
   and useful prior source observations remain accessible.
6. **Breadth/format boundaries:** demonstrate seven-claim and HTML-path rejection,
   and that a neutral research memo with empty implementation/test arrays is
   structurally allowed. A rejection is not automatically a product defect.
7. **Recovery:** replay frozen v4.2 invalid critic responses locally, including
   unsupported enum values and inexact task quotations. Fixing this path requires
   generic schema/repair improvements, not an answer tailored to a teacher task.

## Recommended optimization order

**P0:** connect teacher role configuration and shared context; define a dated,
scenario-neutral evidence contract; separate evidence support from task coverage
in a smaller critic schema; use the frozen v4.2 failures as offline regression
inputs. Keep actual human questions open until a real answer arrives in a formal
teacher run. A scripted offline human reply must remain explicitly synthetic.

**P1:** expand configurable authoritative discovery for academic/news/finance
work, add abbreviation/paraphrase relevance fixtures, and allow several bounded
research briefs to feed one downstream artifact. Measure unsupported-claim rate,
missed contradictions, freshness mistakes and recovery completion separately.

**Later online evaluation:** after these offline boundaries are clear, measure
actual discovery, factual synthesis, real human interaction and all six task
outputs. Do not spend the old campaign's remaining two requests or create a new
paid campaign without the parent's current authorization. This audit makes no
new model-performance, financial-performance or benchmark-score claim.
