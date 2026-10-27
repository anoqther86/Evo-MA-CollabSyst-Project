# Proposed System Design, Evaluation Definitions, and Development Plan

- **Compiled by**: FENG Fuzhao
- **Date**: 2026-10-26
- **Stage**: Preliminary project research. All designs below are proposals for team discussion and have not been implemented or tested.

## 1. Minimal System to Validate First

Use a Python backend, a CLI, persistent task state, an explicit message protocol, and a separate execution environment for each agent. LangGraph is the candidate orchestration component, with CAMEL Workforce as an alternative. Their documented capabilities and remaining gaps are discussed in the [framework review](04_open_source_frameworks.md).

The proposed initial roles are Coordinator, Researcher, Engineer, and Reviewer. They share a course-permitted LLM backbone and differ in responsibilities, tools, permissions, private memory, and execution context. The Coordinator is itself an agent with a separate sandbox. Deterministic routing and tool brokers on the host belong to the trusted control layer; models must not be allowed to read arbitrary host files.

| Module | Responsibilities | Boundaries the team must define |
| --- | --- | --- |
| CLI and message gateway | Private chats, group chats, task inspection, clarification responses, and approvals | Actual user identity, group membership, and message visibility |
| Coordinator Agent | Generate a task graph from a high-level goal, negotiate assignments, and perform bounded replanning | Delegation must not be exclusive to the Coordinator; workers can also initiate subtasks |
| Researcher Agent | Search, retrieve text, verify sources, and produce citations | Access only its own tasks/materials and those explicitly shared with it |
| Engineer Agent | Read/write files, write/run code, and repair failures | A separate container and private volume, or equivalent operating-system isolation; bounded tool resources |
| Reviewer Agent | Check delivery conditions, request necessary repairs, and produce acceptance evidence | Inspect shared artifacts without accessing other agents' private traces |
| Per-agent memory service | Store actual observations, execution traces, and derived experiences | Identity/session permissions, versions, and evidence provenance |
| Tool and approval broker | Execute permitted tools, verify approval for critical actions, and import/export artifacts | Permissions come from actual identities and policies, not model-declared identities |
| Evaluation harness | Load tasks, record complete runs, score independently, and aggregate metrics | Keep answer keys and scoring programs inaccessible to running agents |

General collaboration protocols can draw on AgentVerse/Magentic-One, structured handoffs on MetaGPT, and experience-learning loops on Reflexion/ExpeL. This is a proposal for combining engineering components, not a claim of a new algorithm or superiority over the original systems.

## 2. Message, Task, and Negotiation Protocols

### 2.1 Private and Group Conversations

A proposed message object contains `message_id`, `run_id`, `conversation_id`, `scope`, `sender_id`, `recipient_ids`, `task_id`, `parent_task_id`, `message_type`, `content`, `artifact_refs`, and a timestamp.

`scope` distinguishes private conversations, group conversations, and task handoffs. `message_type` distinguishes questions, plans, delegations, acceptance/rejection, results, failures, and approval requests. The gateway supplies the actual sender identity and rejects model attempts to impersonate another agent or a human. The routing layer checks authorization before constructing the context visible to the recipient.

Private-chat content must not be broadcast directly or retrieved from long-term memory and inserted into a group chat to bypass visibility restrictions. Memory entries retain their original visibility scope; sharing requires an explicit choice of the necessary content and its recipients. Scope checks also apply across different conversations with the same agent, preventing summaries from automatically spreading private content.

### 2.2 Autonomous Decomposition and Mutual Delegation

The Coordinator generates a dependency graph for the task. Each subtask includes, at minimum, a goal, input/artifact references, a proposed assignee, dependencies, acceptance conditions, a deadline/budget, and a failure-handling strategy. The control layer verifies that dependencies are acyclic, required tools exist, and budgets are valid.

On receiving a proposal, a worker returns `accept`, `reject(reason)`, or `counterproposal`; the outcome is then recorded in the task ledger. A worker can also call `delegate_task(target_agent, task_spec)`. For example, the Engineer may ask the Researcher to verify an interface, or the Researcher may ask the Engineer to perform computations on collected text. Returned results must be linked to the parent task and retain acceptance records.

