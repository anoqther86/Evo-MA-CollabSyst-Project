# Preliminary Review of Open-Source Projects and Engineering Frameworks

- **Compiled by**: FENG Fuzhao
- **Course project**: ARIN 5202 — Evolutionary Multi-Agent Collaboration System

Verification date: 2026-10-26. Status: desk research based on official documentation and repositories; no framework has been installed, run, reproduced, or benchmarked in this review. The recommendations below are engineering judgments under the course constraints, not experimentally verified performance conclusions.

## 1. Initial Selection Recommendation

The first candidate to consider is **Python + LangGraph (orchestration and pause/resume) + a custom message router and task ledger + a separate Docker worker for each agent + separate JSONL/SQLite memory for each agent + a CLI**. This approach requires a small technical validation. The team has not selected a framework, so it should not be presented as the final architecture.

The course requires more than role-playing: task lifecycles must be inspectable, agents must delegate to one another, humans must be able to intervene, file systems must be isolated, and evaluations must be reproducible. LangGraph's persistence, dynamic interrupts, and explicit state are suitable foundation components; the team still needs to implement private-chat permissions, workspace isolation, and learning rules. The framework documentation distinguishes thread state managed by a checkpointer from cross-thread data managed by a store. Persisting a conversation history should not itself be treated as evolution through experience. [F1–F3]

If demonstrating task decomposition and scheduling quickly is a higher priority, **CAMEL Workforce** is a worthwhile alternative for a second small prototype. Its official module explicitly provides a task agent, coordinator, workers, failure handling, HumanToolkit, callbacks, and an option to disable shared memory. These features do not automatically establish an operating-system-level sandbox for each agent. [F7–F9]

## 2. Comparison of Six Highly Relevant Projects

| Project | Capabilities worth adopting | Gaps or risks relative to the course requirements | DeepSeek/HKGAI integration assessment | License and status |
|---|---|---|---|---|
| **LangGraph** | Explicit graph state, composable nodes/subgraphs, checkpoints, and pause/resume through `interrupt()`; useful for implementing a dynamic task ledger | Does not automatically provide permissions for private conversations between a human and each agent; a store namespace is not access control; agent-to-agent delegation tools, process/container isolation, and task-success evaluation remain to be implemented | An official `ChatDeepSeek` integration exists; the HKGAI protocol is unknown, so its provider adapter must wait for the official API documentation | MIT; the official repository and documentation are accessible, making it a candidate foundation library [F1–F4] |
| **AutoGen** | AgentChat, SelectorGroupChat, Swarm, UserProxyAgent, multiple model clients, and a Docker executor; closely aligned with the assignment conceptually | Blocking input through UserProxyAgent is not equivalent to a persistent pause; one Docker executor does not give every agent a private sandbox; examples differ substantially across historical versions | Documentation allows OpenAI-compatible endpoints but explicitly notes that this functionality has not been comprehensively tested; use an actual course-permitted service and test tool calling | Code: MIT; documentation: CC BY 4.0. At this verification, the top of the official README states that the project is archived and no longer maintained, while lower sections still contain maintenance-mode wording; do not adopt it for a new project without review [F5–F6] |
| **Microsoft Agent Framework** | Group-chat and handoff workflows, HITL requests/responses, and checkpoints; the officially recommended direction for new AutoGen-related projects | Framework migration has a cost; group-chat workflows do not inherently wait for free-form input at arbitrary points and require explicit requests/responses; private memory, container boundaries, and a success evaluator still need to be defined | End-to-end DeepSeek/HKGAI integration was not verified in this review; generic clients or examples do not establish compatibility | MIT; Microsoft's currently recommended multi-agent successor framework; retained as a secondary candidate [F10–F12] |
| **CAMEL** | Workforce decomposition/assignment/execution/recovery, HumanToolkit, modular ChatAgent memory, and a DeepSeek provider | Separate roles or memory objects do not imply separate execution environments; explicitly configure the models for all coordinator/task/worker agents, persistence for each agent, and message visibility | Official model documentation lists DeepSeek; HKGAI integration remains to be developed. Default examples may use other models, so running them does not establish compliance with the course requirements | Apache 2.0; the official repository and current documentation are accessible [F7–F9] |
| **CrewAI** | `allow_delegation`, role/task abstractions, Crews/Flows, and events; the current memory system supports scopes | Default shared memory must be replaced with private agent memory; memory may also call OpenAI embeddings by default; current documentation deprecates the built-in code-execution parameters, so old tutorials cannot establish that Docker isolation is complete | The chat provider is configurable, but the entire main/manager/planner/memory/embedding chain must be inspected; routing DeepSeek through a third party does not automatically satisfy the requirement to use the university-provided DeepSeek/HKGAI API | MIT; current official documentation mixes older and newer examples, so dependencies must be locked and the actual APIs checked [F13–F16] |
| **OpenHands Software Agent SDK** | Useful references for code editing, command execution, tools, conversations, DockerWorkspace, events, and action confirmation | Local workspaces are also allowed; optional Docker support does not mean automatic isolation. Assign a distinct workspace/container to each agent explicitly. The full product exceeds the course's minimal UI needs | The SDK supports configurable models, but tool calling against the designated course endpoint and all auxiliary model paths were not verified in this review | MIT, specifically for the software-agent-sdk repository; suitable as a reference for execution workers without necessarily integrating the entire product [F17–F19] |

