# 开源项目与工程框架预研

> 版本说明（2026-11-12）：本文件恢复为中文，保留 2026-10-26 的预研快照。后续文献与版本变化见 [11 月调研更新](06_research_update_2026-11-09.md)；正式实施建议以 [系统设计与执行文档](../design/01_system_design_and_execution_plan.md) 为当前讨论稿。

- **整理署名**：FENG Fuzhao
- **课程项目**：ARIN 5202 — Evolutionary Multi-Agent Collaboration System

核验日期：2026-10-26。状态：官方文档/仓库桌面调研；没有安装、跑通、复现或对各框架做性能测试。本文的“建议”是课程约束下的工程判断，不是已验证性能结论。

## 1. 先给选型意见

优先考虑 **Python + LangGraph（编排与暂停恢复）+ 自有消息路由/任务账本 + 每 agent 独立 Docker worker + 每 agent 独立 JSONL/SQLite 记忆 + CLI**。这是一条待小规模技术验证的路线；团队还没有选型，因此不应把它表述为最终架构。

理由是本课程要求的核心不只是角色扮演，而是可检查的任务生命周期、跨 agent 委派、人类介入、独立文件系统和可重复评测。LangGraph 的持久化、动态中断及显式状态适合作为基础组件；私聊权限、工作区隔离和学习规则仍需团队实现。框架文档确认 checkpointer 管理线程状态，store 管理跨线程数据，不能把“持久化聊天记录”直接当成“从经验中演化”。[F1–F3]

若团队更看重尽快展示任务拆分与调度，**CAMEL Workforce** 是值得做第二个小样的备选：官方模块明确提供 task agent、coordinator、workers、失败处理、HumanToolkit、回调和可关闭共享记忆的选项。但这些功能不自动建立操作系统层面的每 agent 沙箱。[F7–F9]

## 2. 六个高度相关项目的比较

| 项目 | 直接可借鉴的能力 | 与课程要求的差距/风险 | DeepSeek/HKGAI 适配判断 | 许可证与状态 |
|---|---|---|---|---|
| **LangGraph** | 显式图状态、可组合节点/子图、checkpoint、`interrupt()` 暂停和恢复；便于实现动态任务表 | 不自动提供“人类与每个 agent 私聊”的权限系统；store namespace 不等于访问控制；需自行实现 agent-to-agent 委派工具、进程/容器隔离和任务成功判定 | 官方有 `ChatDeepSeek` 集成；HKGAI 协议未知，须等正式 API 文档后加 provider adapter | MIT；官方仓库与文档可访问，适合作为候选基础库 [F1–F4] |
| **AutoGen** | AgentChat、SelectorGroupChat、Swarm、UserProxyAgent、多种模型 client、Docker executor；概念与作业很贴近 | UserProxyAgent 的阻塞式输入不等于可持久暂停；一个 Docker executor 也不等于每个 agent 都有私有沙箱；历史版本示例差异大 | 文档支持 OpenAI-compatible endpoint，但明确未对这些端点全面测试；要用课程允许的实际服务端并实测工具调用 | 代码 MIT，文档 CC BY 4.0；本次官方 README 顶部显示已归档且不再维护，下部仍残留 maintenance mode 文本；新工程不宜无审查沿用 [F5–F6] |
| **Microsoft Agent Framework** | 提供 group chat、handoff 等 workflow 形态，HITL 请求/响应、checkpoint；是 AutoGen 官方推荐的新项目方向 | 框架迁移有成本；群聊流程不会天然在任意位置等待自由文本，需要显式 request/response；私有记忆、容器边界与成功 evaluator 仍需自己定义 | 未在本轮验证 DeepSeek/HKGAI 的端到端接入；不能因为通用 client/示例存在就声称已兼容 | MIT；官方目前推荐的 Microsoft 多 agent 后继项目；保留为次级候选 [F10–F12] |
| **CAMEL** | Workforce 拆分/分配/执行/恢复；HumanToolkit；模块化 ChatAgent 记忆；DeepSeek provider | 角色或记忆对象独立不等于执行环境独立；需显式设置所有 coordinator/task/worker 的模型、各 agent 持久化和消息可见范围 | 官方 models 文档列出 DeepSeek；HKGAI 仍待适配。默认示例可能使用其它模型，不能直接运行后就视为课程合规 | Apache 2.0；官方仓库和当前文档可访问 [F7–F9] |
| **CrewAI** | `allow_delegation`、角色/任务抽象、Crews/Flows、事件；当前 memory 支持 scope | 默认共享 memory 要改为 agent 私有；记忆还可能默认调用 OpenAI embedding；当前文档已弃用内置 code-execution 参数，不能套旧教程认为 Docker 隔离已完成 | Chat provider 可配置，但必须审查 main/manager/planner/memory/embedding 全链路；DeepSeek 经第三方转发不自动符合“用学校发放 DeepSeek/HKGAI API” | MIT；当前官方文档有新旧示例混杂，必须锁依赖和核查实际 API [F13–F16] |
| **OpenHands Software Agent SDK** | 对代码编辑、命令执行、工具、会话、DockerWorkspace、事件和安全确认很有参考价值 | 默认也允许 local workspace；Docker 可选不是自动隔离。须为每个 agent 明确分配不同 workspace/container。完整产品超出最小课程 UI 的需求 | SDK 可配置模型，但本轮没有验证指定课程 endpoint 的工具调用与所有辅助模型路径 | MIT（这里特指 software-agent-sdk 仓库）；适合作为 execution-worker 参考，不必直接集成完整产品 [F17–F19] |

