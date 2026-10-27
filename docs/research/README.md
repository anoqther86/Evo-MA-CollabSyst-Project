# Literature Review and Preliminary Project Research

- **Course**: ARIN 5202 — Machine Learning for Natural Language Processing
- **Project**: Evolutionary Multi-Agent Collaboration System
- **Prepared by**: FENG Fuzhao
- **Research date**: 2026-10-26 (Asia/Shanghai)
- **Stage**: Initial literature review and engineering feasibility study for team discussion; the final approach has not yet been selected.
- **Repository language**: English. Documentation, comments, commit messages, issues, and pull request descriptions should be written in English.

## Scope of This Research

This review maps the course requirements to multi-agent communication and autonomous delegation, human intervention, individual memory and learning from experience, isolated execution environments, tool integration, and automated evaluation. It prioritizes original papers, official conference pages, authors' official repositories, and official framework documentation. For each area, it distinguishes mechanisms described in the literature, designs that could be adapted for this course, and components that the team would still need to implement.

This submission contains research only. It does not include a system implementation, framework installation tests, or reproduced performance results. There are no experimental results on the course Test Set, and no candidate architecture is claimed to satisfy all requirements already. All implementation steps and numerical limits are proposals for discussion, not additional requirements imposed by the instructor.

## Document Guide

| Document | Contents | Suggested readers |
| --- | --- | --- |
| [01_requirements_and_scope.md](01_requirements_and_scope.md) | Requirement mapping, acceptance evidence, and ambiguities in the original specification | All team members; read first |
| [02_collaboration_literature.md](02_collaboration_literature.md) | AutoGen, AgentVerse, Magentic-One, MetaGPT, ChatDev/2.0, CAMEL, EvoAgent, and Evolving Orchestration | Collaboration and scheduling module owners |
| [03_memory_and_evaluation_literature.md](03_memory_and_evaluation_literature.md) | Reflexion, ExpeL, Voyager, Generative Agents, A-MEM; MultiAgentBench, AgentBench, τ-bench, and GAIA | Memory and evaluation module owners |
| [04_open_source_frameworks.md](04_open_source_frameworks.md) | Comparison of LangGraph, AutoGen, Microsoft Agent Framework, CAMEL, CrewAI, and OpenHands SDK, including compatibility risks | Engineering and framework selection owners |
| [05_preliminary_system_design.md](05_preliminary_system_design.md) | Candidate architecture, private/group messaging, peer delegation, per-agent isolation, experience feedback loop, metrics, and phased development plan | All team members for discussion and implementation planning |

## Current Recommendations

First validate a focused implementation route: **Python + LangGraph orchestration + custom message/task protocols + a separate Docker environment and memory for each agent + a CLI + automated acceptance checks**. CAMEL Workforce is an alternative for rapid prototyping. This recommendation reflects the course's inspectable requirements and a manageable engineering scope; it has not been validated by comparing frameworks on identical tasks. See the [framework feasibility review](04_open_source_frameworks.md) for the rationale and limitations.

For the initial evolution mechanism, draw on **Reflexion + ExpeL**: extract lessons with explicit applicability conditions from actual execution feedback, store them separately for each agent, and retrieve and reuse them on future tasks. Model weight updates are not required at this stage. Later, compare runs without historical memory, runs with frozen development-set memory, and online learning where permitted to determine whether memory improves completion rate and execution time. See the [memory and evaluation review](03_memory_and_evaluation_literature.md) for the original papers and the limits of their applicability.

### Six Recommended Starting Points

| Reading | Question to answer |
| --- | --- |
| AgentVerse | How can agents negotiate, accept, or adjust roles for the current task? |
| Magentic-One | How can the system maintain a task plan, detect stalled progress, and replan within a fixed limit? |
| Reflexion | How can execution feedback become useful experience for a later attempt? |
| ExpeL | How can we distinguish retries on the same task from experience transfer to new tasks? |
| MultiAgentBench / MARBLE | How can we assess both task artifacts and the collaboration process? |
| Official LangGraph persistence and interrupt documentation | How can we implement resumable execution state and human intervention? |

This is a suggested reading order for this project, not a performance ranking of the papers or frameworks.

## Key Distinctions Identified in the Review

1. **Evaluate persistence and learning separately**: Saving a conversation does not establish that experience changes later actions. Track each lesson's source, the tasks that retrieve it, and the resulting validation outcomes.
2. **Isolation must cover every agent**: Running generated code inside one shared container is insufficient to demonstrate that each agent has a private execution environment and file system.
3. **Success requires external evidence**: A process finishing without a crash, an agent claiming completion, or all subtasks being marked `done` does not, by itself, establish that the top-level goal was achieved.
4. **The standardized model restriction also covers auxiliary calls**: Check planners, reflection agents, judges, user simulators, and model calls hidden inside frameworks. The HKGAI integration must follow the actual documentation supplied by the course.
5. **Record papers and current code versions separately**: AutoGen's official documentation currently recommends Microsoft Agent Framework for new projects; ChatDev's main branch has moved to 2.0; the MARBLE repository location and AgentBench main development line have also changed. See the corresponding documents for details.

## Development Records

This material can form one genuine research commit, using the requested English commit message: `Literature review and preliminary project research`. It does not replace the course requirement for each team member to make substantial code contributions continuously during subsequent development.

Make further commits around small, verifiable features, preserving the actual contributor identities, test evidence, and related discussions. Include screenshots of the genuine Git history in the final documentation. No member contributions, test scores, or historical screenshots have been prefilled here. See the [preliminary design](05_preliminary_system_design.md) for the phased work plan.

## Sources and Verification Scope

Links to papers and official projects accompany each literature entry; framework sources are collected at the end of the framework review. The source access date is 2026-10-26 throughout. Primary sources and key mechanisms were checked, but this is not an exhaustive survey and does not claim a line-by-line reading of every paper. Implementation will still require pinning dependency versions, checking licenses and default model settings, and validating integration with the actual course API.
