# 记忆、经验演化与评测文献调研

> 版本说明（2026-11-12）：本文件恢复为中文，保留 2026-10-26 的预研快照。后续文献与版本变化见 [11 月调研更新](06_research_update_2026-11-09.md)；正式实施建议以 [系统设计与执行文档](../design/01_system_design_and_execution_plan.md) 为当前讨论稿。

- **整理署名**：FENG Fuzhao
- **课程项目**：ARIN 5202 — Evolutionary Multi-Agent Collaboration System

- 调研日期：2026-10-26
- 范围：ARIN 5202 Evolutionary Multi-Agent Collaboration System 的独立 Agent 记忆、从经验改进、自动评测。
- 定位：文献与官方项目预研；没有安装或复现下述系统，没有取得本课程实验结果。下面“建议”是面向课程的工程判断，不是原论文已经验证的结论。

## 1. 优先级与课程约束

优先阅读 **Reflexion → ExpeL → MultiAgentBench/MARBLE → τ-bench**。前两项给出无需更新 LLM 权重的反馈学习与跨任务经验复用机制；后两项帮助定义可验证的任务完成和协作过程评价。Voyager、Generative Agents 和 A-MEM 适合提供设计备选，不建议第一阶段完整移植。

课程对所有 LLM 只允许 DeepSeek/HKGAI 的要求，也应覆盖反思、计划生成、总结、LLM judge 和模拟用户。开源项目的原始论文用过 GPT/Claude，不代表其想法不能借鉴；但不能直接运行仍默认调用这些 API 的示例配置。模型替换后的工具调用、结构化输出、停止条件与效果都需重新测试。最小记忆检索可先用关键词/全文检索；引入额外 embedding 服务前确认其是否符合课程口径。

## 2. 核心文献与官方项目

### M1. Reflexion: Language Agents with Verbal Reinforcement Learning

- **作者/年份**：Noah Shinn et al.；2023，NeurIPS 2023。
- **原论文**：https://arxiv.org/abs/2303.11366
- **会议来源**：https://papers.nips.cc/paper_files/paper/2023/hash/1b44b878bb782e6954cd888628510e90-Abstract-Conference.html
- **官方代码**：https://github.com/noahshinn/reflexion
- **经核验机制**：从任务反馈生成语言反思，并存入 episodic memory，供后续尝试使用；不通过更新模型权重完成学习。
- **课程借鉴**：每个 Agent 在代码测试失败、搜索证据不足、工具参数错误后，记录“错误—外部反馈—下次行动规则”；下次执行相关任务时检索这些记录。
- **适用边界**：同一道题多试几次属于任务内修正，不足以证明对未来新任务的改进。课程的 evolution 还应包含跨任务保留和迁移。反思文本本身可能错误，应与真实工具返回、测试结果绑定；不能把 Agent 自称“成功”当作验证。

### M2. ExpeL: LLM Agents Are Experiential Learners

- **作者/年份**：Andrew Zhao et al.；arXiv 2023，AAAI 2024。
- **原论文**：https://arxiv.org/abs/2308.10144
- **会议来源**：https://ojs.aaai.org/index.php/AAAI/article/view/29936
- **官方代码**：https://github.com/LeapLabTHU/ExpeL
- **经核验机制**：从训练任务的成功与失败经验抽取自然语言知识，推理时检索总结及成功案例；论文包含跨任务经验学习，经验总结支持添加、修改、提高/降低权重等操作。
- **课程借鉴**：将各 Agent 的任务日志转成有适用条件的经验，例如“调用 X 工具前先检查字段 Y”；保留证据任务、版本与成功/失败计数。可以把原始日志与可检索经验分开，避免每轮拼接全部历史。
- **适用边界**：这是独立 Agent 的学习机制参考，不自动解决多人群聊、任务协商与执行沙箱。官方 quick start 明确使用 OpenAI API 与 GPT 模型配置，不能原样用于本课程。经验应来自开发任务和允许保留的运行反馈，不应从封闭测试答案抽取。

### M3. Voyager: An Open-Ended Embodied Agent with Large Language Models