这里“官方仓库与文档可访问”不等于已经审计维护质量；正式选型应固定 release/commit 和依赖锁文件，并保存一次最小接入验证记录。所有框架的 Task Completion Rate 都需要课程项目自己的 evaluator；框架完成一次调用或没有异常，不代表用户目标已经完成。

## 3. 三个最容易误判的工程点

### 3.1 独立目录、独立 conversation 和真正沙箱不是同一件事

本课程可采用的最小实现是：每 Agent 使用独立容器及私有卷，或等价的操作系统隔离机制，并具有独立记忆目录；普通独立进程仅是运行单元，不能单独算沙箱。不挂载宿主根目录、别的 Agent 的卷或 Docker socket。代码执行设资源/时间/输出上限。共享产物通过明确的消息与 artifact export/import 工具复制，记录谁分享给谁，不让 Agents 直接读彼此工作区。统一 orchestrator 可维护元数据，但模型不能任意指定另一个 Agent 的私有路径。

AutoGen 的 executor 暴露 `container_name`、`work_dir`、`bind_dir` 等选项，OpenHands 暴露 DockerWorkspace；这证明可以构造边界，不证明用户任意初始化这些类后就满足 per-agent isolation。[F6, F18]

### 3.2 OpenAI-compatible 是协议，不是实际服务商

DeepSeek 官方文档明确支持兼容 API 协议。[F20] 因而客户端代码导入某个兼容 SDK 与实际向 OpenAI 服务发请求不是同一回事。课程系统必须显式固定允许的 base URL、模型、密钥与 provider；杜绝 silent fallback 到禁止的服务。若教师连 SDK 包名也有限制，则可用 HTTP client 直接调用课程 API，避免解释分歧。

尤其要检查框架内部的 coordinator、planner、反思/压缩器、judge、embedding 是否继承了同样的配置。CrewAI 当前 Memory 文档写明默认 OpenAI embedding；更换聊天模型不会自动消除这一调用。[F15] 初版可先用每 agent 的 JSONL/SQLite + 关键词/BM25 检索，完全避免额外 embedding API。是否允许本地 embedding 模型应留作教师规则确认项。

HKGAI 的学校专用 endpoint、认证、tool schema、流式格式、并发配额均未由题目给出，不把它预设成 OpenAI-compatible；通过统一 provider adapter 隔离这些差异。

### 3.3 有 HITL 工具，不代表关键动作必定暂停

自然语言提示“必要时询问人类”可用于模糊需求澄清，但关键动作必须经过工具层的审批状态校验。建议将 push、删除重要文件、外部写入等动作先生成可审查的操作对象，再等待批准，恢复时校验对象内容和目标仍一致。把审批 ID 与真实待执行动作绑定，避免恢复后执行变化过的内容。LangGraph 的 checkpoint+interrupt 或 MAF 的 request/response 都能承载这一机制，策略本身由团队实现。[F2, F11]

