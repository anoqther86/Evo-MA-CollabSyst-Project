# Literature Review: Memory, Experiential Evolution, and Evaluation

- **Prepared by**: FENG Fuzhao
- **Course project**: ARIN 5202 — Evolutionary Multi-Agent Collaboration System

- Research date: 2026-10-26
- Scope: Independent agent memory, improvement through experience, and automated evaluation for the ARIN 5202 Evolutionary Multi-Agent Collaboration System.
- Status: Preliminary research based on papers and official projects. None of the systems below has been installed or reproduced, and no experimental results for this course have been obtained. The recommendations below are engineering judgments for the course project, not conclusions already validated by the cited papers.

## 1. Reading Priorities and Course Constraints

Prioritize **Reflexion → ExpeL → MultiAgentBench/MARBLE → τ-bench**. The first two provide mechanisms for learning from feedback and reusing experience across tasks without updating LLM weights. The latter two help define verifiable task completion and evaluation of the collaboration process. Voyager, Generative Agents, and A-MEM offer alternative designs; a full port of these systems is not recommended for the first phase.

The course restriction to DeepSeek/HKGAI for all LLMs should also cover reflection, plan generation, summarization, LLM judges, and simulated users. The use of GPT/Claude in an open source project's original paper does not prevent us from adapting its ideas, but example configurations that still call those APIs cannot be used unchanged. Tool calling, structured outputs, stopping conditions, and effectiveness must all be retested after replacing the model. A minimal memory retrieval implementation can start with keyword or full-text search. Confirm whether an additional embedding service complies with the course rules before introducing one.

## 2. Core Papers and Official Projects

### M1. Reflexion: Language Agents with Verbal Reinforcement Learning

- **Authors/year**: Noah Shinn et al.; 2023, NeurIPS 2023.
- **Original paper**: https://arxiv.org/abs/2303.11366
- **Conference source**: https://papers.nips.cc/paper_files/paper/2023/hash/1b44b878bb782e6954cd888628510e90-Abstract-Conference.html
- **Official code**: https://github.com/noahshinn/reflexion
- **Verified mechanism**: Generates verbal reflections from task feedback and stores them in episodic memory for subsequent attempts. Learning does not require updates to model weights.
- **Application to the course project**: After a code test fails, search evidence proves insufficient, or tool arguments are incorrect, each agent records the error, external feedback, and a rule for its next action. These records are retrieved when the agent later executes a relevant task.
- **Applicability limits**: Retrying the same problem several times is correction within a task; it is insufficient evidence of improvement on future new tasks. Evolution in this course should also include retention and transfer across tasks. Reflections may themselves be wrong and should be linked to actual tool responses and test results. An agent's own claim of success is not verification.

### M2. ExpeL: LLM Agents Are Experiential Learners

- **Authors/year**: Andrew Zhao et al.; arXiv 2023, AAAI 2024.
- **Original paper**: https://arxiv.org/abs/2308.10144
- **Conference source**: https://ojs.aaai.org/index.php/AAAI/article/view/29936
- **Official code**: https://github.com/LeapLabTHU/ExpeL
- **Verified mechanism**: Extracts natural language knowledge from successful and unsuccessful experiences on training tasks, then retrieves summaries and successful examples during inference. The paper includes experiential learning across tasks; experience summaries support operations such as adding, modifying, and increasing or decreasing their weights.
- **Application to the course project**: Convert each agent's task logs into experiences with applicability conditions, such as "check field Y before calling tool X." Retain the source task, version, and success/failure counts. Raw logs and retrievable experiences can be stored separately to avoid concatenating the entire history on every turn.
- **Applicability limits**: This is a reference for an individual agent's learning mechanism; it does not automatically provide group chat, task negotiation, or execution sandboxes. The official quick start explicitly uses the OpenAI API and GPT model configurations, so it cannot be used unchanged for this course. Experiences should come from development tasks and execution feedback that may legitimately be retained, not from extracting answers from the closed test set.

### M3. Voyager: An Open-Ended Embodied Agent with Large Language Models

