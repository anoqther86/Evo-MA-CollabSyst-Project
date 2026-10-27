# Literature Review: Collaboration, Orchestration, and Evolution

- **Prepared by**: FENG Fuzhao
- **Course project**: ARIN 5202 — Evolutionary Multi-Agent Collaboration System

Research date: 2026-10-26. Purpose: to support initial design and framework discussions for the ARIN 5202 course project. Suggested adaptations below are engineering analysis, not claims of implementation, reproduction, or successful course evaluation.

## 1. Recommended Reading Priorities

The highest-priority detailed readings are **AgentVerse, Magentic-One, AutoGen, and ChatDev 2.0**. They respectively address dynamic team formation and negotiation, task decomposition and progress recovery, communicative agent abstractions, and execution runtimes with loops and human nodes. **MetaGPT and CAMEL** help explain structured handoffs and role-based communication. **EvoAgent / Evolving Orchestration** clarify different levels at which evolution can operate; reproducing their complete algorithms is not initially required.

For this course, a suitable first goal is an end-to-end workflow combining resumable task scheduling, real tool execution, human intervention, and independent memory/sandboxes for every agent. More complex topology optimization can then be assessed. This recommendation follows from the course requirements; the proposed system's completion rate cannot be inferred directly from published paper results.

## 2. Core Papers and Projects

### C1. AutoGen — Foundations for Multi-Agent Communication