Limit maximum delegation depth, active subtask count, attempts per task, and total time. Repeated requests for the same task use an idempotency ID. Start development validation with small limits, choosing specific values according to available quotas and development tasks. Having every agent speak must not count as task completion.

### 2.3 Execution States and Recovery

```mermaid
stateDiagram-v2
    [*] --> Planned
    Planned --> Negotiating
    Negotiating --> Running: accepted
    Negotiating --> Planned: counterproposal
    Running --> WaitingHuman: clarification or approval
    WaitingHuman --> Running: valid response
    WaitingHuman --> Failed: denied or timeout
    Running --> Verifying: artifact ready
    Verifying --> Running: bounded repair
    Verifying --> Succeeded: checks passed
    Running --> Failed: fatal error or budget
    Verifying --> Failed: retries exhausted
    Succeeded --> [*]
    Failed --> [*]
```

Persist every state transition, recording request IDs, tool results, and side effects that have already occurred. Reuse completed tool results during recovery to avoid repeated pushes, deletions, or charges. If a parent task's dependencies remain incomplete, keep it waiting rather than marking it successful.

If an external action succeeds but the process crashes before its result is persisted, a checkpoint alone cannot guarantee exactly-once execution. Recovery should first reconcile the result using the action ID, commit SHA, or remote state, then decide whether to retry. For operations without idempotency or state-query support, retain a result-pending-verification status and request handling rather than replaying blindly.

## 3. HITL: Pausing as a Prerequisite for Tool Execution

A language model can identify ambiguous requirements, but the execution layer determines permission for critical actions. Typical clarification cases include an unclear target repository/branch, conflicting requirements, or missing required input. Typical critical actions include pushing to a remote repository, overwriting important files, and deleting retained artifacts. One explicit approval with a bounded scope can cover the actions it specifies; the team still needs to agree on the policy for the course project.

Approval requests should show the target, operation, specific files or diff, expected impact, and valid scope. Store `approval_id`, a summary or hash of the action contents, the approver, and expiry/usage status. On resumption, verify that the action and target are unchanged. If replanning produces a different diff or branch, the previous approval does not automatically carry over.

Rejection, timeout, and an unreachable user all require termination/recovery strategies. Tests should check both that a question was asked and that critical actions did not occur before approval and occurred only once after approval. LangGraph supplies interrupt and persistence mechanisms, but the project must implement these action-level policies. [Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) · [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)

## 4. Per-Agent Execution Environments and File Isolation

Create a separate workspace for each `run_id + agent_id`. Store each agent's long-term memory in a persistent volume reserved for that agent. Both the agent runtime and the code execution it initiates should remain inside that agent's isolation boundary; placing only a generated script in a shared container is insufficient.

Containers should use separate writable mounts, non-privileged users, a read-only base image, and restricted temporary directories. Set limits on CPU, memory, process count, execution time, and output length. Do not mount the host root directory, other agents' private volumes, or the Docker socket; a trusted host broker controls Docker. Docker imposes no resource constraints by default, so deployment settings must explicitly configure and verify them. [Docker security](https://docs.docker.com/engine/security/) · [Resource constraints](https://docs.docker.com/engine/containers/resource_constraints/)

File tools must check normalized paths and handle path escapes through symbolic links and similar mechanisms. Path checks alone cannot restrict arbitrary Python file access, so operating-system-level boundaries are also necessary. Separate processes or directories do not themselves form a complete sandbox. Ordinary containers are not an absolute security guarantee either; the report should state the actual isolation mechanism and the scope of testing.

External search/retrieval can access the network through controlled proxies. Model API keys, GitHub credentials, and private evaluator data must not be mounted in agent volumes where arbitrary code can execute. All agents obtain their permitted capabilities through tool endpoints with identity-based access restrictions.

### Explicit Artifact Handoffs

An agent submits a file for sharing through `export_artifact(path, recipients)`. The broker generates a reference with provenance, version, and hash information; an authorized recipient obtains a copy through `import_artifact(ref)`. Each handoff copies only the specified artifact, not the entire workspace or memory store. The Reviewer checks the imported copy in its own environment.