- **Authors/year**: Guanzhi Wang et al.; 2023.
- **Original paper**: https://arxiv.org/abs/2305.16291
- **Project page**: https://voyager.minedojo.org/
- **Official code**: https://github.com/MineDojo/Voyager
- **Verified mechanism**: An automatic curriculum, an executable code skill library, and iterative improvement using environmental feedback, execution errors, and self-verification. The original setting is Minecraft, with black-box calls to GPT-4.
- **Application to the course project**: The Coder Agent can organize text processing scripts that have passed tests into reusable skills, with input/output contracts and test records. Other agents request this capability through explicit task delegation.
- **Applicability limits**: The complete game environment does not match the course objectives. Executable skills in the paper should not automatically be considered safe skills. Reused code must still run in the owning agent's sandbox and remain subject to tool permissions. Prioritize textual experiences in the first phase; a skill library is a later extension.

### M4. Generative Agents: Interactive Simulacra of Human Behavior

- **Authors/year**: Joon Sung Park et al.; 2023, ACM UIST 2023.
- **Original paper**: https://arxiv.org/abs/2304.03442
- **Conference DOI**: https://doi.org/10.1145/3586183.3606763
- **Official code**: https://github.com/joonspk-research/generative_agents
- **Verified mechanism**: Stores experiences in natural language and produces behavior through retrieval, reflection, and planning. A simulated town with 25 agents demonstrates individual and group interactions.
- **Application to the course project**: Each agent maintains its own memory stream and retrieves relevant experiences for the current task. Explicitly distinguish memory from the current chat context.
- **Applicability limits**: Believable social behavior is different from the success rate on tool-based tasks required by this course. Its simulated sandbox is not OS-level execution isolation for each agent. The official project also includes a game frontend and OpenAI configurations; porting these components is not recommended for this course.

### M5. A-MEM: Agentic Memory for LLM Agents

- **Authors/year**: Wujiang Xu et al.; 2025, NeurIPS 2025.
- **Original paper**: https://arxiv.org/abs/2502.12110
- **Conference source**: https://proceedings.neurips.cc/paper_files/paper/2025/hash/19909c36f51abc4856b4560aff3d36d6-Abstract-Conference.html
- **System repository linked in the paper**: https://github.com/agiresearch/A-mem
- **Experimental repository linked in the paper**: https://github.com/WujiangXu/AgenticMemory
- **Verified mechanism**: Creates memory notes with attributes such as context, keywords, and tags, and establishes links between notes. New memories can trigger updates to the context and attributes of existing memories.
- **Application to the course project**: Consider structured notes, links, and version updates if simple experience retrieval produces many duplicate, outdated, or conflicting records.
- **Applicability limits**: Memory organization and improvements in task completion must be measured separately; a more complex memory system is not automatically more effective. Official system examples configure OpenAI/Ollama backends and local embeddings. Adaptation to DeepSeek/HKGAI still requires practical validation. The system does not automatically provide private access controls for each agent.

## 3. Evaluation Papers and Projects

### E1. MultiAgentBench: Evaluating the Collaboration and Competition of LLM agents

- **Authors/year**: Kunlun Zhu et al.; ACL 2025.
- **Published paper**: https://aclanthology.org/2025.acl-long.421/
- **Current official code**: https://github.com/ulab-uiuc/MARBLE
- **Previous URL**: https://github.com/MultiagentBench/MARBLE (The README announces the migration; do not treat the old URL as the only current entry point.)
- **Verified mechanism**: Evaluates both task completion and milestone-based collaboration/competition quality. It compares topologies such as star, chain, tree, and graph, as well as group discussion and cognitive planning.
- **Application to the course project**: Adapt a harness that checks final task completion, key intermediate results, and communication traces. For autonomous delegation, record parent_task_id, agent_id, dependencies, and acceptance evidence to diagnose duplicated work, circular delegation, and lost handoffs.
- **Applicability limits**: A graph advantage in one research setting does not imply that every course task should use a graph. The current official README mentions shared memory and general Docker support, but these do not by themselves demonstrate private file systems and permission isolation for individual agents. Game and competitive tasks are not substitutes for the course tasks. Models, scorers, and task environments require separate adaptation.

### E2. AgentBench: Evaluating LLMs as Agents

- **Authors/year**: Xiao Liu et al.; arXiv 2023, ICLR 2024.
- **Original paper**: https://arxiv.org/abs/2308.03688
- **Conference source**: https://proceedings.iclr.cc/paper_files/paper/2024/hash/e9df36b21ff4ee211a8b71ee8b7e9f57-Abstract-Conference.html
- **Official code**: https://github.com/THUDM/AgentBench
- **Verified mechanism**: Evaluates LLM agents' reasoning and decision making across eight interactive environments and analyzes failure causes. On 2025-10-10, the official repository announced that its main development line had become a function-calling version based on AgentRL, with links to the older v0.1/v0.2 versions.
- **Application to the course project**: Adapt the separation of environments from agents, execution per task, terminal states, error categories, and organization of OS/code tool environments.
- **Applicability limits**: It primarily evaluates agent capabilities and does not directly cover all course requirements for multi-agent group chat and evolution. Citing experiments from the original paper does not mean the current main branch runs the same version. Pin the commit/tag when adopting it and select tasks that meet the text-format and environment requirements. The course does not require introducing RL training as a result.

