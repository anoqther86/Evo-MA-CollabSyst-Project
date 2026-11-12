# 协作、调度与演化文献调研

> 版本说明（2026-11-12）：本文件恢复为中文，保留 2026-10-26 的预研快照。后续文献与版本变化见 [11 月调研更新](06_research_update_2026-11-09.md)；正式实施建议以 [系统设计与执行文档](../design/01_system_design_and_execution_plan.md) 为当前讨论稿。

- **整理署名**：FENG Fuzhao
- **课程项目**：ARIN 5202 — Evolutionary Multi-Agent Collaboration System

调研日期：2026-10-26。用途：供 ARIN 5202 课程项目初期选型讨论；这里的“可借鉴”是工程分析，不代表已实现、已复现或已通过课程评测。

## 1. 建议优先级

最值得精读的是 **AgentVerse、Magentic-One、AutoGen、ChatDev 2.0**：它们分别对应动态组队与协商、任务分解与进度恢复、可通信的 agent 抽象、包含循环与人工节点的执行运行时。**MetaGPT、CAMEL**用于理解结构化交接和角色通信。**EvoAgent / Evolving Orchestration**用于界定“演化”的不同实现层次，暂不要求照搬其完整算法。

本课程更适合先完成“可恢复的任务调度 + 真实工具执行 + 人工介入 + 每个 agent 独立记忆/沙箱”的纵向闭环，再比较是否需要复杂拓扑优化。以上是根据课程要求作出的建议，不能从论文成绩直接推导本系统的完成率。

## 2. 核心文献与项目

### C1. AutoGen — 多智能体通信基础

