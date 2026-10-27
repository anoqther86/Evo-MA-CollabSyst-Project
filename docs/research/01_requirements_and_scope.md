# Course Requirements and Preliminary Research Scope

- **Prepared by**: FENG Fuzhao
- **Date**: 2026-10-26
- **Basis**: The ARIN 5202 *Final Project Specification: Evolutionary Multi-Agent Collaboration System* provided for this project.
- **Status**: Requirements analysis and proposed acceptance criteria; this is not a list of implemented features.

## 1. Core Objective

The system receives a high-level human goal. Multiple agents with different responsibilities, tools, and memories negotiate the division of work, execute tasks, and verify results. They request human clarification or approval when necessary and accumulate experience from actual task feedback for reuse in future tasks. Because the final test tasks are unknown in advance, the architecture should support general task protocols and interchangeable tools rather than a single fixed demonstration scenario.

Agent heterogeneity can initially be implemented through different roles, tool permissions, and memories. Whether multiple specific models from the same permitted provider are allowed should be confirmed against subsequent instructor guidance. Agents using the same permitted model can still have different functional responsibilities.

## 2. Requirements and Observable Acceptance Criteria

The acceptance evidence below consists of proposed development checks that the team may adopt. The course requirements are listed in the second column.

| ID | Course requirement | Proposed minimum observable behavior and evidence | References/components |
| --- | --- | --- | --- |
| R01 | Private Agent–Human messaging | A human can address a specific agent; other agents cannot access that private conversation through routing, context, or memory retrieval | AutoGen; custom routing and permission checks |
| R02 | Multi-Agent + Human group chats | Humans and agents in the same group can send messages; conversation, participants, sender, and recipient scope are recorded | AutoGen, CAMEL |
| R03 | Autonomous task decomposition and role negotiation | A task produces a plan, dependencies, and acceptance criteria; workers can accept, decline, or propose reassignment | AgentVerse, Magentic-One |
| R04 | Agents can assign tasks to other agents | A worker can initiate delegation linked to a parent task; the recipient executes and returns results; depth, timeout, deduplication, and budget constraints apply | AgentVerse; task ledger |
| R05 | HITL for ambiguity and critical actions | Ambiguous parameters trigger clarification; critical writes produce a concrete operation awaiting approval; pausing, approval/rejection, and recovery after restart are traceable | LangGraph interrupts, ChatDev 2.0 |
| R06 | Each agent has its own memory | Private trajectories and distilled experience are persisted separately and remain retrievable after restart; access is restricted by agent identity and conversation permissions | Reflexion, ExpeL |
| R07 | Evolution from successes and failures | Feedback supports the creation of experience records; subsequent, distinct task instances retrieve and apply them; comparisons with and without memory are available | Reflexion, ExpeL; Voyager as an extension |
| R08 | Separate sandbox and file system for each agent | Each agent has an independent runtime and private volume; cross-agent access fails; artifacts are shared only through explicit export/import | Docker; OpenHands/AutoGen executors as interface references only |
| R09 | Internet search/data retrieval | Actual search and webpage text retrieval return URLs, retrieval timestamps, and error status; evidence can be cited in Markdown | Custom search/retrieval tool adapters |
| R10 | File Read/Generate/Update/Delete | All four operations work within the owning workspace; paths outside the allowed boundary are rejected; significant deletions require approval according to policy | Path-restricted file tools |
| R11 | Write, test, and execute code | Python runs in the owning agent's sandbox; exit code, test results, stdout/stderr, and timeouts are recorded | Independent execution worker |
| R12 | Git commit and push | A real commit is created in an authorized target repository/branch and the remote SHA is verified; author and authorization basis are recorded | Git CLI or GitHub API; controlled publishing tool |
| R13 | Markdown/TXT documents only | User document inputs and outputs accept only `.md`/`.txt`; PDF and Office parsing/generation are not implemented | Document format allowlist |
| R14 | Minimal UI | CLI entry points for private chats, group chats, task status, and approvals are sufficient; avoid investment in a complex frontend | CLI |
| R15 | DeepSeek or HKGAI only | All LLM calls use course-permitted endpoints and models; hidden defaults for reflection, embeddings, and judges must also be reviewed | Provider adapter; allowlist |
| R16 | Automatically report completion rates and execution time | Top-level tasks and subtasks have separate acceptance checks, complete denominators, and timestamps; failures/timeouts are retained | Custom evaluation harness |
| R17 | Unreleased standardized Test Set | Development uses self-authored or appropriately permitted public development tasks; formal evaluation fixes versions and memory snapshots according to instructor rules | Separate Cold/Frozen/Online settings |
| R18 | Sustained code contributions from all members, with Git screenshots | Each member implements real features and commits continuously; final documentation includes commit history screenshots rather than a last-minute bulk upload | Team development process |
| R19 | Architecture document, evaluation report, and Week 13 presentation | Documentation matches the actual implementation and experiments; the presentation demonstrates collaboration, HITL, isolation, evolution, and failure recovery | Markdown documentation and execution records |

