# 文献调研和项目预研

- **课程**：ARIN 5202 — Machine Learning for Natural Language Processing
- **项目**：Evolutionary Multi-Agent Collaboration System
- **整理署名**：FENG Fuzhao
- **调研日期**：2026-10-26（Asia/Shanghai）
- **阶段**：初期文献与工程可行性调研，供小组讨论；尚未确定最终方案。

## 本版做了什么

围绕课程明确要求，梳理多智能体通信与自主委派、人工介入、个体记忆与经验演化、独立执行环境、工具集成和自动评测。优先使用原论文、正式会议页面、作者官方仓库与框架官方文档，分别说明“文献中的机制”“课程可以借鉴的设计”“仍需自己实现的部分”。

本版是调研成果，不包含系统实现、框架安装测试或性能复现；没有课程 Test Set 的实验结果，也没有声称任何候选架构已经满足全部要求。所有实施步骤和数字上限均为待讨论建议，不是教师新增要求。

## 文档导航

| 文档 | 内容 | 建议读者 |
| --- | --- | --- |
| [01_requirements_and_scope.md](01_requirements_and_scope.md) | 逐条需求映射、验收证据、原说明中的待澄清事项 | 全组先读 |
| [02_collaboration_literature.md](02_collaboration_literature.md) | AutoGen、AgentVerse、Magentic-One、MetaGPT、ChatDev/2.0、CAMEL、EvoAgent、Evolving Orchestration | 协作与调度模块负责人 |
| [03_memory_and_evaluation_literature.md](03_memory_and_evaluation_literature.md) | Reflexion、ExpeL、Voyager、Generative Agents、A-MEM；MultiAgentBench、AgentBench、τ-bench、GAIA | 记忆与评测模块负责人 |
| [04_open_source_frameworks.md](04_open_source_frameworks.md) | LangGraph、AutoGen、Microsoft Agent Framework、CAMEL、CrewAI、OpenHands SDK 对比与兼容性风险 | 工程选型负责人 |
| [05_preliminary_system_design.md](05_preliminary_system_design.md) | 候选架构、私聊/群聊、相互委派、每 Agent 隔离、经验闭环、指标与分阶段开发计划 | 全组讨论与后续开发 |

## 当前建议

先验证一条较小的技术路线：**Python + LangGraph 编排 + 自有消息/任务协议 + 每 Agent 独立 Docker 环境与记忆 + CLI + 自动验收器**。CAMEL Workforce 可作为快速原型备选。该选择基于课程可检查性和工程范围作出，尚未通过相同任务下的框架对比实验；依据及限制见 [框架预研](04_open_source_frameworks.md)。

第一版的演化机制可借鉴 **Reflexion + ExpeL**：执行后根据真实反馈提炼有适用条件的经验，各 Agent 分别存储，未来新任务检索与复用。此阶段不需要更新模型权重；后续用无历史、开发集记忆冻结、允许条件下的在线学习对照验证是否改善完成率和耗时。原论文与适用边界见 [记忆与评测文献](03_memory_and_evaluation_literature.md)。

### 建议优先阅读的六项

| 优先读物 | 需要回答的问题 |
| --- | --- |
| AgentVerse | 怎样让 Agent 围绕当前任务协商、接受或调整角色？ |
| Magentic-One | 怎样维护任务计划、检测停滞并有限重规划？ |
| Reflexion | 怎样把执行反馈变成下次可用的经验？ |
| ExpeL | 怎样区分同题重试与跨新任务的经验迁移？ |
| MultiAgentBench / MARBLE | 怎样同时观察任务产物与协作过程？ |
| LangGraph 官方持久化与中断文档 | 怎样实现可恢复的运行状态与人工介入？ |

以上只是本项目的阅读顺序，不代表论文或框架之间的性能排名。

## 调研发现的几个关键区别

1. **持久化与学习分别验收**：保存聊天不等于经验改变了后续行动；要追踪经验来源、被检索的任务以及验证结果。
2. **容器隔离要覆盖每个 Agent**：只在一个共享容器中运行生成代码，仍不足以证明每个 Agent 都有私有执行环境和文件系统。
3. **成功要有外部证据**：进程未崩溃、Agent 说“完成”、所有子任务变成 done，都不能单独证明顶层目标达成。
4. **统一模型限制覆盖辅助调用**：planner、反思器、judge、用户模拟器和框架隐藏的模型调用都要检查；HKGAI 协议以课程实际发放的文档为准。
5. **论文与当前代码版本分开记录**：AutoGen 官方目前推荐新项目使用 Microsoft Agent Framework；ChatDev main 已转向 2.0；MARBLE 地址和 AgentBench 主线也有变化，详见对应文档。

## 后续开发记录

本批内容可作为一次真实的调研提交，提交说明按要求使用英文：`Literature review and preliminary project research`。它不能替代课程要求的每位成员在后续持续产生的实质性代码贡献。

建议后续按“可验收的小功能”持续提交，保留实际成员身份、测试证据和相关讨论；在最终文档中保存真实 Git 历史截图。当前并未预先填写成员贡献、测试成绩或历史截图。具体分阶段任务见 [预研设计](05_preliminary_system_design.md)。

## 来源与核验范围

论文与官方项目链接随各条文献附上，框架依据集中在框架文档末尾；访问日期统一为 2026-10-26。已进行原始资料核对与关键机制阅读，但不是穷尽式综述，也不声称所有论文均逐字精读。项目进入实施时仍需固定依赖版本、审查许可证和默认模型，并完成课程 API 的真实接入验证。
