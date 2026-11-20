# Application repair and human-update development experiment

This local experiment follows the unsuccessful `role_b_v4_application` campaign.
It keeps the original CSV, SQLite and asyncio requirements and test suites, and adds
JSON configuration parsing and URL query composition before making paid calls.
These are development cases, not a held-out benchmark or a general accuracy estimate.

## Roles and evidence

- Researcher and Reviewer are the actual v4 implementations using official DeepSeek.
- Codex temporarily acts as Coordinator and Coder. Coder reads the real Researcher
  handoff, then implements the public task. This does not exercise the team's native
  Coder or production Dispatcher.
- Reviewer receives the current code, public requirements, actual source receipts,
  fallible research context and only public test results. Private tests, defect labels
  and expected verdicts are excluded from its input.
- A normal implementation and one predeclared controlled defect are reviewed for each
  task. Seeded defects measure detection; they are not presented as naturally occurring
  Coder mistakes. A repair counts only if it follows an actual actionable review,
  changes the code hash, passes independent checks, and receives an actual new review.
- A generic blocked verdict is not successful defect detection. A passing smoke suite
  is not proof that all behavior is correct. Keep failed runs and every revision.

## Research handoff

Research starts without supplied source URLs. Inspect actual query/fetch receipts,
source-supported facts, usable implementation steps and test ideas. A partial handoff
may count as useful, but does not count as fully researched. Its gaps and next actions
must survive writing, export and submission. No-source results must remain failures.
Search-recovery logic is also tested with unrelated Go, Java and Rust examples offline.

## Human input

Scripted user amendments are explicitly labelled simulations. JSON adds an unambiguous
list-root requirement; URL composition has an ambiguous preserve-versus-replace request
followed by a controller-owned clarification. The latter answer is supplied only after
the agent actually asks for clarification. Both roles are tested.

The controller keeps task identity, scope, remaining steps, elapsed time and the shared
API ledger. It updates effective requirements and delivers genuine human messages;
agents cannot authenticate arbitrary source text as user input. Receipts bind to the
requirements at tool request start. A requirement change invalidates old completion
and test evidence while retaining useful source bodies and current code reads.
Late replies from a superseded requirement snapshot must be rejected. The production
Dispatcher must wire these helper functions to its actual inbox and cancellation
policy; this harness alone is not that integration.

## Execution and limits

One new `application-repair-v4` ledger limits all cases, roles, failed attempts and
model repairs together to 150 HTTP attempts. There is no HKUST fallback or transport
retry. Preserve old campaign ledgers. Build an immutable image and freeze source,
runner and fixture hashes before the live batch. Any subsequent implementation change
requires a separately recorded revision; never overwrite old outcomes.

Code runs in the existing local Apptainer environment without network or credentials,
against fixed test files. Archive full offline-test logs, image/source hashes, raw
role replies, code versions, actual test outputs, requirement updates and usage.
Nothing is pushed to GitHub in this task.

## Recorded implementation revisions (2026-11-15)

These revisions are recorded after observing development failures. They are adaptive
development, not a new held-out experiment. All earlier replies, failed runs, code
versions and immutable images remain available. The same `application-repair-v4`
150-attempt ledger covers every revision; neither a new image nor a continuation
resets prior HTTP attempts.

| Revision | Change and evidence boundary |
| --- | --- |
| r1 | The first CSV research run hit the per-request input-byte cap after seven live calls. Preserve this failure; it was not exhaustion of the 150-call campaign allowance. |
| r2 | Introduce bounded literal source passages in the model-only input view. Preserve actual full receipts and provenance for guards, disclose omissions, and prohibit absence/full-document claims from omitted text. Current artifact reads remain complete; document-review sources are not projected. |
| r3 | Permit at most two cumulative controller continuations after completed structured `INVALID_REPLY` actions, retaining original identity, sources, elapsed execution time, steps and usage. A role step still has at most two model calls; this is not transport retry. |
| r4 | Raise the cumulative controller action-continuation cap to three without changing original role budgets. Add optional `{{claim:C1}}` literal statement rendering to reduce duplicate-text alignment errors, retaining all quote/source/coverage/hash/size guards. Add generic counterexample, unit/boundary and minimal-repair guidance to the code-review prompt; no case-specific verdict or arithmetic heuristic is introduced. |
| r5 | Require explicit dispositions for actual active human request IDs before sensitive completion, prominently present pending requests in the control tail, and support only explicit controller resolution links. Code reviews may cite actual human events as requirement provenance, never as code/source/test evidence. Research may select a currently displayed receipt-bound literal excerpt instead of retyping its quote/URL/event triple; semantic judgments remain with the model and independent review. |
| r6 | Add fixed human-decision reason codes and row indices, with conditional repair feedback listing actual active message IDs and the exact row schema, enum and length limits for both roles. Reinforce actual clarification for material human ambiguity. Keep every validation rule, optional-state check, per-step call limit and cumulative continuation cap unchanged; do not log rejected proposal content. |

