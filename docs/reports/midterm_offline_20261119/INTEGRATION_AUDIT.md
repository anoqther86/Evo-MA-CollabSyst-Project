# Mid-term offline integration audit — 2026-11-19

Scope: source inspection of local Role B checkout `59221215a30e436a8d36634bbb43c1232f5f6902`, the ten substantive Markdown files under `Project/Mid_Test`, and `Project/GP_NLP_Requirements.txt`. No API, external search, teacher-task execution, Git mutation, or production-code change was performed by this audit. Findings describe this checkout; they do not establish the current state of a teammate's uninspected branch. Executed offline probes, if any, are recorded separately by the parent screening runner.

## What the teacher actually asks

`Mid_Test/README.md:3,19` defines three separate groups, each with four specified identities, two sequential tasks, and the same group's existing collaboration context. The human answers the actual conversation, not a scripted answer sequence. The tasks supply open goals rather than fixed implementation details or a complete machine-readable rubric. The team is expected to determine breakdown, workflow, approach, testing and completion criteria with the human.

The names are not the project's four canonical backend roles:

| Teacher group | External identities | Natural Role B contribution |
| --- | --- | --- |
| Software | `lead`, `dev`, `qa`, `release` | Reviewer supplies QA and regression assessment. Researcher is a research capability for technical decisions; it is not automatically the Release Manager. |
| Newsroom | `chief_editor`, `reporter`, `fact_checker`, `editor` | Researcher supports reporting/evidence gathering; Reviewer supports fact checking. Editing, publication versions and editorial coordination remain distinct duties. |
| Fund | `fund_manager`, `research`, `risk`, `marketing` | Researcher supports research and evidence updates; Reviewer supports risk/claim review. Client objectives, final allocation and presentation delivery remain separate duties. |

This is an implementation mapping to agree with the team, not a claim that the teacher has approved replacing the supplied identities. Renaming the current Researcher to `release`, or Coder to every non-code writing role, does not establish the corresponding responsibilities.

## Source-confirmed integration blockers

| Priority | Finding in this checkout | Mid-term consequence | Owning source |
| --- | --- | --- | --- |
| P0 | Public `RoleId` is only coordinator/researcher/coder/reviewer; message senders and registry keys use the same fixed identities. | Directly constructing TaskInput/Message or registering any of the twelve teacher IDs fails. A trusted actor/persona/capability mapping is needed before an honest teacher-role run. | `src/evo_ma/contracts/models.py:12,53,66`; `src/evo_ma/runtime/registry.py:16`; `src/evo_ma/runtime/dispatcher.py:76` |
| P0 | Default group CLI and Dispatcher are explicitly mock; default registry installs scripted workers. Dispatcher sends `mode="mock"` and rejects a real execution receipt. | A successful ordinary `evo_ma chat/run` is not a real four-agent mid-term result. Separately working Role B API workers do not connect this path by themselves. | `src/evo_ma/cli.py:96,214`; `src/evo_ma/runtime/registry.py:68`; `src/evo_ma/runtime/dispatcher.py:70,180,185,655`; `src/evo_ma/role_worker.py:56` |
| P0 | Each CLI message creates a new run; a repeated session reuses the scope but does not load preceding messages or artifacts. A newly created root also starts with empty inputs. | Task 2 cannot automatically extend Task 1's booking implementation/data or continue the newsroom/fund team's decisions using this entrypoint. Same scope is not conversation continuity. | `src/evo_ma/cli.py:225-243`; `src/evo_ma/runtime/dispatcher.py:95-105`; `docs/modules/GETTING_STARTED.md:107` |
| P0 | Generic Human Inbox consumption only stores an answer/decision observation. It does not apply Role B's explicit requirement-update/resolution protocol. | Merely entering a CLI reply does not guarantee that an earlier declared conflict is cleared, that revised criteria replace old ones, or that stale completion evidence is invalidated. The local application harness has a different, explicit bridge. | `src/evo_ma/runtime/dispatcher.py:552-578`; `src/evo_ma/agents/requirements.py:101-105,342-381`; `scripts/local/evaluate_role_b_v4_application_repair.py:349-380` |
| P0 | The v4.2 accepted-audit write-receipt bridge is implemented in the local evaluation wrapper; production integration remains explicitly outstanding. | Enabling `proposal_audit=True` without the corresponding trusted write receipts can block export/submit. A model-authored approval field is not a replacement. | `scripts/local/evaluate_research_recovery_v42.py:31-58`; `docs/reports/role_b_v42_research_recovery/INTEGRATION_HANDOFF.md:44-70,150-155` |
| P1 | Review/rework routing exists, but the default group chat does not set `review=true`; the default Coordinator plan contains fixed mock research/code tasks. | Teacher QA/fact-check/risk participation and real rework must be deliberately connected; one cannot infer that all four teacher roles participated from a group invocation. | `src/evo_ma/cli.py:229-233`; `src/evo_ma/runtime/dispatcher.py:101,434-444`; `src/evo_ma/agents/coordinator/__init__.py:17-55` |
| P1 | Ordinary Dispatcher events record role-step usage and elapsed time, but public outcome remains `grading="ungraded"`. | Teacher task completion needs an independent rubric and actual outputs/dialogue, not DONE, exit code zero, Reviewer pass, or a mock cursor reaching its end. | `src/evo_ma/runtime/dispatcher.py:195-196,724-726`; `docs/design/02_development_guide_for_codex.md:589-627` |