An accessible official repository and documentation do not amount to an audit of maintenance quality. Before final selection, pin a release/commit, use a dependency lockfile, and retain a record of a minimal integration check. For every framework, Task Completion Rate requires the course project's own evaluator. A completed framework call or the absence of an exception does not establish that the user's goal was achieved.

## 3. Three Common Engineering Misinterpretations

### 3.1 Separate Directories, Separate Conversations, and Actual Sandboxes Are Different

A minimal implementation for this course could give each agent its own container and private volume, or equivalent operating-system isolation, together with a separate memory directory. An ordinary separate process is only an execution unit and does not constitute a sandbox by itself. Do not mount the host root directory, another agent's volumes, or the Docker socket. Set resource, execution-time, and output limits for code execution. Copy shared artifacts through explicit messages and artifact export/import tools, recording who shares what with whom, rather than allowing agents to read one another's workspaces directly. A central orchestrator may maintain metadata, but a model must not be able to select another agent's private path arbitrarily.

AutoGen's executor exposes options such as `container_name`, `work_dir`, and `bind_dir`, while OpenHands exposes DockerWorkspace. These interfaces make isolation boundaries possible; arbitrary initialization of these classes does not establish per-agent isolation. [F6, F18]

### 3.2 OpenAI-Compatible Describes a Protocol, Not the Actual Service Provider

DeepSeek's official documentation explicitly supports a compatible API protocol. [F20] Importing a compatible SDK in client code is therefore different from sending requests to an OpenAI service. The course system must explicitly set the permitted base URL, model, key, and provider, and prevent silent fallback to prohibited services. If the instructor also restricts SDK package names, an HTTP client can call the course API directly to avoid ambiguity.

In particular, check whether the framework's coordinator, planner, reflection/context-compression components, judge, and embedding components inherit the same configuration. CrewAI's current Memory documentation specifies OpenAI embeddings as the default; changing the chat model does not automatically eliminate that call. [F15] The first version can use JSONL/SQLite with keyword or BM25 retrieval for each agent, avoiding an additional embedding API entirely. Whether local embedding models are permitted should remain a question for the instructor's rules.

The assignment does not specify HKGAI's university-specific endpoint, authentication, tool schema, streaming format, or concurrency quota. Do not assume OpenAI compatibility; isolate these differences behind a common provider adapter.

### 3.3 Having an HITL Tool Does Not Guarantee a Pause Before Critical Actions

A natural-language instruction to ask a human when necessary can help clarify ambiguous requirements, but critical actions must pass an approval-state check in the tool layer. For actions such as pushing code, deleting important files, or writing to external systems, first create a reviewable operation object and wait for approval. On resumption, verify that its contents and target remain unchanged. Bind the approval ID to the actual pending action so that changed content is not executed after resumption. LangGraph's checkpoint/interrupt mechanism or MAF's request/response mechanism can support this design; the team must implement the policy itself. [F2, F11]