## 4. 建议进行的最小技术验证（尚未执行）

1. **Provider 验证**：只使用教师允许的 DeepSeek/HKGAI 端点，跑普通文本、结构化输出、一次 tool call、一次 API 错误/超时；记录实际 provider，不记录密钥。
2. **协作验证**：Researcher 给 Coder 派子任务；Coder 可向 Researcher 追问；Reviewer 用独立规则验收；能将任务失败返回上游后重新分配一次。
3. **人类与隐私验证**：CLI 支持私聊/群聊；人类私聊某 agent 的内容不会自动广播到组；关键动作暂停、批准/拒绝、退出后恢复均有 trace。
4. **隔离验证**：agent A 的读文件/命令尝试无法访问 B 的私有 marker；越界路径和 symlink 都纳入检查；只有显式发布的 artifact 能转交。
5. **记忆验证**：每 agent 写入自己的成功/失败经验，下一项同类但不同实例的任务能检索该经验；经验带来源、适用条件和版本，禁止把测试答案直接写成通用经验。
6. **评测验证**：每个 run 固定 task ID、开始/结束时间、子任务 DAG、终止原因和 evaluator 结果；同时记录 wall-clock、human-wait、API/tool time，避免把等待人类时间悄悄剔除。

这六项是后续小样的验收建议，不是课程新增硬性标准，也不是已经通过的测试。低成本起步应先用 3–4 个 agent，有限委派深度和有限重试，再看实际任务是否需要扩展。

## 5. 官方来源

- [F1] LangGraph 仓库及 MIT 许可证：https://github.com/langchain-ai/langgraph
- [F2] LangGraph Interrupts：https://docs.langchain.com/oss/python/langgraph/interrupts
- [F3] LangGraph Persistence：https://docs.langchain.com/oss/python/langgraph/persistence
- [F4] ChatDeepSeek：https://docs.langchain.com/oss/python/integrations/chat/deepseek
- [F5] AutoGen 仓库、状态与许可证：https://github.com/microsoft/autogen
- [F6] AutoGen 官方补充：模型 https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/models.html ；HITL https://microsoft.github.io/autogen/stable/user-guide/agentchat-user-guide/tutorial/human-in-the-loop.html ；Docker executor https://microsoft.github.io/autogen/stable/reference/python/autogen_ext.code_executors.docker.html
- [F7] CAMEL 仓库与 Apache-2.0：https://github.com/camel-ai/camel
- [F8] CAMEL Workforce：https://docs.camel-ai.org/key_modules/workforce
- [F9] CAMEL Models / Memory：https://docs.camel-ai.org/key_modules/models ；https://docs.camel-ai.org/key_modules/memory
- [F10] Microsoft Agent Framework 仓库与 MIT：https://github.com/microsoft/agent-framework
- [F11] Microsoft Agent Framework HITL：https://learn.microsoft.com/en-us/agent-framework/workflows/human-in-the-loop
- [F12] Microsoft Agent Framework Checkpoints：https://learn.microsoft.com/agent-framework/workflows/checkpoints
- [F13] CrewAI 仓库与 MIT：https://github.com/crewAIInc/crewAI
- [F14] CrewAI Agents（包含 delegation 及 code-execution 弃用说明）：https://docs.crewai.com/en/concepts/agents
- [F15] CrewAI Memory（包含 scopes 和默认 embedding）：https://docs.crewai.com/en/concepts/memory
- [F16] CrewAI LLMs：https://docs.crewai.com/en/concepts/llms
- [F17] OpenHands Software Agent SDK 与 MIT：https://github.com/OpenHands/software-agent-sdk
- [F18] OpenHands Docker Sandbox：https://docs.openhands.dev/sdk/guides/agent-server/docker-sandbox
- [F19] OpenHands SDK 原论文，Wang et al., 2025，*The OpenHands Software Agent SDK: A Composable and Extensible Foundation for Production Agents*：https://arxiv.org/abs/2511.03690
- [F20] DeepSeek 官方 API 起步文档：https://api-docs.deepseek.com/

原网页在核验后可能继续变化。没有据文档措辞推断任何框架能直接通过本课程的封闭测试集；本文仅给候选组件和待验证差距。