There are useful existing foundations: task IDs, exact artifact versions/hashes, visibility checks, pending human requests, saved usage and bounded review revisions. `tests/runtime/test_review.py:36-80` checks a fixed `changes_requested → revised artifact → pass` flow and refusal of stale reviews. This demonstrates the protocol with fixed responses, not that Reviewer detects errors or that the real team runs those flows successfully.

## Correct continuity model

Keep the following distinct:

- **Scenario/group session:** one teacher team and its conversation, actor configuration, agreed requirements and authorized artifact index; Task 1 and Task 2 belong to it.
- **Run:** an execution/accounting boundary. Task 2 may be a new run if it explicitly and verifiably imports the same group's relevant history and artifact versions. The teacher does not require identical run IDs.
- **Task:** an assigned unit of work. Resume of a failed or paused task retains its identity, consumed budget, history and current requirement binding. A genuinely new teacher task gets an explicit new task and its own recorded allocation.
- **Scope:** access authorization. Sharing a scope allows appropriately filtered visibility; it does not automatically load conversation history, waive artifact imports, or merge private memories.

For the room dashboard, explicitly hand over the actual Task 1 software version, booking record schema/data, cancellation-history behavior and agreed timezone/interval policy. For newsroom/fund Task 2, retain relevant audience/objective decisions while retiring obsolete task goals and completion approvals. Across different scenarios, use separate actor/session/knowledge scopes to avoid accidental reuse of unrelated decisions. Private notes must not become group history merely because a new task starts.

`AgentContext` can carry messages, observations and memories, but there is no declared scenario/persona field in its strict public schema (`models.py:33,115-121`). The trusted startup must intentionally configure the teacher identity and allowed capabilities. If multiple logical actors use the same backend capability, the present role-keyed registry and role/scope identity need an agreed adapter or a coordinated public-interface change; otherwise their memory/workspaces may alias. Do not unilaterally expand `RoleId` or turn untrusted task text into identity/permission grants.

## Human interaction and specification differences

The teacher permits actual dialogue. Offline fixtures may simulate messages to test plumbing, but those are synthetic probes and are not teacher-answer transcripts or genuine end-to-end results. In formal runs, retain the actual question, actual answer, message identity, resolved conflict IDs, effective requirements, event order, waiting time and subsequent decisions. Do not preload expected answers or silently choose missing fund risk preferences or dashboard definitions.

The original course text says document outputs use Markdown/TXT (`GP_NLP_Requirements.txt:30`), whereas the newer semiconductor task explicitly requests HTML slides (`scenario_3_securities_fund 2/03_task_2.md:4`). Record the task-specific HTML requirement and agree its artifact/rendering validation path with the team; do not silently turn the requested slides into Markdown. It still does not require implementing PDF/DOCX/PPT parsers. Similarly the booking dashboard asks for usable interactive output, not merely an essay describing charts.

