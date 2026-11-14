# 文献调研、项目预研与实施文档导航

- **课程**：ARIN 5202 — Machine Learning for Natural Language Processing
- **项目**：Evolutionary Multi-Agent Collaboration System
- **整理署名**：FENG Fuzhao
- **初次调研**：2026-10-26；本次文档整理：2026-11-12
- **当前阶段**：已进入 FENG 的 A0–A6 mock 骨架实施；本目录保留历史调研，不代表完整课程系统已经完成。

## 1. 摘要与阅读顺序

本目录保留第一轮文献与工程预研，并补入截至 **2026-11-09** 的研究更新。进入开发阶段后，建议先看 [系统设计与执行文档](../design/01_system_design_and_execution_plan.md) 的第一节摘要，再由三位成员分别阅读自己负责模块的详细设计。

现行实施依据为 [详细开发指南](../design/02_development_guide_for_codex.md)：Python 3.11、LangGraph 有界单步、权威 `state.json`、JSONL 私有记忆与 CLI；真实隔离优先验证学校允许的 Apptainer 路线，尚不能声称已通过。固定四角色；FENG 管框架/Coordinator，B 管 Researcher/Reviewer/记忆/评测，C 管 Coder/沙箱/产物/Git。下列历史材料中的 Docker、旧 A/B/C 模块编号和三组记忆对照不覆盖现行方案；当前主比较只安排无记忆与冻结经验两组。

截至本次提交，仓库中的这些文件属于调研与设计成果，**不代表系统已经实现、框架已经跑通或课程 Test Set 已经完成测试**。

| 阅读顺序 | 文档 | 内容 |
| --- | --- | --- |
| 1 | [系统设计与执行文档](../design/01_system_design_and_execution_plan.md) | 摘要与目录、架构、协议、沙箱、记忆、HITL、评测、三人分工、里程碑及会议决策清单 |
| 2 | [06_research_update_2026-11-09.md](06_research_update_2026-11-09.md) | 新论文、旧作补录、框架更新、源码可用性与对本项目的影响 |
| 3 | [01_requirements_and_scope.md](01_requirements_and_scope.md) | 课程逐条要求、验收证据与仍需教师确认的事项 |
| 4 | [02_collaboration_literature.md](02_collaboration_literature.md) | AutoGen、AgentVerse、Magentic-One、MetaGPT、ChatDev、CAMEL 等协作机制 |
| 5 | [03_memory_and_evaluation_literature.md](03_memory_and_evaluation_literature.md) | Reflexion、ExpeL、Voyager、A-MEM 等记忆机制及评测研究 |
| 6 | [04_open_source_frameworks.md](04_open_source_frameworks.md) | 第一轮框架比较与课程适配风险 |
| 7 | [05_preliminary_system_design.md](05_preliminary_system_design.md) | 2026-10-26 的早期设计快照，用于理解方案演进 |

## 2. 开发阶段的语言约定

根据小组 2026-11-12 的调整，**项目开发过程中的文档使用中文**，包括设计、调研、实验分析、会议记录和面向组员的说明。提交课程最终成果前，统一翻译并核对英文版。

- **Git commit message 继续使用英文**，沿用已有约定。
- 代码标识符、文件路径、协议字段、命令和论文正式名称保留英文；这不影响中文文档的阅读。
- 最终英文翻译作为独立交付阶段：术语统一、命令核验、链接检查、实现与报告一致性检查同时进行。
- 许可证和上游引用保留原文，不把法律文本翻译后替换原有许可证。

此次通过新增提交恢复中文并增加新内容，保留原始调研和英文翻译的提交记录，不重写协作历史。历史文件仍保留其原核验日期；新版建议不会被伪装成原先已作出的结论。

## 3. 本轮更新对实施方案的影响

| 关注点 | 本轮吸收的内容 | 首版的具体处理 |
| --- | --- | --- |
| 自主协作 | MAC-Bench、Collaborative Intelligence、MA-Mesh | 明确依赖、接手/拒绝/反提议、阻塞处理、外部验收和有界重派 |
| 个体演化 | CoEvolve、EvolveMAS、MEMOIR | 每个 Agent 的经验独立存储，记录适用范围、证据、检索、应用、反例和版本 |
| 记忆误用 | Memory Trap | 记忆不能新增权限；私聊信息不能经经验摘要泄漏到群聊 |
| 执行可靠性 | LangGraph 版本更新、OpenSandbox 的执行能力 | 持久化中断、绑定具体动作的审批、私有执行环境；OpenSandbox 先保留为可替换后端 |
| 工程范围 | AG2、DeepSeek Harness 等新版本 | 借鉴机制，暂不同时引入多个编排框架，也不因为品牌或新版本直接更换架构 |

论文与版本的准确日期、源码核验状态以及方法限制，见 [本轮更新](06_research_update_2026-11-09.md)。这些材料是设计依据，不构成本系统性能改善的实验结论。

## 4. 贡献记录与后续交付

本批文件署名 FENG Fuzhao，记录真实的文献整理与设计工作。后续三位成员都需要持续提交自己负责的实质性代码、相应测试和集成修复；调研、翻译和设计提交不能替代代码贡献。最终文档应保存真实 Git 历史截图，不补写或伪造过去的开发记录。

小组会议确认后，将主要决策记入会议记录，按 [执行计划](../design/01_system_design_and_execution_plan.md#execution) 建立任务并开展开发。正式日期、API 配额、课程测试集规则等未确定内容，继续明确标为待确认。

## 5. 来源与验证范围

第一轮五份专题文档保留 2026-10-26 的资料快照；新增更新的研究截止日为 2026-11-09，整理日期为 2026-11-12。实现设计中的官方组件文档另在设计文档末尾列出。引用优先使用原论文、作者仓库、官方发布记录与文档。

本次未进行课程 API 接入、容器运行测试、模型性能复现或正式测试集评测。进入实施后，应锁定依赖版本与镜像、核对许可证，并以真实运行结果更新文档。