Git changes can be delivered as changes against a known base version, then applied, checked, and pushed by the publishing tool. Git worktrees can assist development, but they share Git objects and host permissions and cannot serve as the sole agent-security boundary. Models should not directly receive host Docker/Git credentials.

### Proposed Initial Isolation Checks

- A can read and write in its own workspace but cannot read B's private marker.
- Test text supplied in a private conversation does not appear in other agents' contexts or retrievable memories.
- An artifact explicitly shared with B is readable by B; an unshared version is not.
- Out-of-bounds paths, symbolic links, scripts exceeding time limits, and excessive output produce controlled failures.
- One agent's process crash does not delete other agents' artifacts or cause the harness to lose the task record.

These are planned checks, not security conclusions already established by testing.

## 5. From Execution Experience to Future Behavior

### 5.1 Store Three Types of State Separately

| State | Purpose | Sharing/update method |
| --- | --- | --- |
| Within-task state | Current messages, plans, dependencies, and tool results | Checkpoints; available only to authorized participants |
| Raw experience traces | Record events that the agent actually received and executed | Append-only records for traceability; do not automatically insert all traces into the prompt |
| Retrievable experiences | Distill applicability conditions, recommended actions, failure indicators, and evidence | Write after validation; versioned, deactivatable, and subject to scope restrictions |

Proposed experience-entry fields include `experience_id`, `owner_agent_id`, `visibility_scope`, `source_task_ids`, `applicability`, `lesson`, `evidence_refs`, `validation_status`, `success_count`, `failure_count`, `version`, and a timestamp. These fields are a proposal for this project, not an algorithm definition attributed to an existing paper.

### 5.2 Minimal Learning Loop

1. An agent executes a task and receives actual tool results and visible acceptance feedback.
2. After a successful or failed termination, use the same permitted backbone to summarize a candidate lesson with applicability conditions, retaining its evidence sources.
3. Use verifiable facts to distinguish supported lessons from hypotheses awaiting validation. Do not label an experience successful merely because the agent believes it succeeded.
4. For a subsequent new task, retrieve a small number of relevant experiences that this agent is authorized to access before generating actions.
5. Record retrieval hits, where the experience was actually applied, and subsequent validation results. Revise or deactivate an older version when counterexamples arise.

