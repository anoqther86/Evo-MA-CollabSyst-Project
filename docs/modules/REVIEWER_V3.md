# Reviewer v3

`from evo_ma.agents.reviewer import ReviewerAgentV3` exposes a no-argument role
implementing `step(task, context, services) -> AgentReply`. Public contracts remain
version 1. Register this class explicitly for the v3 condition; `ReviewerAgent`
and `ReviewerAgentV2` retain their existing behavior and prompt versions.
The current v3 prompt version is `reviewer-v3-check-repair1`.

v3 inherits the entire v2 validation and repair path. It replaces the accumulated
prompt with a shorter procedure and asks for a brief summary plus one actionable
issue per distinct defect. Existing issue fields carry the patch guidance:
`observed` identifies the current defect, `expected` describes the concrete
replacement/addition/removal and necessary qualification, and `location` identifies
where to change it. Machine evidence remains in `resume_state.review_checks` and
`citation_checks`. Only verbatim duplicate issues with identical criterion,
location, expected, observed and severity are merged **after** validation; their
evidence IDs are retained. Distinct findings are not merged by semantic heuristics.

The following safeguards are unchanged:

- Exact artifact ID, version and SHA256, complete current reads, authorized tools,
  and genuine public test receipts where required.
- All public criteria receive positive and counterevidence checks. Every cited URL
  and distinct available source body must be considered for a pass.
- Source quotations must be contiguous exact excerpts after whitespace
  normalization. Report excerpts must occur in the current report. Explicit wrong
  URL/event fields are never silently corrected.
- An unambiguous `source_request_id` can fill **omitted** URL/event metadata only.
  All payload/issue evidence IDs must come from actual Observation event IDs.
- JSON and provenance repair share a total **two model calls per step**. Missing
  evidence remains blocked; a failed second attempt does not gain another call.

v3 also classifies malformed criterion checks before the original proposed fields
are discarded. Fixed diagnostics identify criterion mismatch/duplication, missing
reasoning or counterevidence, invalid assessments/events, absent current-read
references, and incomplete check coverage. Only the code, bounded index and
repairability flag are logged, with prompt version and attempt number; no original
check text is logged. A single repair is permitted only when actual observations
already contain complete current artifacts and the relevant source bodies.
Criterion repair shares the same total two-call budget with JSON and citation
repair, and the second reply undergoes the full strict guard again. No field,
semantic judgment or evidence event is automatically invented. Truly unavailable
evidence stays blocked. Counterevidence must be nonempty and can truthfully state
which negative checks found no contradiction.

For a review → revision → review cycle, the controller must export the revised
file with its actual new hash/version, create the next review task using that
exact ref, and supply fresh read observations. An earlier verdict does not certify
the revised artifact. Root orchestration owns the cycle; this role does not write
the Researcher's file or approve an old hash on its behalf.

When supplied scoped frozen memories, v3 asks for
`resume_state.applied_memory_ids` containing only advice actually used, or `[]`.
This is a model-reported application record, separate from retrieval and independent
evaluation; memories do not substitute for current evidence. See
[frozen memory experiments](MEMORY_EXPERIMENT.md).

Offline checks (Python 3.11 with project dependencies and pytest installed):

```bash
python -m pytest -q tests/agents/reviewer tests/memory
```

The initial Linux isolated run passed 189 reviewer/memory tests; the subsequent
v3 criterion-repair change passed all 167 reviewer tests. These fixed-model
tests verify guards and data flow, not semantic accuracy or a claim that v3 is
better. Real model comparisons and the feedback cycle need separately recorded
inputs, versions, usage and independent grading. The inherited guard establishes
provenance and coverage; semantic entailment still depends on the model.