The retained r4 immutable image is
`/home/aurora/evocollab-sandbox/images/role-b-application-repair-v4-r4-python311.sif`,
SHA-256 `b96e8618bec16759752b53cea00b0e89a055c4689f86b60ebc4305592a987385`.
Its build entry is `scripts/local/build_role_b_application_repair_v4_r4.sh`.
The retained r5 image is
`/home/aurora/evocollab-sandbox/images/role-b-application-repair-v4-r5-python311.sif`,
SHA-256 `35cd941625c05df94d59426008f2844cafa08aca4064cdd25aeaa7470cd7c009`;
build entry `scripts/local/build_role_b_application_repair_v4_r5.sh`.
The current r6 image is
`/home/aurora/evocollab-sandbox/images/role-b-application-repair-v4-r6-python311.sif`,
SHA-256 `e4835ba7a8b453405d3df26b16702b6d1ebf8fb0cdd7c0dc493dd68626d01634`;
build entry `scripts/local/build_role_b_application_repair_v4_r6.sh`.
Original per-task limits remain Researcher 16 steps/1200 seconds and Reviewer
6 steps/480 seconds. Explicit clarification pauses retain consumed execution time.
Historical failure continuation requires `--continue-failure`, a matching saved
worker result and current requirement binding; it is labelled controller recovery,
not human input. Timeout, truncation, transport failures and stale replies are not
silently retried. The separate `--resolve` route still requires an actual clarification.

### Coder feedback and adaptive public regression supplements

The r4 host harness additionally accepts bounded controller-supplied Coder responses
and public regression suites. These are written from public requirements and actual
review issues, not private tests or expected verdicts. Record them as adaptive inputs,
not independent grading evidence. Coder text is a fallible `sender=coder` message.
The regression source is supplied through an actual full read with its SHA-256; it is
supplementary test material rather than a new implementation in `task.inputs`.

The authorized public test action retains the original suite and executes the
supplement under fixed module names (`test_suite`, `regression_suite`) in the same
network-disabled, credential-free execution boundary. Receipts record the actual
combined test count, current implementation hash and both suite hashes. Neither
module paths nor commands are model-selectable. Runs without these inputs retain
the original public-suite control. Preserve all earlier reviews rather than replacing
them with the supplemented re-review. A human requirement change invalidates the
old supplement's binding; it remains historical context and is omitted from the new
test run unless separately supplied for a new authorized review.

Placeholder rendering copies only the model's own declared statement into the body,
once; it does not supply facts, quotes, source selectors, entailment or a completion
verdict. Source-model passages likewise remain partial literal evidence. Public
supplementary tests do not replace private independent audits or establish universal
correctness. The native Dispatcher/Coder integration remains outstanding.

### r5 human-request disposition and literal evidence choices

The r4 human-update outcomes remain recorded, including continuation of an old
research plan after an unresolved conflicting request and code-review rejection of
actual human event IDs. r5 adds a mechanical completion gate, not a claim that these
live failures are already solved. `human_decisions` must account for each active
actual ID with `applied`, `compatible`, or `needs_clarification`, plus concise rationale
and effect. `applied` needs a matching controller-applied revision. Declared unresolved
conflicts require an actual clarification; compatibility remains a model judgment,
not proof supplied by the gate.

An update to one criterion must not silently dismiss a different pending request.
The controller may use `resolved_message_ids` only for explicitly resolved existing
same-scope messages. Resolution links remain valid historical facts after later goal
changes, while unrelated pending messages remain active. A message and its matching
observation are one request; old observations without an applied flag do not acquire
an invented applied status. These operations do not change identity or refill budgets.

Both Reviewer modes receive the prominent human control and completion gate. Only
code mode expands its allowed evidence IDs to actual successful human requirement
events, while still requiring actual code reads/tests and literal external sources.
Report-mode citation/event rules remain tool-based; its support for citing human
events was not expanded in r5. Keep that distinction in handoff and evaluation claims.

The optional `evidence_choice_catalog` offers only displayed literal contiguous
fetched-body excerpts with current task/receipt/URL/event bindings. The model may
select a shown `evidence_choice_id` with its own claim statement and limitations;
unknown or conflicting selections fail. This fills only that selected source triple,
then runs the unchanged claim and source guards. It neither authors a fact nor proves
entailment, relevance, full-body coverage or completion. Ordinary literal claims remain
supported. No separate classification call, transport retry or ledger is introduced.

Final outcomes, limitations, failures, false positives and remaining work will be
reported in the [campaign results](../reports/role_b_v4_application_repair/README.md)
after the live runs are assessed. This revision record does not assert final success.

### r6 diagnostic precision without a looser completion gate

The r5 URL Reviewer submitted two rejected reviews instead of a clarification; the
stored diagnostics did not identify which human-decision row field failed. The
Researcher requested clarification, but its resolved continuation also failed the
human-decision gate and exhausted its existing three controller continuations.
These failures remain recorded; r6 does not reset those tasks or their budgets.

Human-decision failures now expose only fixed reason codes and a bounded row index.
Existing repair feedback includes controller-derived active message IDs, whether
their revision is applied, exact fields/dispositions, and the 500-character limit
for each rationale/effect. Actual human ambiguity requires `ask_human` clarification;
a blocked review does not resolve that ambiguity. Optional decision records may
still be omitted while asking, but supplied records are validated unchanged. No
rejected proposal text is logged and no new model call or automatic retry is added.

Recorded offline evidence so far: r5 full suite **1429 passed**; r6 pre-build focused
source suite **123 passed**. The r6 full suite and live outcomes require their final
run records before any success claim.