- **作者/年份**：Guanzhi Wang et al.；2023。
- **原论文**：https://arxiv.org/abs/2305.16291
- **项目页**：https://voyager.minedojo.org/
- **官方代码**：https://github.com/MineDojo/Voyager
- **经核验机制**：自动课程、可执行代码技能库、结合环境反馈/执行错误/自验证的迭代改进；原始场景为 Minecraft，使用 GPT-4 黑盒调用。
- **课程借鉴**：Coder Agent 可以将通过测试的文本处理脚本整理成可复用技能，附输入输出契约与测试记录；其他 Agent 通过显式任务委派请求该能力。
- **适用边界**：完整游戏环境与课程目标不匹配。论文中的可执行技能不能直接等同于安全技能；复用代码仍需进入该 Agent 的沙箱并受工具权限限制。第一阶段优先实现经验文本，技能库属于后续扩展。

### M4. Generative Agents: Interactive Simulacra of Human Behavior

- **作者/年份**：Joon Sung Park et al.；2023，ACM UIST 2023。
- **原论文**：https://arxiv.org/abs/2304.03442
- **会议 DOI**：https://doi.org/10.1145/3586183.3606763
- **官方代码**：https://github.com/joonspk-research/generative_agents
- **经核验机制**：保存自然语言经历，通过检索、反思与计划产生行为；以 25 个 Agent 的小镇模拟展示个体与群体互动。
- **课程借鉴**：各 Agent 分别维护自己的记忆流，并依据当前任务检索相关经历；将“记忆”和“当前聊天上下文”明确区分。
- **适用边界**：可信社会行为不是课程所需的工具任务成功率。其 simulated sandbox 不能当作 OS 级的每 Agent 执行隔离。官方项目还有游戏前端和 OpenAI 配置，不建议为本课程移植这些部分。

### M5. A-MEM: Agentic Memory for LLM Agents

- **作者/年份**：Wujiang Xu et al.；2025，NeurIPS 2025。
- **原论文**：https://arxiv.org/abs/2502.12110
- **会议来源**：https://proceedings.neurips.cc/paper_files/paper/2025/hash/19909c36f51abc4856b4560aff3d36d6-Abstract-Conference.html
- **论文给出的系统仓库**：https://github.com/agiresearch/A-mem
- **论文给出的实验仓库**：https://github.com/WujiangXu/AgenticMemory
- **经核验机制**：为记忆生成带上下文、关键词、标签等属性的笔记；建立关联；新记忆可触发已有记忆的上下文与属性更新。
- **课程借鉴**：若简单经验检索出现大量重复、过时或互相冲突的记录，再考虑结构化笔记、关联和版本更新。
- **适用边界**：记忆组织能力与任务完成改进需分别测量；更复杂的 memory 不自动更有效。官方系统示例配置为 OpenAI/Ollama 后端并使用本地 embedding，适配 DeepSeek/HKGAI 尚需实际验证。该系统不自动提供每 Agent 私有访问控制。

## 3. 评测论文与项目

### E1. MultiAgentBench: Evaluating the Collaboration and Competition of LLM agents

- **作者/年份**：Kunlun Zhu et al.；ACL 2025。
- **正式论文**：https://aclanthology.org/2025.acl-long.421/
- **当前官方代码**：https://github.com/ulab-uiuc/MARBLE
- **旧地址**：https://github.com/MultiagentBench/MARBLE （README 已提示迁移；不要把旧地址当作当前唯一入口。）
- **经核验机制**：同时评价任务完成与基于里程碑的协作/竞争质量，比较 star、chain、tree、graph 等拓扑及 group discussion、cognitive planning。
- **课程借鉴**：可直接参考“任务最终完成 + 关键中间结果 + 通信轨迹”的 harness 结构。对自主委派记录 parent_task_id、agent_id、依赖关系和验收证据，定位重复劳动、循环委派、遗失交接等问题。
- **适用边界**：论文某个研究场景中的 graph 优势不代表本课程所有任务都应使用 graph。当前官方 README 提到 shared memory 和通用 Docker 支持，但这些不能自动证明每个 Agent 私有文件系统与权限隔离。游戏/竞争任务也不是课程任务的替代品。需另行适配模型、评分器和任务环境。

### E2. AgentBench: Evaluating LLMs as Agents

