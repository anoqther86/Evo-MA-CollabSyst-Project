# 早期调研与设计

FENG Fuzhao · ARIN 5202 · 2026 年 10 月 26 日至 11 月 12 日

这些笔记记录了团队选择协作框架、记忆方案和评测方法的过程。第一轮调研中的 Docker 方案和角色分工后来有过调整。

| 阅读顺序 | 文档 | 内容 |
| --- | --- | --- |
| 1 | [初期系统设计](../design/01_system_design_and_execution_plan.md) | 四个角色的分工、任务接口和验收计划 |
| 2 | [06_research_update_2026-11-09.md](06_research_update_2026-11-09.md) | 新论文、旧作补录、框架更新、源码可用性与对本项目的影响 |
| 3 | [01_requirements_and_scope.md](01_requirements_and_scope.md) | 课程逐条要求、验收证据与仍需教师确认的事项 |
| 4 | [02_collaboration_literature.md](02_collaboration_literature.md) | AutoGen、AgentVerse、Magentic-One、MetaGPT、ChatDev、CAMEL 等协作机制 |
| 5 | [03_memory_and_evaluation_literature.md](03_memory_and_evaluation_literature.md) | Reflexion、ExpeL、Voyager、A-MEM 等记忆机制及评测研究 |
| 6 | [04_open_source_frameworks.md](04_open_source_frameworks.md) | 第一轮框架比较与课程适配风险 |
| 7 | [05_preliminary_system_design.md](05_preliminary_system_design.md) | 2026-10-26 的早期设计快照，用于理解方案演进 |

## 研究对设计的影响

| 关注点 | 本轮吸收的内容 | 首版的具体处理 |
| --- | --- | --- |
| 自主协作 | MAC-Bench、Collaborative Intelligence、MA-Mesh | 明确依赖、接手/拒绝/反提议、阻塞处理、外部验收和有界重派 |
| 个体演化 | CoEvolve、EvolveMAS、MEMOIR | 每个 Agent 的经验独立存储，记录适用范围、证据、检索、应用、反例和版本 |
| 记忆误用 | Memory Trap | 记忆不能新增权限；私聊信息不能经经验摘要泄漏到群聊 |
| 执行可靠性 | LangGraph 版本更新、OpenSandbox 的执行能力 | 持久化中断、绑定具体动作的审批、私有执行环境；OpenSandbox 先保留为可替换后端 |
| 工程范围 | AG2、DeepSeek Harness 等新版本 | 借鉴机制，暂不同时引入多个编排框架，也不因为品牌或新版本直接更换架构 |

[11 月 9 日的调研更新](06_research_update_2026-11-09.md)列出了论文、源码和版本信息。各阶段的运行结果见[实验报告](../reports/)。