### E3. τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains

- **Authors/year**: Shunyu Yao et al.; arXiv 2024, ICLR 2025.
- **Original paper**: https://arxiv.org/abs/2406.12045
- **Conference source**: https://proceedings.iclr.cc/paper_files/paper/2025/hash/1b126cc38b8638e07bef37e7b2bb72bf-Abstract-Conference.html
- **Original official code**: https://github.com/sierra-research/tau-bench
- **Verified mechanism**: Simulates dynamic, multi-turn interactions between users and tool agents under domain rules. Tasks are verified by comparing the final database state with the target state. The pass^k metric measures reliability across repeated runs.
- **Application to the course project**: HITL evaluation should measure more than whether the agent asked a question. It should also check whether execution resumed correctly after clarification, authorization was respected, and the final state met the objective. Fixed, scripted user responses can reduce randomness during testing. If an LLM simulates the user, it must also use an allowed model with a fixed configuration.
- **Applicability limits**: The benchmark mainly concerns user–tool-agent interactions, rather than a complete multi-agent platform. Fixed retail/airline rules cannot replace the final unknown tasks. The original README now points to later versions, but this entry analyzes the original τ-bench paper and repository without mixing in scores from newer versions. Do not confuse pass^k, meaning that all k runs succeed, with pass@k, meaning that at least one run succeeds.

### E4. GAIA: a benchmark for General AI Assistants

- **Authors/year**: Grégoire Mialon et al.; arXiv 2023, ICLR 2024.
- **Original paper**: https://arxiv.org/abs/2311.12983
- **Conference source**: https://proceedings.iclr.cc/paper_files/paper/2024/hash/25ae35b5b1738d80f1f03a8713e405ec-Abstract-Conference.html
- **Official dataset**: https://huggingface.co/datasets/gaia-benchmark/GAIA
- **Verified mechanism**: Real-world questions require reasoning, browsing, tool use, and multimodal processing. The dataset has portions with publicly available answers and portions with withheld answers.
- **Application to the course project**: Use the general task style of multi-step search, evidence synthesis, programmatic calculation, and a concise answer as a reference.
- **Applicability limits**: GAIA includes images, audio, and document attachments and cannot be treated unchanged as a course evaluation set restricted to md/txt. Data access is gated, and the official conditions seek to prevent contamination and redistribution in crawlable forms. No data were downloaded or copied during this research. If a permitted text-only subset is used later, disclose the selection rules and explicitly state that its results do not represent scores on the full GAIA benchmark. Prefer adapting task types to create our own development tasks.

## 4. Recommended Minimal Memory Design for the Course

The following is preliminary engineering research, not a project design that has already been selected or implemented.

1. **Each agent owns its logs and memory**: Append raw execution traces. Derived experiences contain an experience ID, applicability conditions, recommended actions, source tasks, tool verification results, a version, and a status. Store the files in that agent's separate mounted directory. A memory namespace is not equivalent to access isolation.
2. **Communication uses explicit messages only**: Agent A cannot directly read B's private memory directory. When B needs to share information, it sends the necessary result or an approved summary, and A stores what it actually receives. Group chat logs are available only to participants; private conversations have their own participant scopes.
3. **Evidence precedes summarization**: Extract candidate experiences after a success or failure that can be automatically verified, and retain counterexamples and old versions. Do not turn unverified reflections into authoritative rules or let one accidental success make an incorrect procedure permanent.
4. **Start simple, then add complexity**: The first version can use structured text logs, keyword retrieval, a small amount of experience context, and expiration/disabled statuses. Whether to adopt A-MEM-style graph links should depend on failure analysis on the development set.
5. **Demonstrate evolution through traceable changes**: Show which task produced an experience, which future task retrieved it, which action it changed, and whether subsequent verification passed. Merely showing a growing memory file does not establish a performance improvement.

## 5. Recommended Evaluation of Cold Start, Frozen Memory, and Online Learning

### 5.1 Establish Interpretable Comparisons