- **作者/年份**：Xiao Liu et al.；arXiv 2023，ICLR 2024。
- **原论文**：https://arxiv.org/abs/2308.03688
- **会议来源**：https://proceedings.iclr.cc/paper_files/paper/2024/hash/e9df36b21ff4ee211a8b71ee8b7e9f57-Abstract-Conference.html
- **官方代码**：https://github.com/THUDM/AgentBench
- **经核验机制**：在 8 种交互环境评估 LLM Agent 的推理与决策，分析失败原因。官方仓库于 2025-10-10 说明主线已变成基于 AgentRL 的 function-calling 版本，并提供旧版 v0.1/v0.2 入口。
- **课程借鉴**：参考环境与 Agent 解耦、每任务运行、终止状态、错误分类及 OS/code 工具环境的组织。
- **适用边界**：它主要评估 Agent 能力，不直接覆盖课程全部多 Agent 群聊与演化要求。引用原论文的实验不等于运行当前主分支同一版本；采用时必须固定 commit/tag，挑选符合文本与环境要求的任务。课程不要求因此引入 RL 训练。

### E3. τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains

- **作者/年份**：Shunyu Yao et al.；arXiv 2024，ICLR 2025。
- **原论文**：https://arxiv.org/abs/2406.12045
- **会议来源**：https://proceedings.iclr.cc/paper_files/paper/2025/hash/1b126cc38b8638e07bef37e7b2bb72bf-Abstract-Conference.html
- **原版官方代码**：https://github.com/sierra-research/tau-bench
- **经核验机制**：模拟用户与工具 Agent 的动态多轮交流，在领域规则下使用工具，通过最终数据库状态与目标状态比较验证任务；用 pass^k 考察多次运行的可靠性。
- **课程借鉴**：HITL 不只测“是否问了问题”，还应测澄清之后是否正确恢复、是否遵守授权、最终状态是否满足目标。测试期间可用固定脚本化用户回答消除随机性；若使用 LLM 模拟用户，也须使用允许的模型并固定配置。
- **适用边界**：主要是用户—工具 Agent，而非完整多 Agent 平台；固定零售/航空规则不能替代最终未知任务。原版 README 现已指向后续版本，但本条分析的是原始 τ-bench 论文与原版仓库，不混用新版本分数。pass^k 的“k 次都成功”不能和 pass@k 的“至少一次成功”混写。

### E4. GAIA: a benchmark for General AI Assistants

- **作者/年份**：Grégoire Mialon et al.；arXiv 2023，ICLR 2024。
- **原论文**：https://arxiv.org/abs/2311.12983
- **会议来源**：https://proceedings.iclr.cc/paper_files/paper/2024/hash/25ae35b5b1738d80f1f03a8713e405ec-Abstract-Conference.html
- **官方数据**：https://huggingface.co/datasets/gaia-benchmark/GAIA
- **经核验机制**：真实问题涉及推理、浏览、工具使用和多模态处理；数据分为公开答案部分与保留答案部分。
- **课程借鉴**：参考“多步搜索 → 汇总证据 → 程序计算 → 简洁答案”的一般任务风格。
- **适用边界**：有图像、音频和文档附件，不能原封不动视为只允许 md/txt 的课程评测集。数据访问有 gating 条件，官方要求避免污染与可抓取形式再分发；本次没有下载或复制数据。若未来使用许可范围内的纯文本子集，须公布筛选规则并明确其不代表 GAIA 全集成绩。优先借鉴任务类型，自建开发题。

## 4. 面向课程的最小记忆设计建议

下面是工程预研，不是已经决定或实现的项目方案。

1. **每个 Agent 自己持有日志和记忆**：原始执行轨迹追加保存；派生经验包含经验编号、适用条件、建议行动、来源任务、工具验证结果、版本和状态。文件存入该 Agent 的独立挂载目录。内存 namespace 不等同于访问隔离。
2. **通信只经显式消息**：Agent A 不能直接读取 B 的私有记忆目录。B 需要分享时发送必要结果或经过批准的摘要，A 保存其实际收到的内容。群聊日志只对参与者开放，私聊有独立参与者范围。
3. **先证据、后总结**：在可自动验证的成功/失败后抽取候选经验；保留反例和旧版本。避免把未经验证的反思写成权威规则，避免一次偶然成功使错误流程永久生效。
4. **先简单、后复杂**：第一版使用结构化文本日志、关键词检索、少量经验上下文和记录过期/禁用状态即可。是否用 A-MEM 风格图关联应由开发集失败分析决定。
5. **把演化展示为可追踪变化**：展示某条经验从哪个任务产生、被哪个未来任务检索、改变了哪一步行动、之后是否通过验证。只展示“memory 文件越来越大”不能支持性能改进。