The first version can use JSONL/SQLite with keyword or BM25 retrieval, avoiding an additional embedding API. Reflexion supports improvement across attempts through linguistic feedback, while ExpeL supports cross-task induction and retrieval; effective transfer in this project must be verified separately. [Reflexion](https://arxiv.org/abs/2303.11366) · [ExpeL](https://arxiv.org/abs/2308.10144)

A demonstration should use different task instances that share a generalizable issue. For example, after a missing parameter causes an initial test failure, the agent proactively checks that parameter in later related tasks. Repeating the exact same question and saving its answer does not establish improved capability on future tasks. A library of tested code skills can draw on Voyager, but should follow a stable textual-experience learning loop. [Voyager](https://arxiv.org/abs/2305.16291)

## 6. Tool Layer and Common API

Organize tools into seven proposed groups: search/web-text retrieval, private-file CRUD, Python execution/testing, agent delegation, human clarification/approval, artifact handoff, and Git publishing. Tool results should return structured status, output references, elapsed time, and error types, instead of requiring the model to infer success from arbitrary terminal text.

All LLM requests pass through a common provider adapter. For ordinary conversations, tool calls, reflection, summarization, judging, and optional user simulation, record the actual provider/model, request count, tokens, and latency. DeepSeek's official documentation supports a compatible API, but tools still need to be implemented and executed by the local client; a correctly formatted request does not establish successful execution. [Official getting-started guide](https://api-docs.deepseek.com/) · [Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/)

The official HKGAI documentation and keys have not yet been obtained. Authentication, tool schemas, structured output, streaming responses, timeouts, and rate limits must be tested. Reject implicit fallback to unapproved providers. Do not hard-code a currently public model name as the final course model; use the allocated quota and teaching configuration as the final basis.

Git run records should include the target repository, target branch, base SHA, change list, approval basis, commit author, commit SHA, and remote SHA after pushing. Record a push as successful only after remote confirmation. Branch conflicts must return an explicit error; do not automatically force-push over collaborators' changes.

## 7. Automated Evaluation Design

### 7.1 Required Metrics

Let N be the total number of tasks. Set success_i = 1 when task i passes external acceptance checks without a fatal failure, and 0 otherwise.

`Task Completion Rate = sum(success_i) / N × 100%`

The denominator includes every assigned task. Runs that time out, crash, exhaust their budget, or are still waiting for a human response at timeout must not disappear from the results. Distinguish correct completion, normal termination with incorrect content, timeouts, tool failures, and crashes. Open-ended tasks may use a predefined rubric with a permitted model as judge, while acknowledging uncertainty and retaining the option of human spot checks. Prefer deterministic checks for goals that can be verified automatically.

Also report `Subtask Completion Rate`. The number of subtasks created through autonomous decomposition can change with the policy, so use this rate diagnostically and record the decomposition version, canceled/replaced tasks, and reasons. Cross-system comparisons should preferentially use the same predefined acceptance milestones, preventing score inflation through additional easy subtasks. MultiAgentBench's milestones and collaboration traces provide a useful reference. [Published paper](https://aclanthology.org/2025.acl-long.421/)

The proposed local development definition is: `Subtask Completion Rate = number of logical subtasks passing acceptance / number of all formally delegated logical subtasks`. Count unique `subtask_id` values; retries do not add to the denominator. Report cancellations, replacements, dependency blocks, and timeouts after formal delegation separately, while retaining them in the total denominator. Unaccepted assignment proposals are not formal delegations. Report N/A when there are no subtasks. If an official definition is later provided, follow it and explain any differences.

`Execution Time_i = final_output_or_terminal_time_i − assignment_time_i`

Measure elapsed time with a monotonic clock and retain absolute timestamps for traceability. Keep the full wall-clock time from task assignment to final artifact generation/termination, including human waiting, and separately report components such as human-wait, queue, API, and tool time. Parallel spans must not be summed directly as total elapsed time; explain overlapping intervals. Retain timings for failed runs as well, and report the timeout threshold and termination reason for timeouts. Report means/medians and tail latency separately for all runs and successful runs, together with sample sizes.

Additional diagnostics may include LLM calls/tokens, tool failures, reflection/retrieval time, replanning count, repeated delegation, and human-intervention count. If reflection occurs after the final output, report post-task learning time separately and include it in the end-to-end overhead of continuous execution before the next task begins. The cost of evolution must not be hidden outside the metrics.

### 7.2 Baselines and Memory Controls

| Condition | Configuration | Question addressed |
| --- | --- | --- |
| Single-agent | One agent using the same model and tools | Do collaboration benefits outweigh the additional overhead? |
| Fixed workflow | Fixed responsibilities and handoff order | Are dynamic negotiation and replanning necessary? |
| Dynamic / Cold | Autonomous assignment, empty memory, and no cross-task write-back of retrievable experiences | Basic capability of dynamic collaboration |
| Dynamic / Frozen | A fixed memory snapshot created exclusively from development tasks | Does past experience transfer to new tasks? |
| Dynamic / Online | Start from the same snapshot and update continuously under fixed rules | Benefits, costs, and order sensitivity of sequential learning |

The first two conditions are diagnostic baselines when the budget permits; mandatory requirements remain subject to the course grading rules. Use the same model, tools, task inputs, and predefined budget policy across conditions, and record both budget settings and actual consumption. Fix the Online task order in advance. If multiple permutations are used, restore the same initial snapshot for each. If randomness cannot be controlled fully, retain the configuration and repeat runs as the budget allows; do not present an accidental one-run advantage as a stable conclusion.

### 7.3 Formal Test Isolation

Development tasks are used for debugging, building experiences, and selecting configurations. Do not write the formal Test Set or its answer keys into development memories. Keep the scoring process and its answers outside agent sandboxes, and prevent raw test traces from leaking between conditions.

For Cold/Frozen conditions, reset task-level messages, workspaces, and task caches for each new task. Cross-task state readable by agents is restricted to that condition's initial memory snapshot; the Cold snapshot is empty. Traces and reflections produced during testing may be written to a harness audit area that agents cannot read, or remain visible only within the current task. Later tasks must not bypass the freeze through file tools. Use separate directories and snapshots for different conditions, repeated runs, and task permutations. These restrictions do not prevent recovery, use of feedback, or bounded repair within the same task.

Until the instructor explicitly allows online learning across formal test tasks, use frozen development memories for the main results and demonstrate online evolution first on a self-constructed sequence of training and subsequent new tasks. If the formal rules permit online learning, declare in advance which feedback is visible, when memories are written, the task order, and the reset procedure. Do not expose hidden scores or answer keys as feedback.

GAIA, τ-bench, and AgentBench provide ideas for task organization and verification; they do not replace the course's standardized dataset. GAIA in particular includes multimodal/complex attachments and data-use conditions. See the [memory and evaluation literature review](03_memory_and_evaluation_literature.md) for detailed applicability boundaries.

### 7.4 Proposed Development Tasks and Failure Categories

Self-constructed development tasks should cover at least: a Markdown research brief with sources, Python implementation and test repair, clarification of missing parameters followed by continued execution, task dependencies/parallelism, Git publishing with approval, negative tests for private-file access, and experience transfer across different instances. Define observable completion conditions before running each task. The team budget determines the size of the initial small task set.

Failure categories can draw on MAST's three broad groups—system design, inter-agent misalignment, and task verification—combined with project-specific diagnostic labels for tool errors, timeouts, approvals/permissions, and memory misuse. MAST highlights that multi-agent failures extend beyond an individual model producing an inaccurate answer; this project must still diagnose failures from its own traces. [Why Do Multi-Agent LLM Systems Fail?](https://arxiv.org/abs/2503.13657)

## 8. Continuous Development and Suggested Team Responsibilities

| Phase | Substantive deliverables to commit | Evidence of completion |
| --- | --- | --- |
| P0: This preliminary review | Requirements mapping, literature/project comparisons, and proposed design | Traceable sources and explicit open questions |
| P1: Minimal end-to-end workflow | One permitted model integration, CLI, private/group-chat protocol, and task records | A simple task from input to artifact and metrics |
| P2: Autonomous collaboration | Negotiation, agent-to-agent delegation, a dependency graph, and bounded failure recovery | Traces of worker-initiated delegation and parent-task aggregation |
| P3: Isolation and HITL | Per-agent sandboxes/memory volumes, artifact sharing, pause/resume, and approval for Git publishing | Negative isolation tests, rejection/recovery checks, and actual remote verification |
| P4: Experience mechanism | Feedback distillation, private retrieval, versioning, and Cold/Frozen comparisons | Experience retrieval hits and behavioral evidence on subsequent new tasks |
| P5: Formal evaluation and presentation | Version freeze, integration with the official harness, actual results, failure analysis, architecture documentation, and commit-history screenshots | Reproducible commands, configurations, raw records, and the Week 13 presentation |

Do not assign named members in advance. With four members, responsibilities could be orchestration/communication, tools/sandboxing, memory/learning, and harness/integration, with each member also responsible for related code and tests. With two members, combine responsibilities while ensuring that both continuously contribute substantive functionality and review each other's work. Continuous development should be reflected naturally in the history; do not manufacture progress through empty commits or fabricated historical entries.

The team's first decisions should cover the candidate framework, development environment, minimum set of roles and tools, and permitted scope of critical-action approvals. Confirm questions about official dataset timing, model configuration, online memory, and scoring details with the instructor; other protocol development can proceed in the meantime.

## 9. Verification Status of This Version

Completed: mapping the course requirements, retrieving primary sources, analyzing mechanisms and implementation boundaries, and drafting an initial architecture and evaluation plan.

Not completed: installation of candidate frameworks, course API calls, container-isolation experiments, tool/Git integration, performance measurements, or runs on the course Test Set. This document does not fabricate completion rates, execution times, passing-test screenshots, or code-contribution records.