## 4. Proposed Minimal Technical Validation (Not Yet Performed)

1. **Provider validation**: Use only the instructor-permitted DeepSeek/HKGAI endpoints. Exercise plain text, structured output, one tool call, and one API error/timeout. Record the actual provider without recording keys.
2. **Collaboration validation**: Have a Researcher assign a subtask to a Coder, allow the Coder to ask the Researcher follow-up questions, and have a Reviewer apply independent acceptance rules. A task failure should be reported upstream and allow one reassignment.
3. **Human-interaction and privacy validation**: Support private and group conversations in the CLI. A human's private message to one agent must not be automatically broadcast to the group. Retain traces for critical-action pauses, approval/rejection, and resumption after exit.
4. **Isolation validation**: Agent A's file reads and command attempts must not access B's private marker. Check out-of-bounds paths and symlinks. Only explicitly published artifacts may be transferred.
5. **Memory validation**: Each agent writes its own success/failure experience, which can be retrieved for a subsequent task of the same type but a different instance. Experiences carry sources, applicability conditions, and versions; test answers must not be written directly as general lessons.
6. **Evaluation validation**: Each run retains a task ID, start/end times, a subtask DAG, a termination reason, and evaluator results. Record wall-clock time, human-wait time, and API/tool time so that human waiting is not silently excluded.

These six items are suggested acceptance checks for a future prototype, not additional mandatory course standards or tests that have already passed. A low-cost starting point is 3–4 agents with bounded delegation depth and retries; expand only if the actual tasks require it.

## 5. Official Sources

- [F1] LangGraph repository and MIT license: https://github.com/langchain-ai/langgraph
- [F2] LangGraph Interrupts: https://docs.langchain.com/oss/python/langgraph/interrupts
- [F3] LangGraph Persistence: https://docs.langchain.com/oss/python/langgraph/persistence
- [F4] ChatDeepSeek: https://docs.langchain.com/oss/python/integrations/chat/deepseek
- [F5] AutoGen repository, status, and licenses: https://github.com/microsoft/autogen
- [F6] Additional official AutoGen documentation: models https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/models.html ; HITL https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/human-in-the-loop.html ; Docker executor https://microsoft.github.io/autogen/stable/reference/python/autogen_ext.code_executors.docker.html
- [F7] CAMEL repository and Apache-2.0 license: https://github.com/camel-ai/camel
- [F8] CAMEL Workforce: https://docs.camel-ai.org/key_modules/workforce
- [F9] CAMEL Models / Memory: https://docs.camel-ai.org/key_modules/models ; https://docs.camel-ai.org/key_modules/memory
- [F10] Microsoft Agent Framework repository and MIT license: https://github.com/microsoft/agent-framework
- [F11] Microsoft Agent Framework HITL: https://learn.microsoft.com/en-us/agent-framework/workflows/human-in-the-loop
- [F12] Microsoft Agent Framework Checkpoints: https://learn.microsoft.com/agent-framework/workflows/checkpoints
- [F13] CrewAI repository and MIT license: https://github.com/crewAIInc/crewAI
- [F14] CrewAI Agents, including delegation and code-execution deprecation notes: https://docs.crewai.com/en/concepts/agents
- [F15] CrewAI Memory, including scopes and default embeddings: https://docs.crewai.com/en/concepts/memory
- [F16] CrewAI LLMs: https://docs.crewai.com/en/concepts/llms
- [F17] OpenHands Software Agent SDK and MIT license: https://github.com/OpenHands/software-agent-sdk
- [F18] OpenHands Docker Sandbox: https://docs.openhands.dev/sdk/guides/agent-server/docker-sandbox
- [F19] Original OpenHands SDK paper, Wang et al., 2025, *The OpenHands Software Agent SDK: A Composable and Extensible Foundation for Production Agents*: https://arxiv.org/abs/2511.03690
- [F20] DeepSeek official API getting-started documentation: https://api-docs.deepseek.com/

The source pages may change after verification. Documentation claims have not been taken as evidence that any framework can directly pass the course's closed test set. This review identifies candidate components and gaps that still require validation.