See the [collaboration review](02_collaboration_literature.md) and [memory and evaluation review](03_memory_and_evaluation_literature.md) for the literature, and the [framework review](04_open_source_frameworks.md) for engineering sources.

## 3. Boundaries Requiring a Shared Interpretation

### 3.1 Document Formats Versus Code and Internal Data

The specification restricts document-related tasks and outputs. Python source code is an explicitly required tool artifact, and local JSON logs are explicitly given as an example of memory storage. This review therefore interprets the rule as requiring Markdown/TXT for user documents while allowing code and internal structured logs. JSONL/SQLite are candidate internal representations, not additional complex user document formats. This interpretation should be revised if the instructor provides more specific restrictions.

### 3.2 Model Providers and Client Protocols

A compatible client call that is actually sent to DeepSeek does not constitute use of OpenAI's model service. DeepSeek officially supports compatible API access. However, the actual endpoint, model name, credential ownership, and all auxiliary calls must be verified; the Python package name alone is insufficient. [DeepSeek official documentation](https://api-docs.deepseek.com/)

If the course also restricts the SDK itself, an HTTP client can call permitted endpoints directly. The course specification does not include HKGAI's authentication, tool-calling, or structured-output protocols, so their compatibility should not be assumed in advance. Model choices, concurrency limits, quotas, and retry rules should be fixed once the official API documentation is available.

### 3.3 Individual Learning, Collaboration Optimization, and Model Training

The specification requires experience to improve future performance; it does not require fine-tuning, reinforcement learning training, or automatic growth in the number of agents. Each agent's memory of feedback-derived experience can provide the initial evolution mechanism, with effectiveness tested through comparisons on new tasks. EvoAgent's configuration evolution and Evolving Orchestration's scheduler training are optional research extensions; they do not replace the requirement for each agent to have its own memory.

### 3.4 Demonstrations, Development Validation, and Official Results

Development tasks are used to find bugs and adjust prompts and protocols. Runs on the official Test Set must follow the instructor's published rules. Success rates on self-designed demonstrations must not be reported as standardized course results. The full system's Task Completion Rate must verify actual artifacts or environment state, rather than merely count runs that raised no exception.

## 4. Questions Still Open in the Specification

These questions do not prevent initial protocol design and small prototypes, but they affect formal evaluation arrangements.

| Question | Current wording in the specification | Treatment in this review |
| --- | --- | --- |
| Test Set release timing | Section 3 says three weeks before the deadline; Section 4 refers to mid/final sets in the last three/one weeks | Preserve both statements and ask the instructor whether they refer to two separate datasets |
| Exact submission date | Only a Week 13 presentation and a final report after Week 13 are specified | Do not invent calendar dates |
| Official completion criteria | Completion rates are required for top-level goals and subtasks, but no scorer or format is provided | Define a pluggable local evaluator first and integrate the official format when released |
| HITL interactions during evaluation | No details are given on real humans, simulated users, predefined answers, or waiting timeouts | Use fixed scripted answers in development; follow instructor rules for formal runs |
| Timing boundaries | Timing explicitly spans task assignment to output, but human waiting and cold starts are not specified separately | Retain full wall-clock time and provide an additional breakdown |
| Memory across test tasks | Evolution is required, but online memory updates and repeated runs during formal testing are not specified | Default to frozen development memory for the main result; validate online learning on development sequences first |
| API/network environment | Keys will be issued later; model versions, tool calling, search-service permissions, and quotas are unknown | Use custom provider/search adapters and avoid promising successful integration in advance |
| GitHub evaluation target | Commit/push is required, but no remote repository is specified for testing | Use a dedicated test repository/branch during development and the designated target for formal evaluation |

## 5. Proposed Initial Scope

Start with three or four stable roles, private state and execution environments for each role, a simple CLI, real search/file/code/Git tools, bounded delegation, and resumable approvals. This role count is a proposal. A team size of two to four people and the number of system agents are different concepts.

The initial scope excludes a complex frontend, Office/PDF support, model training, unbounded role generation, and large-scale topology search. This path prioritizes validation of the explicit course assessment criteria. Subsequent extensions should be justified by actual failures on development tasks and their time costs.