- **Paper**: Qingyun Wu et al., *AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation*. First posted on arXiv in 2023; COLM 2024.
- **Primary sources**: [arXiv](https://arxiv.org/abs/2308.08155), [COLM OpenReview](https://openreview.net/forum?id=BAakY1hNKS), [Microsoft Research publication record](https://www.microsoft.com/en-us/research/publication/autogen-enabling-next-gen-llm-applications-via-multi-agent-conversation-framework/).
- **Official project**: [microsoft/autogen](https://github.com/microsoft/autogen).
- **Mechanism**: A unified conversable-agent abstraction allows LLMs, tools, and human input to participate in the same messaging process. Interaction behavior can be defined through natural language and code.
- **Relevant requirements**: One-to-one and group communication, agent-to-agent delegation, human interaction, and tool-execution interfaces.
- **Suggested adaptation**: Separate message routing from model calls. Preserve sender, recipient, conversation, parent task, and tool results in messages. Represent requests for human input as explicit runtime states.
- **Still requiring implementation or verification**: Persistent experience-based learning for each agent, strictly private file systems, controlled GitHub publishing, and course evaluation do not follow automatically from adopting a chat framework. Example model defaults also cannot be reused without checking course restrictions.
- **Version risk as of the research date**: The official README states that the project is archived and no longer maintained by Microsoft, and recommends [Microsoft Agent Framework](https://github.com/microsoft/agent-framework) for new users. AutoGen is therefore a valuable mechanism reference, but should not become a new project's main dependency without evaluation. Older announcements about continued critical fixes should not be used to describe its current status.

### C2. AgentVerse — A Foundational Reference for Dynamic Division of Work and Negotiation

- **Paper**: Weize Chen et al., *AgentVerse: Facilitating Multi-Agent Collaboration and Exploring Emergent Behaviors*. ICLR 2024; first posted on arXiv in 2023.
- **Primary sources**: [ICLR publication page](https://proceedings.iclr.cc/paper_files/paper/2024/hash/578e65cdee35d00c708d4c64bce32971-Abstract-Conference.html), [original paper](https://proceedings.iclr.cc/paper_files/paper/2024/file/578e65cdee35d00c708d4c64bce32971-Paper-Conference.pdf).
- **Official project**: [OpenBMB/AgentVerse](https://github.com/OpenBMB/AgentVerse).
- **Mechanism**: A four-stage loop of Expert Recruitment, Collaborative Decision-Making, Action Execution, and Evaluation. Expert configurations are generated from the goal, and feedback informs adjustments to team composition. The paper also examines behaviors such as conformity and proactive assistance during collaboration.
- **Relevant requirements**: Automatic decomposition of high-level tasks, role negotiation, tool execution, and adjustment after failure. These mechanisms align more closely with autonomous delegation than a fixed planner → programmer → reviewer pipeline alone.
- **Suggested adaptation**: Announce subtasks and acceptance criteria before execution. Allow workers to accept, decline, or propose reassignment. Return structured failure reasons to inform replanning.
- **Limitations**: Reported improvements depend on the models and tasks used; discussion among multiple agents does not necessarily improve results. The paper also observes incorrect feedback causing a correct answer to be changed into an incorrect one. Automatically recruiting new roles is neither cross-task long-term learning nor the creation of isolated operating-system sandboxes.

### C3. Magentic-One — General Task Orchestration and Failure Recovery

- **Paper**: Adam Fourney et al., *Magentic-One: A Generalist Multi-Agent System for Solving Complex Tasks*. arXiv:2411.04468, 2024.
- **Primary sources**: [Abstract](https://arxiv.org/abs/2411.04468), [full paper](https://arxiv.org/html/2411.04468v1), [official usage documentation](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/magentic-one.html).
- **Official project**: [Magentic-One in AutoGen](https://github.com/microsoft/autogen/tree/main/python/packages/autogen-magentic-one). The official documentation describes a subsequent migration to the `autogen-agentchat` interface; code from the old package should not be mixed with examples for the new interface.
- **Mechanism**: An Orchestrator schedules WebSurfer, FileSurfer, Coder, and ComputerTerminal. An outer loop maintains a task ledger containing facts, information to investigate, and plans. An inner loop maintains a progress ledger covering progress, loop detection, the next agent, and instructions. Stagnation triggers replanning.
- **Relevant requirements**: Web retrieval, file handling, code writing and execution, autonomous delegation of complex tasks, and recording execution time and failure modes.
- **Suggested adaptation**: Separate task plans from execution progress. Define explicit limits on elapsed time, failures, and replanning. Base completion decisions on artifacts or check results rather than agents' own claims of completion.
- **Limitations**: The task ledger in the paper is short-term state within a task; it cannot directly replace each agent's cross-task memory. Multimodal browsing and PDF/Office handling exceed the necessary scope of this course. Its orchestration ideas can be adapted while exposing only text retrieval, Markdown/TXT, and code tools. Its AutoGen dependency is also subject to the maintenance status described above.

### C4. MetaGPT — Structured Handoffs and Intermediate Artifacts

- **Paper**: Sirui Hong et al., *MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework*. ICLR 2024; first posted on arXiv in 2023.
- **Primary sources**: [Official ICLR page](https://proceedings.iclr.cc/paper_files/paper/2024/hash/6507b115562bb0a305f1958ccc87355a-Abstract-Conference.html), [arXiv](https://arxiv.org/abs/2308.00352).
- **Official project**: [FoundationAgents/MetaGPT](https://github.com/FoundationAgents/MetaGPT).
- **Mechanism**: Standard operating procedures (SOPs) are encoded into multi-agent collaboration so that specialized roles divide work, inspect intermediate results, and reduce cascading errors.
- **Relevant requirements**: Complex task decomposition, role collaboration, code artifacts, and auditable execution.
- **Suggested adaptation**: Handoffs should include inputs, outputs, constraints, and acceptance checks rather than only a chat message. Use versioned Markdown artifacts to connect requirements, plans, implementations, and test results.
- **Limitations**: Software-company roles and SOPs have a strong domain bias. Because the course test set is unknown, not every task should be forced into a product-manager/architect/programmer pipeline. A fixed SOP alone does not establish dynamic negotiation, long-term evolution, or independent sandboxes.

### C5. ChatDev / ChatDev 2.0 — Distinguishing Paper Generations and Code Branches

- **Classic paper**: Chen Qian et al., *ChatDev: Communicative Agents for Software Development*. ACL 2024; [ACL Anthology](https://aclanthology.org/2024.acl-long.810/). It constrains discussion stages through a chat chain and uses communicative dehallucination to improve communication during design, coding, and testing.
- **New paper**: Yufan Dang et al., *ChatDev 2.0: A No-Code Multi-Agent Platform for Developing Everything*. arXiv:2609.00714, 2026-09-01; [abstract](https://arxiv.org/abs/2609.00714), [full paper](https://arxiv.org/html/2609.00714v1). This review confirms only its preprint status and does not describe it as a published conference paper.
- **Official project**: [OpenBMB/ChatDev](https://github.com/OpenBMB/ChatDev). The current `main` branch is 2.0 / DevAll; the classic implementation is in [`chatdev1.0`](https://github.com/OpenBMB/ChatDev/tree/chatdev1.0). The official README announces that 2.0 was released on 2026-01-07.
- **2.0 mechanism**: Declarative configurations are compiled into executable graphs. Semantic edges separately control data propagation and execution triggering. The runtime handles cyclic dependencies and includes Agent, Human, Python, and Subgraph nodes. Human nodes can pause the corresponding execution path, collect feedback, and resume execution.
- **Relevant requirements**: Heterogeneous execution units, group workflows, human intervention, code execution, and trajectory inspection. It is a more recent system reference worth studying.
- **Suggested adaptation**: Separate message contents from conditions that trigger the next step. Support pausing, saving, and resuming runtime state. Handle retries and loop termination explicitly.
- **Limitations**: The paper explicitly states that users still need to design roles, prompts, dependencies, and control conditions; configuring a workflow does not imply automatic task decomposition. Its visual interface is not a grading priority for this course, so reproducing the canvas is not recommended. A built-in memory store does not establish that experience improves performance, and workspace configuration does not establish secure isolation for each agent. DeepSeek/HKGAI integration and per-agent sandboxes require separate empirical checks.

### C6. CAMEL — Role-Based Communication and Termination Protocols

- **Paper**: Guohao Li et al., *CAMEL: Communicative Agents for “Mind” Exploration of Large Language Model Society*. NeurIPS 2023.
- **Primary sources**: [Official NeurIPS page](https://proceedings.neurips.cc/paper/2023/hash/a3621ee907def47c1b952ade25c67698-Abstract-Conference.html), [arXiv](https://arxiv.org/abs/2303.17760).
- **Official project**: [camel-ai/camel](https://github.com/camel-ai/camel).
- **Mechanism**: Role-playing and inception prompting establish autonomous collaborative conversations for studying instruction following and role interaction.
- **Relevant requirements**: Role heterogeneity, agent-to-agent communication, and preservation of task constraints.
- **Suggested adaptation**: Role prompts should specify responsibilities, permitted tools, output interfaces, and stopping conditions. Use communication acts such as requesting assistance and reporting failure instead of endless polite exchanges.
- **Limitations**: A simulated user agent is not a real human approver. The role-based conversations in the classic paper do not establish a complete tool-permission system, persistent per-agent memory, or execution sandboxes. The current CAMEL engineering library has added many capabilities; the paper's contributions and the features of a specific library version should be discussed separately.

### C7. EvoAgent — Configuration Evolution and Experience Memory as Distinct Mechanisms

- **Paper**: Siyu Yuan et al., *EvoAgent: Towards Automatic Multi-Agent Generation via Evolutionary Algorithms*. NAACL 2025; first posted on arXiv in 2024.
- **Primary sources**: [ACL Anthology](https://aclanthology.org/2025.naacl-long.315/), [original paper](https://aclanthology.org/2025.naacl-long.315.pdf), [project page](https://evo-agent.github.io/).
- **Official project**: [siyuyuan/evoagent](https://github.com/siyuyuan/evoagent).
- **Mechanism**: Agent configurations, including roles, skills, and prompts, become objects of evolution. LLMs implement operations such as crossover, mutation, and selection to generate diverse agents and aggregate their results.
- **Relevant requirements**: Automatic role generation and evolution of capability configurations; this can serve as an advanced comparison against a fixed-role system.
- **Suggested adaptation**: Version agent configurations. Record the source task, candidate changes, and retention rationale for each update. Select new configurations only on an independent development set.
- **Limitations**: Configuration generation and candidate search add model calls and elapsed time, so a benefit to the course's efficiency metric should not be assumed. Population generation in the paper does not automatically satisfy cross-task experience learning for every persistent agent identity, nor does it provide a complete tool platform. This paper is distinct from another work named EvoAgent on continual world models (arXiv:2502.05907); the two should not be confused when citing them.

## 3. Advanced Reference: A Learnable Orchestrator

**Yufan Dang et al., *Multi-Agent Collaboration via Evolving Orchestration*, NeurIPS 2025.** Primary sources: [Official NeurIPS page](https://proceedings.neurips.cc/paper_files/paper/2025/hash/f1320d2e2842169c6fc89dcbd80e94d0-Abstract-Conference.html), [arXiv:2505.19591](https://arxiv.org/abs/2505.19591). Code is available in the [`puppeteer` branch of `OpenBMB/ChatDev`](https://github.com/OpenBMB/ChatDev/tree/puppeteer).

This paper uses a central orchestrator trained through reinforcement learning to determine agent execution order and priority dynamically from the current state. It demonstrates that evolution can operate on collaboration structure as well as individual agent memory. For an API-driven course project, the initial recommendation is to adopt state-dependent routing rather than a fixed sequence, without making reproduction of its RL training mandatory. Training data, optimization budget, and expected benefits would require separate justification.

## 4. Direct Implications for the Course Implementation

The following are analytical recommendations.

| Requirement | Mechanism references | Observable behavior to implement in this project |
| --- | --- | --- |
| Private human–agent messaging and group chats | AutoGen / CAMEL | Route private and group messages separately; make recipients and conversations traceable; do not broadcast private content by default |
| Autonomous decomposition and mutual delegation | AgentVerse / Magentic-One | Generate subtasks, negotiate ownership, support worker-initiated delegation, and return results to the parent task |
| HITL for ambiguous information and critical actions | AutoGen / ChatDev 2.0 | Record explicit pause reasons, pending questions, and resume tokens; continue from the prior state after the human reply |
| Reliable execution and recovery | Magentic-One / MetaGPT | Record tool results, artifacts, and acceptance checks; support bounded repairs or reassignment after failure |
| Independent memory and evolution | Requires dedicated memory research; EvoAgent supplements this with configuration evolution | Each agent independently stores verified experience from successes/failures; future tasks retrieve and apply it; compare with and without memory |
| Independent sandboxes and private file systems | These collaboration papers do not directly establish compliance | Separately implement and test execution isolation, path permissions, and explicit artifact handoffs |
| Efficiency | Magentic-One's budgets and stagnation handling; dynamic routing in Evolving Orchestration | Simple tasks can invoke fewer agents; complex tasks can run in parallel according to dependencies; record time spent on all model/tool calls |

**Scope note**: Exclusive use of DeepSeek/HKGAI is compatible with heterogeneous roles. Heterogeneity can arise from different roles, tools, permissions, and private memories. Whether multiple models from the same provider are permitted remains subject to course clarification. This review does not treat open source default model configurations as course authorization or claim that any candidate has already run successfully on the designated APIs.

## 5. Source Verification and Remaining Work

- The original publication pages, abstracts, and key mechanisms of the papers above have been checked. Technical details refer to the original method sections or official documentation, not third-party articles as technical evidence.
- Classic papers, current repositories, and different code branches have been distinguished. Candidate projects have not been run, and no fabricated completion rates or latency measurements are reported.
- The locations of the `chatdev1.0` and `puppeteer` branches are explicitly provided by the official README / NeurIPS paper. Direct retrieval of these branch pages through the web tool was restricted during this review, so no source-code-level inspection is claimed. OpenReview triggered browser verification; AutoGen's COLM 2024 publication status was separately confirmed through Microsoft Research's official publication record.
- Once the official APIs are available, engineering choices still require minimal validation using the same tasks, models, and budgets: tool calling, structured responses, human pause/resume, context persistence, isolated paths, and bounded retries.
- This reading list was selected around the course requirements. It is a focused preliminary review, not a systematic review or exhaustive search.