| Mode | Initial memory | Writes during testing | Question addressed |
| --- | --- | --- | --- |
| Cold | Empty | Retain audit logs only; do not make them retrievable by subsequent tasks | What is the baseline capability without prior experience? |
| Frozen | A common snapshot constructed only from the development set | No updates to retrievable experiences | Does development experience transfer to new tasks? |
| Online | Start from the same development snapshot | Retain only permitted execution feedback under rules defined in advance | What are the benefits and costs of accumulating experience during sequential execution? |

Keep the model, tools, number of agents, per-task budget, retry limit, and task order identical when comparing memory mechanisms. If the budget permits, add a control that uses the same history but retrieves only raw logs, to assess whether structured reflection is more effective than direct log reuse. Task order affects the Online mode; use multiple permutations fixed in advance, resetting to the same initial snapshot for each permutation.

Neither Frozen nor Online may read test ground-truth answers, hidden evaluator state, or test traces produced by other experimental conditions. Keep the evaluator separate from agent workspaces. Unless the instructor explicitly permits it, do not use the official closed test set for training or prompt optimization. Whether Online mode may retain memory across test tasks depends on the final course evaluation rules. Until this is confirmed, retain Frozen as the main result and demonstrate online learning on a sequence of self-created development tasks.

The freeze also covers raw traces, old workspaces, and session caches that file tools can read. For Cold/Frozen, reset task-level readable state for every task and mount only that condition's initial memory snapshot. Store newly produced test records in a separate audit area, or make them readable only by the current task. Later tasks must not be able to bypass the freeze through Python or file tools. Isolate conditions, repetitions, and permutations from one another. Feedback and bounded retries within a task remain allowed.

### 5.2 Required Metrics and Definitions

- **Top-level Task Completion Rate**: The number of assigned tasks that pass external acceptance checks without fatal failure, divided by the total number of assigned tasks. Tasks that time out, crash, or remain waiting indefinitely for clarification must not silently disappear from the denominator.
- **Subtask Completion Rate**: A recommended definition is the number of logical subtasks that pass acceptance checks divided by all formally delegated logical subtasks. A retry does not create a new subtask_id. Report cancellations, replacements, blocked states, and timeouts after formal delegation separately, and retain them in the overall denominator. Report N/A when there are no subtasks. Also record decomposition versions and dependencies. Finer decomposition by an agent changes the denominator, so comparisons across systems should prioritize acceptance milestones defined in advance; the runtime subtask ratio serves as a diagnostic metric. Adjust these definitions to the official evaluation rules once released.
- **Execution Time**: End-to-end wall-clock time from receiving the task to completing the final output. Retain total time including human waiting, as required by the course. Separately report model/tool execution time and HITL waiting time to explain differences. Retain the durations of failures and timeouts as well.
- **Auxiliary metrics**: Tool failure rate, duplicate/circular delegation, clarification count, LLM call and token counts, memory retrieval/write counts, and the proportion of each failure category. These metrics explain outcomes and do not replace the course's completion rate and total execution time.

`no crash` is only a reliability condition. A program that terminates normally but produces an incorrect answer or file has not completed the task successfully. Automated evaluation should prioritize observable state: whether target files exist and their contents meet the rules, whether generated code passes held-out tests, whether the Git workspace matches the expected state, and whether answers satisfy the annotation rules. Open-ended writing requires a separately defined, reviewable rubric.

### 5.3 Development Task Types to Implement First

- Search across specified sources and produce a Markdown brief with URLs, checking required fields and sources.
- Generate a Python script from textual requirements, have another agent write/run tests, and return a repair record.
- Clarify missing parameters, verifying whom the agent asks, pausing, resumption, and behavior after a refusal.
- Execute dependency chains and partially parallel tasks, checking subtask handoffs, conflict handling, timeouts, and replanning.
- Run a sequence of new tasks that share a generalizable error pattern, comparing success rates and execution times with and without prior experience.
- Include negative tests for unauthorized file access across agents, confirming that private data cannot be read outside explicit sharing.

## 6. Verification Scope of This Research

This review consulted the original paper abstracts and portions of the full methods, conference pages, and official READMEs listed above. It does not claim a word-by-word reading of every full paper, dependency compatibility testing, or performance reproduction. Repositories may continue to change; pin commits/tags and check licenses, required model endpoints, and runtime resources before introducing actual dependencies. Scores reported in the papers do not directly transfer to DeepSeek/HKGAI and do not represent performance on the course's unreleased test set.