## 5. 冷启动、冻结记忆、在线学习评测建议

### 5.1 建立可解释的对照

| 模式 | 初始记忆 | 测试中写入 | 回答的问题 |
| --- | --- | --- | --- |
| Cold | 空 | 仅保存审计日志，不供后续任务检索 | 不依赖历史的基础能力 |
| Frozen | 只由开发集构建的同一快照 | 禁止更新可检索经验 | 开发经验能否迁移到新任务 |
| Online | 从同一开发快照开始 | 仅按事先规定保留允许的运行反馈 | 顺序执行时经验积累的收益与代价 |

比较记忆机制时保持模型、工具、Agent 数、每任务预算、重试上限和任务顺序一致。若预算允许，另加“同样历史、只检索原始日志”的对照，判断结构化反思是否比直接复用日志更有效。任务顺序对在线模式有影响，需使用预先固定的多个排列；每个排列重置同一初始快照。

Frozen 与 Online 都不能把测试标准答案、隐藏 evaluator 内部状态或别的实验条件产生的测试轨迹读进来。评测器与 Agent 工作区分离。除非教师明确允许，不应把官方封闭测试集当训练/提示优化集。Online 模式是否允许跨测试题记忆，需以课程最终评测规则为准；未确认时保留 Frozen 作为主结果，把在线学习在自建开发序列上演示。

冻结范围也包括文件工具能读取的原始轨迹、旧工作区和会话缓存：Cold/Frozen 每题重置任务级可读状态，仅挂载该条件的初始记忆快照。新产生的测试记录由独立审计区保存，或仅供当前题读取，不能让后续题通过 Python/文件工具绕过冻结规则；条件、重复和排列各自隔离。任务内反馈与有界重试仍允许。

### 5.2 必报指标与口径

- **顶层 Task Completion Rate**：通过外部验收且未发生致命失败的任务数 / 分配的全部任务数。超时、崩溃、一直等待澄清的任务不得悄悄从分母删除。
- **Subtask Completion Rate**：建议按“验收成功的逻辑子任务数 / 全部正式委派的逻辑子任务数”统计，重试不新增 subtask_id；正式委派后的取消、替代、阻塞、超时分别报告并保留在总分母，没有子任务时记 N/A。同时记录分解版本和依赖关系。Agent 自行把任务拆得更细会改变分母，因此跨系统比较优先使用预先定义的验收里程碑；运行时子任务比例作为诊断指标。最终官方口径发布后按其要求调整。
- **Execution Time**：从接到任务到最终产物完成的端到端墙钟时间。按课程要求保留包含人工等待的总时间；另报模型/工具运行时间和 HITL 等待时间，以解释差异。失败和超时耗时也应保留。
- **辅助指标**：工具失败率、重复/循环委派、澄清次数、LLM 调用数与 token、memory 检索/写入数量、每类失败占比。辅助指标用于解释，不替代课程的完成率和总耗时。

`no crash` 只是可靠性条件，不能把“程序正常结束但答案或文件错误”算任务完成。自动评测优先检查可观察状态：目标文件是否存在且内容满足规则、生成代码是否通过保留测试、Git 工作区是否符合期望、答案是否符合标注规则；开放式文案另行设置可复查 rubric。

### 5.3 值得先做的开发任务类型

- 指定多个来源检索，产出带 URL 的 Markdown 简报，检查必需字段与来源。
- 依据文本需求生成 Python 脚本，另一个 Agent 编写/运行测试，返回修复记录。
- 需要澄清缺失参数的任务，验证提问对象、暂停、恢复和拒绝后的处理。
- 任务依赖链与部分并行任务，验证子任务交接、冲突处理、超时和重规划。
- 连续的新任务共享某种可泛化错误模式，比较有无过去经验时的成功率与时间。
- 跨 Agent 越权文件访问负例，确认显式共享以外的私有数据不能读取。

## 6. 本轮核验边界

已查阅上述原论文摘要/部分方法全文、正式会议页面以及官方 README；没有声称完成全文逐字阅读、依赖兼容测试或性能复现。仓库可能继续更新，应在实际依赖引入时固定 commit/tag 并检查许可、所需模型端点和运行资源。论文报告的成绩不直接迁移到 DeepSeek/HKGAI，也不代表本课程未公开测试集上的表现。