- **论文**：Qingyun Wu et al., *AutoGen: Enabling Next-Gen LLM Applications via Multi-Agent Conversation*. arXiv 首发 2023；COLM 2024。
- **原始来源**：[arXiv](https://arxiv.org/abs/2308.08155)、[COLM OpenReview](https://openreview.net/forum?id=BAakY1hNKS)、[Microsoft Research 发表信息](https://www.microsoft.com/en-us/research/publication/autogen-enabling-next-gen-llm-applications-via-multi-agent-conversation-framework/)。
- **官方项目**：[microsoft/autogen](https://github.com/microsoft/autogen)。
- **机制**：统一可对话 agent 抽象，使 LLM、工具及人工输入参与同一消息交互过程；交互行为可通过自然语言及代码定义。
- **对应要求**：1 对 1、群组通信、agent-to-agent 委派、人工交互和执行工具接口。
- **可借鉴内容（建议）**：消息路由独立于模型调用；为消息保留发送方、接收方、会话、父任务和工具结果；将“请求人工输入”表示为明确的运行状态。
- **仍需自建/核验**：持久的每-agent 经验学习、严格私有文件系统、受控 GitHub 发布和课程评测，不会因为采用一个聊天框架自动成立。示例默认模型也不能直接沿用到本课程。
- **截至调研日的版本风险**：官方 README 明示项目已归档、不再由 Microsoft 维护，并推荐新用户使用 [Microsoft Agent Framework](https://github.com/microsoft/agent-framework)。因此它是高价值机制参考，但不宜未经评估就作为新项目主依赖。不要依据较旧的“仍提供关键修复”公告描述当前状态。

### C2. AgentVerse — 最贴合“动态分工与协商”的经典文献

- **论文**：Weize Chen et al., *AgentVerse: Facilitating Multi-Agent Collaboration and Exploring Emergent Behaviors*. ICLR 2024；arXiv 首发 2023。
- **原始来源**：[ICLR 论文页面](https://proceedings.iclr.cc/paper_files/paper/2024/hash/578e65cdee35d00c708d4c64bce32971-Abstract-Conference.html)、[原论文](https://proceedings.iclr.cc/paper_files/paper/2024/file/578e65cdee35d00c708d4c64bce32971-Paper-Conference.pdf)。
- **官方项目**：[OpenBMB/AgentVerse](https://github.com/OpenBMB/AgentVerse)。
- **机制**：Expert Recruitment、Collaborative Decision-Making、Action Execution、Evaluation 四阶段闭环；根据目标生成专家配置，再根据反馈调整团队组成。论文同时考察了协作中的从众、主动帮助等行为。
- **对应要求**：对高层任务自动分解、角色协商、工具执行以及失败后的调整，比只使用固定“规划者→程序员→评审者”流水线更贴近课程中的自主委派。
- **可借鉴内容（建议）**：执行前先公布子任务与验收条件；worker 可以接受、拒绝或建议重新分配；失败应返回结构化原因，推动重规划。
- **局限**：原论文中的改善依赖具体模型与任务，不能认为多人讨论必然改善结果；论文也观察到错误反馈导致原本正确的回答被改错。自动招募新的角色不等于跨任务长期学习，更不等于创建了隔离的操作系统沙箱。

### C3. Magentic-One — 通用任务调度与失败恢复

- **论文**：Adam Fourney et al., *Magentic-One: A Generalist Multi-Agent System for Solving Complex Tasks*. arXiv:2411.04468，2024。
- **原始来源**：[论文摘要](https://arxiv.org/abs/2411.04468)、[论文全文](https://arxiv.org/html/2411.04468v1)、[官方使用说明](https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/magentic-one.html)。
- **官方项目**：[AutoGen 中的 Magentic-One](https://github.com/microsoft/autogen/tree/main/python/packages/autogen-magentic-one)；官方文档说明后续已迁移至 `autogen-agentchat` 接口，不能把老包代码与新示例混用。
- **机制**：Orchestrator 调度 WebSurfer、FileSurfer、Coder、ComputerTerminal。外层循环维护 task ledger（事实、待查信息、计划等），内层循环维护 progress ledger（进度、循环检测、下一执行者与指令），停滞时重新规划。
- **对应要求**：网络检索、文件处理、写代码与执行、复杂任务自动委派、执行时间与失败模式记录。
- **可借鉴内容（建议）**：将任务计划和执行进度分开；设置明确的时间预算、失败次数与重规划预算；让完成判断依赖产物或检查结果，避免只靠 agent 自称完成。
- **局限**：论文的 task ledger 是任务内短期状态，不能直接代替每个 agent 的跨任务记忆。多模态浏览器、PDF/Office 等能力超出本课程的必要范围；可借鉴调度思想，仅开放文本检索、Markdown/TXT 和代码工具。其 AutoGen 依赖也受上文维护状态影响。

### C4. MetaGPT — 结构化交接与中间产物

- **论文**：Sirui Hong et al., *MetaGPT: Meta Programming for A Multi-Agent Collaborative Framework*. ICLR 2024；arXiv 首发 2023。
- **原始来源**：[ICLR 正式页面](https://proceedings.iclr.cc/paper_files/paper/2024/hash/6507b115562bb0a305f1958ccc87355a-Abstract-Conference.html)、[arXiv](https://arxiv.org/abs/2308.00352)。
- **官方项目**：[FoundationAgents/MetaGPT](https://github.com/FoundationAgents/MetaGPT)。
- **机制**：把标准工作流程（SOP）编码进多智能体协作，使专业角色分工、检查中间结果并减少级联错误。
- **对应要求**：复杂任务分解、角色协作、代码产物和可审计的执行过程。
- **可借鉴内容（建议）**：交接对象应包含输入、输出、约束和验收检查，而不是只有一段聊天；用版本化的 Markdown 产物串起需求、计划、实现与测试结果。
- **局限**：软件公司式角色和 SOP 有明显领域偏向。课程测试集未知，不能把所有任务硬塞进产品经理/架构师/程序员流水线；固定 SOP 本身不能证明动态协商、长期演化和独立沙箱成立。

### C5. ChatDev / ChatDev 2.0 — 必须区分论文代际与代码分支

- **经典论文**：Chen Qian et al., *ChatDev: Communicative Agents for Software Development*. ACL 2024；[ACL Anthology](https://aclanthology.org/2024.acl-long.810/)。以 chat chain 约束讨论阶段，通过 communicative dehallucination 改进设计、编码和测试阶段的沟通。
- **新论文**：Yufan Dang et al., *ChatDev 2.0: A No-Code Multi-Agent Platform for Developing Everything*. arXiv:2609.00714，2026-09-01；[摘要](https://arxiv.org/abs/2609.00714)、[全文](https://arxiv.org/html/2609.00714v1)。本次只确认预印本身份，不将其写成已发表会议论文。
- **官方项目**：[OpenBMB/ChatDev](https://github.com/OpenBMB/ChatDev)。当前 `main` 为 2.0 / DevAll；经典实现见 [`chatdev1.0`](https://github.com/OpenBMB/ChatDev/tree/chatdev1.0)。官方 README 宣布 2.0 于 2026-01-07 发布。
- **2.0 机制**：声明式配置编译为可执行图，语义边分别控制数据传播和执行触发；运行时处理循环依赖，包含 Agent、Human、Python、Subgraph 等节点。Human 节点可暂停对应执行路径、收集反馈并恢复。
- **对应要求**：异构执行单元、群组流程、人工介入、代码执行与轨迹检查；是值得研究的较新系统参考。
- **可借鉴内容（建议）**：把“消息内容”和“下一步触发条件”分开；运行状态可暂停、保存、恢复；显式处理重试和循环终止。
- **局限**：论文明确指出用户仍需设计角色、提示、依赖与控制条件，因此画好了工作流不等于自动任务分解。其可视化界面不是本课程得分重点；不建议花时间复制画布。内置 memory store 不自动证明经验带来收益；workspace 配置也不等于每-agent 安全隔离。DeepSeek/HKGAI 接入与逐-agent 沙箱应单独实测。

### C6. CAMEL — 角色通信与终止协议

- **论文**：Guohao Li et al., *CAMEL: Communicative Agents for “Mind” Exploration of Large Language Model Society*. NeurIPS 2023。
- **原始来源**：[NeurIPS 正式页面](https://proceedings.neurips.cc/paper/2023/hash/a3621ee907def47c1b952ade25c67698-Abstract-Conference.html)、[arXiv](https://arxiv.org/abs/2303.17760)。
- **官方项目**：[camel-ai/camel](https://github.com/camel-ai/camel)。
- **机制**：以角色扮演和 inception prompting 建立自主协作对话，研究指令遵循与角色交互。
- **对应要求**：角色异构性、agent-to-agent 通信、任务约束保持。
- **可借鉴内容（建议）**：角色提示明确职责、允许的工具、输出接口和停止条件；用“请求帮助”“报告失败”等通信动作替代无休止客套对话。
- **局限**：模拟的 user agent 不是一个真实人类审批者。经典论文的角色对话不证明具备完整的工具权限体系、每-agent 持久记忆和执行沙箱。当前 CAMEL 工程库已扩展很多能力，应分开讨论论文贡献与具体版本功能。

### C7. EvoAgent — “演化 agent 配置”与“记住经验”不是同一机制

- **论文**：Siyu Yuan et al., *EvoAgent: Towards Automatic Multi-Agent Generation via Evolutionary Algorithms*. NAACL 2025；arXiv 首发 2024。
- **原始来源**：[ACL Anthology](https://aclanthology.org/2025.naacl-long.315/)、[原论文](https://aclanthology.org/2025.naacl-long.315.pdf)、[项目页](https://evo-agent.github.io/)。
- **官方项目**：[siyuyuan/evoagent](https://github.com/siyuyuan/evoagent)。
- **机制**：把角色、技能和提示等 agent 配置作为可演化对象，使用 LLM 实现 crossover、mutation、selection 等操作，生成多样化 agent 并整合结果。
- **对应要求**：自动角色生成与能力配置演化，可作为固定角色系统的进阶对照。
- **可借鉴内容（建议）**：版本化 agent 配置；每次更新记录来源任务、候选变化和保留理由；仅在独立开发集上筛选新配置。
- **局限**：配置生成与候选集搜索会增加模型调用和时间，不能假设它有利于课程效率指标。论文的种群生成不自动满足每个固定身份 agent 的跨任务经验学习，更不包括完整工具平台。该文不是另一篇同名、研究 continual world model 的 EvoAgent（arXiv:2502.05907），引用时不要混淆。

## 3. 进阶补充：可学习调度器

**Yufan Dang et al., *Multi-Agent Collaboration via Evolving Orchestration*, NeurIPS 2025。** 原始来源：[NeurIPS 正式页面](https://proceedings.neurips.cc/paper_files/paper/2025/hash/f1320d2e2842169c6fc89dcbd80e94d0-Abstract-Conference.html)、[arXiv:2505.19591](https://arxiv.org/abs/2505.19591)；代码在 [`OpenBMB/ChatDev` 的 `puppeteer` 分支](https://github.com/OpenBMB/ChatDev/tree/puppeteer)。

该文使用经强化学习训练的中央调度器，根据当前状态动态决定 agent 的执行顺序和优先级。它说明“演化”也可以作用于协作结构，而非只修改 individual agent 记忆。对于 API 驱动的课程项目，建议先借鉴“按状态路由而非固定顺序”的设计，暂不把复现其 RL 训练列为必要工作；训练数据、优化预算和收益都需要另行论证。

## 4. 对课程实现的直接启示（分析性建议）

| 要求 | 机制参考 | 本项目应落地的可验收行为 |
|---|---|---|
| 人机私聊与群聊 | AutoGen / CAMEL | 私聊与群聊分别路由，接收者和会话可追踪；私聊内容不默认广播 |
| 自主分解和相互委派 | AgentVerse / Magentic-One | 产生子任务、协商负责人、支持 worker 发起委派，结果回到父任务 |
| 模糊信息和关键动作 HITL | AutoGen / ChatDev 2.0 | 明确暂停原因、待决问题、恢复令牌；人工回复后从原状态继续 |
| 可靠执行和恢复 | Magentic-One / MetaGPT | 记录工具结果、产物和验收检查；失败能限次修复或重新分配 |
| 独立记忆与演化 | 需结合专门记忆研究；EvoAgent 是配置演化补充 | 每-agent 独立保存经验证的成功/失败经验；未来任务检索并应用，比较有/无记忆 |
| 独立沙箱和私有文件系统 | 这些协作论文不能直接提供合规证明 | 必须另行实现执行隔离、路径权限和显式产物移交并实测 |
| 效率 | Magentic-One 的预算和停滞处理；Evolving Orchestration 的动态路由 | 简单任务可以少调用 agent，复杂任务按依赖并行；记录全部模型/工具耗时 |

**边界说明**：统一使用 DeepSeek/HKGAI 与角色异构并不矛盾，异构性可来自不同角色、工具、权限和私有记忆；是否允许同一供应商的多个模型仍以课程澄清为准。本文不把开源仓库的默认模型配置视为课程许可，也不声称任何候选已在指定 API 上运行成功。

## 5. 来源核验与未完成工作

- 已核对上述论文的原始发表页面、摘要及关键机制；关键细节参考原论文方法节或官方文档，不以第三方文章作为技术证据。
- 已区分经典论文、现行仓库和不同代码分支；没有运行候选项目，没有记录虚构的完成率或延迟。
- `chatdev1.0` 与 `puppeteer` 的分支定位由官方 README / NeurIPS 论文明确提供；本次网页工具直接读取这两个分支页受限，未据此声称已完成源码级检查。OpenReview 页面触发浏览器验证，AutoGen 的 COLM 2024 身份另外由 Microsoft Research 官方发表信息确认。
- 工程选型仍需在官方 API 可用后，用相同任务、模型与预算做最小验证：工具调用、结构化响应、人工暂停恢复、上下文保存、隔离路径、限次重试。
- 本文文献清单针对课程要求筛选，属于有重点的初步调研，并非系统性综述或穷尽检索。