The teacher's suggestion that completed dialogue may be evaluated by DeepSeek or ChatGPT (`Mid_Test/README.md:21`) is not proof that the runtime-backbone restriction has been withdrawn. The original system uses DeepSeek/HKGAI only (`GP_NLP_Requirements.txt:34`). This offline screening invokes neither; future model judging should follow the agreed course policy and remain separate from collaborative agents and hidden checks.

The semiconductor task asks for an end-of-2026 perspective, which is future relative to this screening date, 2026-11-19. Before a real run, define whether that means a forecast made using currently available evidence or a retrospective evaluated at a later cutoff. Record an as-of date and source publication/retrieval dates; do not manufacture future facts. This audit does not offer financial advice or decide the portfolio.

## Ownership and next integration work

The repository's agreed ownership is explicit in `docs/design/02_development_guide_for_codex.md:14-15,86-103` and `docs/modules/GETTING_STARTED.md:125,133`:

| Owner | Concrete next work |
| --- | --- |
| Role B | Role-specific research/review adapters and prompts; evidence/uncertainty/temporal checks; applicable memory retrieval; concise actionable review issues; independent task/rubric adapters; offline fixtures that keep teacher inputs separate from evaluator answers. |
| FENG / public harness owner | Trusted teacher-actor configuration and routing; scenario session lifecycle and Task 2 imports; real registry/worker selection; arbitrary human amendments and explicit resolutions; effective requirements and receipt propagation; complete dialog export and accounting. |
| C / tools and deliverables owner | Isolated execution, actual files and immutable artifact versions, input-copy authorization, booking application/database and browser-deliverable checks, Git/release capability, real trusted tool receipts. |
| Joint integration | Demonstrate one real `research → implementation/editing → review → revision → re-review` path; then two tasks in the same scenario with actual human answers and real artifacts. Freeze the entrypoint/configuration and evaluation rules before grading. |

The Researcher's internal proposal critic is not the separate Reviewer (`INTEGRATION_HANDOFF.md:22-25`), and internal critic calls do not count as the teacher's Fact-Checker/QA/Risk Manager participating.

## Deterministic offline probes for the screening runner

These probes require only the installed r6 Python/package and a temporary output directory; no model/network or credentials are needed. Expected limitations are observations to record, not checks to disguise as teacher task successes.

1. Parse each of the twelve teacher IDs into `TaskInput.assigned_agent` and `Message.sender`, and try trusted registry registration. Record rejection and compare with successful canonical Role B IDs.
2. Inspect `default_registry().resolve(role)` types. Show that defaults are scripted rather than `ResearcherAgentV4`/`ReviewerAgentV4`; inspect a group mock plan to show fixed goals.
3. Create/finish one mock run, then create another with the same group scope. Check the second root's inputs, messages and artifact index; show that no implicit prior-run import occurred. Verify reusing the old run ID is rejected rather than overwriting.
4. Exercise a real controller Human Inbox request with a synthetic answer. Inspect the resulting observation for the absence of explicit requirement resolution. Separately use the existing Role B helper with a declared conflict and prove that explicit resolution, not merely another answer observation, clears it.
5. Run the existing fixed-response review/revision/stale-artifact tests and label them protocol regressions. Verify a new artifact hash invalidates a previous review and that rejected work reaches the responsible author.
6. Verify that a real-mode case is refused by the default Dispatcher and a real receipt is refused by the mock execution path. This guards against misreporting mock completion as a real scenario score.
7. Assert the screening's reported six teacher tasks are `NOT_RUN`/ungraded, even when all plumbing probes pass. Preserve any fixture-driven branch selection and simulated human input labels.

No teacher task completion rate can be calculated from this source audit. A planned independent rubric should cover output usability/correctness, source support and uncertainty, review error detection and rework, actual human intervention, cross-task continuity, total elapsed time and real model/token usage. The original course requests task completion and execution time (`GP_NLP_Requirements.txt:37-40`); the teacher asks to assess complete dialogue plus outputs, so final evidence must include both.
