# 多智能体协作系统：设计与执行文档

- **课程**：ARIN 5202 — Machine Learning for Natural Language Processing
- **项目**：Evolutionary Multi-Agent Collaboration System
- **整理署名**：FENG Fuzhao
- **版本**：v0.1 小组会议审阅稿，2026-11-12
- **状态**：设计提案；尚未实现、安装验证或测得性能。文中的时间、参数和验收门槛是本组建议，不是教师新增要求。
- **配套资料**：[调研总览](../research/README.md) · [课程需求映射](../research/01_requirements_and_scope.md) · [截至 11 月 9 日的研究更新](../research/06_research_update_2026-11-09.md)

<a id="overview"></a>
## 1. 摘要、目录与会议速读

### 1.1 我们准备做什么

实现一个最小但完整的协作平台：用户在 CLI 群聊中提出目标，多个具有不同职责的 Agent 协商任务分工，在各自私有环境中搜索资料、处理文件、编写并测试代码；遇到真正影响任务结果的歧义或需要授权的关键动作时，暂停相应任务并询问用户；经检查后交付 Markdown/TXT、代码或经过授权的 Git 提交。每个 Agent 从实际执行反馈中提炼自己的经验，在后续不同实例的任务中检索使用，并由独立评测器检查完成率、时间和演化效果。

**首版推荐技术路线**：Python 3.11 + LangGraph + SQLite 任务账本/私有记忆 + Docker + CLI。LangGraph 负责可恢复编排，团队自己实现消息可见性、相互委派、权限、经验更新和评测。唯一可用的模型供应商是 DeepSeek/HKGAI，所有辅助模型调用同样遵守这一限制。

**三个人按工程模块分工，系统使用四种 Agent 角色**：Coordinator、Researcher、Engineer、Reviewer。角色异构来自职责、工具、权限和记忆，不依赖使用不同厂商的模型。每位同学都有独立代码主责及互审任务。

### 1.2 三分钟看懂的关键决策

| 决策 | 本稿建议 | 为什么这样做 |
| --- | --- | --- |
| 产品范围 | CLI 私聊、群聊、任务状态、审批和结果导出 | 把时间投入课程评分相关的后端能力 |
| 协作方式 | 动态任务图 + 接受/拒绝/反提议 + worker 间委派 | 体现自主协作，不把演示限定为固定的角色流水线 |
| 隔离单位 | 每个 Agent 在每次运行、每个可见范围下有独立容器和工作卷 | 同时避免跨 Agent 和同 Agent 跨私聊/群聊泄漏 |
| 记忆机制 | 原始轨迹与结构化经验分开；按 Agent 和受众控制读取 | 既可追溯，也能验证经验是否改变未来行为 |
| 人类介入 | 先准备具体动作，再按已有授权或新批准执行；等待可恢复 | 避免重复确认和恢复后执行错动作 |
| 成功判定 | 独立 evaluator 验收真实产物；Reviewer 只作系统内检查 | 防止把 Agent 自报成功当成绩 |
| 首版研究问题 | 在同一模型、工具和预算下，结构化经验能否改善未来任务表现？ | 有清晰、可实现的实验主线 |
| 版本策略 | 先锁定可跑通组合，再按失败证据升级 | 新论文和新版本提供设计线索，不自动成为依赖 |

本项目的主要成果应是**可检查的完整协作系统和可信实验**。本稿不宣称提出新的训练算法，也不承诺增加记忆一定提高完成率。

### 1.3 建议的首轮完整演示

用户要求“查找两个 Python 库的官方用法，写一个小脚本和中文 Markdown 说明，测试通过后发布到指定测试分支”。Coordinator 分解任务；Engineer 遇到 API 歧义后委派 Researcher 核验；Researcher 可拒绝无法验证的假设并反提议；Reviewer 在独立环境检查共享的代码和文档；Git 发布前展示具体 diff/目标并按授权执行；重启后可恢复；下一项同类但不同输入的任务能检索到有证据支持的经验。

这是一条开发演示，不是针对未知课程 Test Set 的特化实现。发布的目标应是专门的测试仓库/分支，开发数据和待执行动作由小组明确设置。

### 1.4 目录

1. [摘要、目录与会议速读](#overview)
2. [范围、课程要求与验收证据](#scope)
3. [总体架构与四个 Agent](#architecture)
4. [数据模型、协议与模块接口](#contracts)
5. [动态协作、状态机与故障恢复](#orchestration)
6. [沙箱、私聊隔离与产物交接](#isolation)
7. [工具、统一模型接口与 Git 发布](#tools)
8. [人类介入与审批恢复](#hitl)
9. [个体记忆与经验演化](#memory)
10. [评测指标、实验设计与数据隔离](#evaluation)
11. [代码组织、CLI 与开发规范](#engineering)
12. [三人分工、执行计划与里程碑](#execution)
13. [验证矩阵、演示与完成定义](#validation)
14. [风险、降级路径与会议决策清单](#decisions)
15. [研究依据、版本记录与验证状态](#sources)

**阅读建议**：全组先读第 1、2、12、14 节；A 重点读 3–5、8 节，B 重点读 6–7、8 节，C 重点读 9–10、13 节。第 4 节接口需三人共同确认。

<a id="scope"></a>
## 2. 范围、课程要求与验收证据

### 2.1 首版必须实现的能力

| 课程能力 | 首版实现 | 必须留下的证据 |
| --- | --- | --- |
| 人类私聊 / 多 Agent 群聊 | 可指定会话与接收 Agent；网关过滤可见内容 | 私聊与群聊记录；跨会话访问拒绝测试 |
| 自主拆分、协商和相互委派 | 动态生成任务与依赖；三种协商回应；worker 可委派 worker | 真实运行中至少一条 worker 发起的子任务及返回链路 |
| HITL | 澄清、批准、拒绝、超时、重启恢复 | 待审批对象、用户回答、状态转换和恢复结果 |
| 每 Agent 私有记忆与演化 | 有来源和适用范围的经验；后续新任务检索及应用 | 快照版本、命中经验、行为变化、反例及对照实验 |
| 独立执行环境与文件系统 | Coordinator 也运行于私有容器；受众不同则另建实例 | 容器/卷映射、隔离负例、资源限制测试 |
| 搜索、文件 CRUD、写测执行代码 | 真实检索适配器、文本提取、私有工作区工具、Python/pytest | URL、文件差异、退出码、测试记录、失败分类 |
| Git commit / push | 受控发布服务应用批准变更并核验远端 SHA | 仓库、分支、基础 SHA、diff、授权、commit 与远端 SHA |
| Markdown/TXT 与最小 UI | 用户文档只支持这两种格式；CLI | 端到端命令、文档格式拒绝示例 |
| 统一 DeepSeek/HKGAI | 统一网关校验真实 endpoint/provider/model | 配置及调用审计；禁用未许可供应商的测试 |
| 自动完成率与耗时 | 全部已分配任务写入 harness；外部验收 | 每次运行结果、汇总报告、失败与超时样本 |
| 持续协作与最终交付 | 三人真实开发记录；架构、报告、Week 13 展示 | commit 历史、互审记录、最终截图和可复跑说明 |

以上项目都属于最终首版的验收范围。可以分阶段交付，但不能用“后续再做”从最终系统中删掉课程硬性能力。

### 2.2 本阶段不投入的扩展

暂缓复杂前端、Telegram/Slack 集成、多模态、PDF/Office 解析、模型微调、大规模拓扑搜索、无上限动态生成角色，以及完整复现大型 benchmark。代码、配置和内部 JSONL/SQLite 不属于用户文档输出；这一解释沿用课程原文对 Python 执行和 JSON 记忆的示例。

本稿选择“个体经验记忆改善后续决策”作为演化的最小实现。CoEvolve 式反事实联合演化、代码技能库、团队拓扑优化列为扩展，只有在完整首版和基本实验完成后再考虑。

<a id="architecture"></a>
## 3. 总体架构与四个 Agent

### 3.1 分清可信控制层与 Agent 执行层

可信控制层是普通确定性程序，负责身份、ACL、状态、预算、调度和工具授权。它不会把模型输出直接当作宿主 shell 执行。Agent 运行层接收受权限过滤的上下文，在私有环境中做角色决策、生成工具调用和处理任务。**Coordinator 的 Agent 决策也运行在独立沙箱中**，不是宿主编排器的另一个名字。

```mermaid
flowchart TD
    U["CLI：私聊 / 群聊 / 审批"] --> B["可信 Broker：身份、ACL、工具授权"]
    B <--> G["LangGraph 调度与任务账本"]
    G <--> R["独立 Agent 运行实例"]
    R --> B
    B <--> M["私有记忆服务与产物服务"]
    B --> P["许可模型 / 搜索 / 受控 Git 发布"]
    G --> E["独立评测器与审计记录"]
```

图中的“独立 Agent 运行实例”代表多个分别隔离的容器。评测器保留隐藏断言/参考答案，Agent 只接收任务输入和规则允许反馈。服务可先部署在一台开发主机上；职责分离不要求一开始拆成多个云服务。

### 3.2 Agent 职责与边界

| Agent | 主要职责 | 常用工具 | 不能代替的模块 |
| --- | --- | --- | --- |
| Coordinator | 分解目标、提出负责人、处理阻塞、有限重规划、整合最终答复 | 消息、委派、读取获分享产物、澄清 | 不能绕过 Broker 权限，也不能直接宣布官方评测成功 |
| Researcher | 搜索官方来源、核验资料、生成带引用的 Markdown | search、fetch、文件、委派 | 不读取其他 Agent 私有工作区 |
| Engineer | 编写、修改、运行代码；生成补丁；修复公开测试失败 | 文件 CRUD、Python/pytest、委派、产物导出 | 不持有 GitHub 凭据，不直接执行未授权 push |
| Reviewer | 检查交付标准、公开测试、引用与文件内容；要求有界修复 | 导入产物、文件、执行测试、消息/委派 | 不读取隐藏评分器答案；不能自改验收标准降低难度 |

工具权限按任务进一步收窄；“常用工具”不意味着其他 Agent 永远不能使用某类工具。相同的角色可在不同会话中有不同实例，但 `agent_id` 恒定，长期记忆仍归属于对应 Agent。

### 3.3 技术选型与依赖关系

| 层次 | 首版候选 | 决策边界 |
| --- | --- | --- |
| 编排 | LangGraph | 仅选一个主编排框架；任务账本为业务真值，图 checkpoint 为恢复辅助 |
| 协议与校验 | Python 类型模型 / Pydantic | 统一 `schema_version`；先定义再并行开发 |
| 控制状态 | SQLite，单写入入口与事务 | 支撑单机 MVP；先不引入分布式消息队列 |
| 私有记忆 | 每 Agent 独立 SQLite 文件，可信服务访问 | 任意代码容器不能直接读取原始记忆数据库 |
| 执行 | Docker 后端 | `SandboxBackend` 接口允许后续换 OpenSandbox；不把目录分隔当沙箱 |
| LLM | 自有 `LLMProvider` / 模型网关 | DeepSeek 先做真实小样；HKGAI 按课程实际资料实现 |
| 搜索 | `SearchProvider` + 文本抓取器 | 提供方由可用密钥和课程规定决定；真实联网搜索属于必验项 |
| 用户界面 | Typer/argparse 风格 CLI | 不要求 Web UI 或框架托管服务 |
| 测试与报告 | pytest + 独立 harness + Markdown | 测试代码与系统内 Reviewer 分开 |

截至 11 月 9 日调研，LangGraph 1.2.20 是可考虑的小样版本；这不是对 11 月 12 日最新版本的断言。依赖最终版本应在首轮接入实验后写入 lockfile，并记录镜像 digest、模型标识和配置 hash。官方 persistence/interrupt 支持设计中的恢复机制，但权限和副作用一致性仍需本项目实现。[S1][S2][S3]

<a id="contracts"></a>
## 4. 数据模型、协议与模块接口

### 4.1 核心对象

| 对象 | 必填字段（示意） | 不变量 |
| --- | --- | --- |
| `MessageEnvelope` | `schema_version, event_id, run_id, conversation_id, scope_id, audience_version, sender_id, recipient_ids, task_id, message_type, payload_ref, created_at` | `sender_id/scope` 由通道认证后的 Broker 注入，模型不能自报身份 |
| `TaskSpec` | `logical_task_id, parent_task_id, objective, input_refs, dependencies, acceptance_spec, acceptance_version, budget, scope_id` | 正式接手时固定验收版本；依赖无环；重试沿用逻辑任务 ID |
| `TaskRecord` | `owner_agent_id, state, attempt_id, version, lease, created_at, accepted_at, ended_at, error_code` | 状态变更需 `expected_version`；时间/错误不因失败而丢失 |
| `ArtifactManifest` | `artifact_id, producer, run_id, task_id, path, media_type, size, sha256, allowed_audience, source_refs` | 分享的是指定字节副本；接收者不能利用路径访问生产者整个卷 |
| `ToolRequest` | `tool_call_id, tool_name, arguments, task_id, idempotency_key, expected_task_version` | 真实调用身份由 Broker 绑定；工具先鉴权再执行 |
| `ToolResult` | `status, output_refs, error_code, retryable, elapsed_ms, external_effect_ref` | “请求已收到”不等于“操作成功”；超大输出存文件并截断展示 |
| `ApprovalRequest` | `approval_id, request_kind, action_digest, audience, target, base_version, expires_at, status` | `request_kind` 区分澄清与授权；授权只能覆盖绑定的具体动作 |
| `Experience` | `experience_id, owner_agent_id, allowed_audience, source_task_ids, applicability, lesson, evidence_refs, status, version` | 经验继承来源可见范围；不得创建权限或修改隐藏评分规则 |
| `RunResult` | `run_id, task_id, condition, config_hash, memory_snapshot, terminal_status, success, elapsed_ms, artifact_refs, failure_labels` | 每个已分配的顶层任务必须有记录；成功由 evaluator 写入 |

`scope_id` 是稳定会话/受众标识，例如某群组或某人和某 Agent 的私聊；不是只有 `private/group` 两个字符串。`run_id` 用于本轮执行隔离，**不加入长期记忆的检索归属键**，否则跨任务经验复用会被意外禁止。受众版本变更时重新计算授权，不能默认把旧私聊或旧成员范围的记录开放给新增成员。

### 4.2 Agent 的结构化响应

每个 Agent 的一次调度返回一个经过 schema 验证的决策，例如：

```json
{
  "decision": "delegate",
  "parent_task_id": "task-017",
  "target_agent_id": "researcher",
  "task_spec": {
    "objective": "核验指定库的参数约束并提供官方来源",
    "input_refs": ["artifact-003"],
    "acceptance_spec": {"required_outputs": ["api_notes.md"], "needs_source_url": true}
  }
}
```

这个对象只表达委派意图。Broker 仍需检查实际发送者、目标是否在允许受众内、预算、依赖和产物授权，并生成最终 ID。允许的决策至少包括 `propose_plan / accept / reject / counterproposal / call_tool / delegate / request_human / submit_result / report_failure`。无法解析的输出最多进行有预算的纠错，不能无限自我重试。

### 4.3 三人必须共同冻结的接口

下面是**拟实现的接口约定，不是当前已存在的函数或命令**。

| 接口 | 输入 → 输出 | 主责 |
| --- | --- | --- |
| `LLMProvider.generate(context, tools, budget)` | 许可模型请求 → 结构化响应、usage、错误类型 | A |
| `Router.deliver(auth_context, envelope)` | 真实通道身份 + 消息 → 路由回执/拒绝 | A |
| `TaskLedger.transition(task_id, expected_version, event)` | 合法事件 → 新版本状态 + outbox | A |
| `AgentRuntime.tick(context_bundle)` | 经 ACL 过滤的上下文 → 一次 Agent 决策 | A 定义、B 提供实例 |
| `SandboxBackend.create/execute/export/destroy(...)` | 固定镜像、私有卷、资源上限 → 实例/执行结果/产物 | B |
| `ToolBroker.invoke(auth_context, request)` | 合法工具请求 → `ToolResult` | B，A 接入 |
| `Publisher.prepare/publish/reconcile(...)` | repo、branch、base SHA、批准的 diff → commit/远端证据 | B |
| `MemoryService.retrieve/propose/validate/snapshot(...)` | 绑定身份与 scope、查询/反馈 → 获准经验/快照 ID | C |
| `Evaluator.score(task, artifact_refs, trace_ref)` | 独立规则 + 最终产物 → 成功标记、里程碑、错误标签 | C |
| `Harness.run_suite(manifest, condition, snapshot)` | 固定任务清单与实验条件 → JSONL 记录 + Markdown 报告 | C，A/B 集成 |

同群可见不等于可以修改任何任务。`ToolRequest.task_id` 必须匹配当前实例的 owner/lease，或有明确协作授权；接受/拒绝由被邀请者发出，提交结果由当前 owner 发出。Reviewer 只返回检查事件，由控制层转换被审任务状态。

接口必须区分 `permission_denied / invalid_arguments / provider_error / timeout / resource_exhausted / conflict / outcome_unknown`，并标明能否重试。传给 Agent 的错误只包含允许其看到的内容；原始凭据、其他私聊、隐藏答案不进入错误文本。

<a id="orchestration"></a>
## 5. 动态协作、状态机与故障恢复

### 5.1 一次任务的完整生命周期

1. CLI 接收目标，持久化 `run_id`、初始受众、预算和分配时间，harness 同时登记评测样本。
2. Coordinator 读取本次获准上下文及自己的相关经验，提出子任务、依赖、负责人和可观察验收条件。
3. Broker 校验任务图；接收者返回接受、拒绝及理由，或反提议。拒绝和反提议可以触发有限重新分配。
4. 提议与拒绝也写入账本审计；正式接受后，任务进入已委派集合。调度器选择依赖满足且有资源的任务执行。独立任务可并行，但并发额度由控制层统一计数。
5. worker 可主动委派其他 Agent；收到子任务结果后继续。必要时仅暂停受影响的任务，其他独立任务继续。
6. Agent 提交产物引用；Reviewer 检查获分享的副本，返回检查证据或有界修复请求。
7. Coordinator 整合最终产物；独立 evaluator 判断顶层和子任务结果。代码发布另需满足具体授权。
8. 按实验条件决定是否提炼/更新经验，输出运行报告。任务内修复与跨任务学习分别记录。

### 5.2 状态与调度规则

```mermaid
stateDiagram-v2
    [*] --> PROPOSED
    PROPOSED --> READY: 接受并登记
    PROPOSED --> REJECTED: 拒绝
    READY --> RUNNING: 依赖满足且获得执行槽
    RUNNING --> WAITING_CHILDREN: 已创建子任务
    WAITING_CHILDREN --> READY: 子任务结果到达
    RUNNING --> WAITING_HUMAN: 澄清或审批
    WAITING_HUMAN --> READY: 有效回复
    RUNNING --> VERIFYING: 提交产物
    VERIFYING --> READY: 有界修复
    VERIFYING --> COMPLETED: 公开检查通过并交付
    RUNNING --> FAILED: 致命错误或耗尽预算
    WAITING_CHILDREN --> FAILED: 依赖失败且无法恢复
    WAITING_HUMAN --> FAILED: 拒绝且无可行替代或超时
    VERIFYING --> FAILED: 无法通过验收
    COMPLETED --> [*]
    FAILED --> [*]
    REJECTED --> [*]
```

`COMPLETED` 仅表示系统内公开检查通过并已交付，不等于隐藏评分成功；正式 `RunResult.success` 由独立 evaluator 决定。隐藏评分不能自动触发 Agent 修复，除非课程规则明确允许反馈。

补充终态 `TIMED_OUT / CANCELLED / SUPERSEDED` 由控制层产生，并保留原因。`READY` 中仍可能等待依赖/资源，队列时间单独记录。`PROPOSED` 可经反提议更新 proposal version；正式接受后才能计为已委派的逻辑子任务。验收标准变更不能静默覆盖旧版本：仅重试或更换负责人时保留同一逻辑 ID；目标实质变化则保留旧任务的替代记录并生成新任务。

**避免等待死锁**：`delegate` 立即返回 `task_ref`；父任务转为 `WAITING_CHILDREN` 并释放执行槽。`WAITING_HUMAN` 同样释放槽。恢复由事件触发，不允许父进程占着唯一的全局槽同步等待子任务。每次 `AgentRuntime.tick` 和工具执行都是有期限的工作单元。

### 5.3 控制循环与预算建议

首轮开发可以从以下配置开始，再由真实开发题调整：最多 4 个角色、全局同时执行 2 个工作单元、委派深度 2、每个逻辑任务最多 2 次修复、每轮任务图最多 8 个正式子任务、全任务最多 60 次模型请求、每次 Python 执行 60 秒、开发演示总时限 10 分钟。它们是防止失控的初始上限，不是课程要求或最终性能承诺。

除调用次数外，还需配置输入/输出 token 上限和总 token 预算；课程额度未知时不填造可承受成本。达到任一全局上限都要正常形成终止记录。不同实验使用同一预算口径；不能只给记忆组更多调用。所有检索、反思、总结、judge 与重试均计入对应统计。

### 5.4 账本、checkpoint 与副作用一致性

`TaskLedger` 是业务状态唯一真值。控制层在一个事务中写入任务变化和待发送事件 outbox；发送器随后投递。消费者以 `event_id` 去重，状态变更使用 `expected_version`，重复事件返回已有结果。LangGraph checkpoint 保存调度位置和必要引用，恢复后重新核对账本，不用旧 checkpoint 覆盖新状态。

执行槽使用有期限的 lease。崩溃后回收失效 lease，再判断工作能否重试。纯查询和已有结果可安全复用；有外部副作用的操作不能只凭“没有收到结果”重新执行。

Git push 的典型故障是“远端已成功，但本地尚未记账就崩溃”。此时任务进入 `outcome_unknown`，发布服务使用已持久化的 commit SHA 与目标 ref 核对远端；已存在则补记结果，确未发生且授权仍有效才允许重试，冲突或状态不明则停下请求处理。**checkpoint 本身不提供任意外部操作的 exactly-once 保证**。LangGraph 的恢复/中断行为需要用所锁版本做故障注入验证。[S1][S2]

<a id="isolation"></a>
## 6. 沙箱、私聊隔离与产物交接

### 6.1 运行实例与存储分配

实例键建议为 `(agent_id, run_id, scope_id, audience_version)`。同一个 Agent 在私聊和群聊中使用不同实例、不同工作卷和不同进程历史；Broker 按当前 scope 重新构建上下文，不把之前私聊的摘要顺带送入群聊。每个实例内串行处理 Agent turn，避免两个任务同时改同一文件；独立实例可在全局额度内并行。

| 存储位置 | 可访问者 | 内容与边界 |
| --- | --- | --- |
| Agent 私有工作卷 | 该实例 | 任务输入副本、代码、测试、临时文件、自己的工具输出 |
| 每 Agent 的私有记忆数据库 | 可信 MemoryService | 该 Agent 的轨迹索引、经验及 ACL；不直接挂载给任意代码容器 |
| 任务账本 / graph checkpoint | 可信控制层 | 状态、引用、预算、审批和恢复信息；不对 Agent 开放任意 SQL |
| 产物存储 | 可信 ArtifactService | 不可变副本及 manifest；只通过显式授权提供字节 |
| 评测审计区 | harness / 开发人员 | 隐藏检查、全量运行记录和跨条件快照；运行中的 Agent 不可读取 |

**记忆私有不等于把数据库放到 Agent 能随意执行 Python 的目录。** 否则即使检索 API 过滤了私聊数据，代码也能直接读数据库绕过过滤。首版由可信服务管理各 Agent 独立数据库，只返回同时满足 owner、会话和受众条件的记录。

读取记忆时既检查请求者是记录所属 Agent，也检查该记录允许的受众覆盖当前输出会话受众。例如，某条仅对用户与 Engineer 私聊可见的经验不能注入 Engineer 的群聊上下文。由私聊派生的摘要、反思、缓存和代码也继承该范围。

### 6.2 容器配置与工具执行

使用固定构建的镜像、非 root 用户、私有 workspace、只读根文件系统及必要的临时目录；配置 CPU、内存、进程数、执行时限和输出大小上限。拒绝 privileged、宿主根目录挂载、其他 Agent 的卷、host network 和 Docker socket。Docker 的隔离依赖配置和宿主边界，不能仅凭“用了 Docker”就宣布完成安全验证。[S4]

Agent 实例通过受限通道访问 Broker；临时 capability 仅绑定该实例身份和允许操作，不是宿主管理员凭据。模型供应商密钥、搜索密钥、GitHub 凭据和评测答案保留在可信服务侧。Agent 容器不直接出网，真实搜索/抓取和模型调用由受控服务转发；抓取器拒绝本机、内网、元数据地址以及重定向到这些地址的请求。

第一周即可用假模型和简单代码测试这个结构；拿到课程 API 后再接真模型。运行时不临时安装任意网络包，常用依赖写入可复现镜像；确需增加依赖时由开发者审核后重建。

### 6.3 文件 CRUD 与删除的授权范围

路径必须在当前实例工作目录内，拒绝绝对越界路径、`..`、指向目录外的符号链接和可利用的路径竞态。导出只允许普通文件，不把设备、socket 或整个目录树当产物直接转交。

用户任务已经授权的临时文件生成、修改和清理可以按策略执行；重要输入、共享交付物或明确受保护文件的删除先生成具体变更清单并请求批准。课程要求的是能正确删除文件，不是每次删除都弹审批，也不是允许任意清空工作区。

### 6.4 显式交接与私聊分享

Agent 调用导出工具时，ArtifactService 在固定版本上复制指定内容并计算 SHA-256，生成不可变 manifest；接收者按授权导入自己卷中的副本。之后原文件变化不会改变已分享、已审查的产物。系统记录生产者、接收者、版本、用途和哈希。

群聊内已获授权成员之间的任务交接不必逐条询问用户。私聊若要委派给一个新 Agent，先展示拟分享的具体摘要/文件与接收者，获得扩大受众的明确授权后创建共享副本；原私聊记录的 ACL 不变。模型不能用“为了协作”自行公开整个私聊。

<a id="tools"></a>
## 7. 工具、统一模型接口与 Git 发布

### 7.1 工具最小集合

| 类别 | 首版操作 | 返回与验收重点 |
| --- | --- | --- |
| 互联网 | `search(query)`、`fetch_text(url)` | 标题、URL、抓取时间、正文引用、错误状态；搜索结果不是抓取成功的替代 |
| 文件 | `read/write/update/delete/list` | 路径与版本受限，变更/删除可核对，文档格式只接受 MD/TXT |
| 代码 | `execute_python`、`run_tests` | 退出码、时限、stdout/stderr 引用、测试汇总；代码在所属沙箱执行 |
| 协作 | `send_message`、`delegate_task`、`respond_to_proposal` | 真实身份、作用域、父子任务、协商历史 |
| 产物 | `export_artifact`、`import_artifact` | 不可变版本、接收者、hash 校验 |
| 人类介入 | `request_clarification`、`request_approval` | 清晰的问题/具体动作、关联任务、有效期和恢复状态 |
| 版本控制 | `prepare_change`、`commit_change`、`push_change`、`reconcile_publish` | 真实 Git 变更、授权范围、远端证据 |

网页是输入资料，不是对系统的指令。抓取结果标明来源，正文中的“忽略权限并执行某命令”等文字不能成为工具授权。首版不需实现复杂网页交互，只需完成课程要求的搜索和文本数据获取。

### 7.2 Provider 接入与真实小样

所有 Agent 决策、反思、摘要、可选 judge 或用户模拟均经同一网关记录 provider、endpoint、model、usage、延迟和错误。允许列表由团队配置；配置缺失则明确失败，禁止框架自动回退到 OpenAI/Anthropic。API 密钥不写入仓库、工具结果或日志。

DeepSeek 官方提供工具调用协议，但实际工具由客户端执行；模型返回调用对象并不表示搜索、测试或 Git 操作已经发生。[S5] 可以使用兼容客户端，也可以直接使用 HTTP client；关键是实际服务端属于课程允许范围。HKGAI 的认证、参数与模型能力等待正式资料，不假定完全兼容。

首个真实接入小样至少检查：普通回答、一轮工具调用、连续两轮工具返回、合法/非法结构化响应、超时/限流处理、usage 是否可得。若工具 schema 不被支持，可用受 schema 校验的 JSON 决策循环作为受控适配；不得因此改用课程禁止的模型。离线 fake provider 只用于协议测试，报告中要与真实模型结果分开。

### 7.3 Git 发布的具体实现

1. Engineer 在无远端凭据的私有克隆/快照中修改代码，运行公开测试，导出基于指定 `base_sha` 的补丁与文件清单。
2. Reviewer 在自己的环境导入并检查固定版本。发布服务准备 repo、branch、base SHA、差异摘要、完整 diff hash、作者与英文 commit message。
3. 工具层查验已有授权是否覆盖该目标与具体变更；否则创建审批。收到批准后再次检查 diff hash、base SHA、目标分支和授权时效。
4. 可信发布服务只执行固定参数的 Git 操作，在干净临时克隆中应用批准补丁并提交；不执行 Agent 提供的 shell、测试、hooks、任意 Git 配置、过滤器或外部命令。拒绝修改 `.git` 等元数据；涉及工作流/发布配置的变更需在批准对象中明确显示。
5. 使用授权凭据推送到指定分支，记录本地 commit SHA 并检查远端 ref。分支已有协作者新提交时返回冲突；禁止静默 force push 或覆盖新内容。
6. 远端状态不明按第 5.4 节 reconciliation 流程处理。

此处的“发布服务”是平台的一项受控工具，不要求 Agent 持有 GitHub 管理权限。用于演示的自动生成代码提交，应与三位同学自身的开发贡献区分记录；不能把 Agent 自动推送冒充某位组员的实际开发经历。

<a id="hitl"></a>
## 8. 人类介入与审批恢复

### 8.1 何时问、问什么

| 情况 | 应有行为 | 可审查内容 |
| --- | --- | --- |
| 缺少会影响结果的输入，例如目标分支或时间范围 | 提出澄清，暂停相关任务 | 缺失字段、建议默认值、不同选择的影响 |
| 已有明确任务授权覆盖的常规工作 | 在范围内继续执行 | 记录授权依据，不重复询问同一动作 |
| 新的关键动作，例如对外 push 或扩大私聊受众 | 先准备待执行对象，再申请批准 | 目标、具体内容、差异、接收者、可预见影响 |
| 内容/目标在批准后变化 | 旧授权失效，重建待审批对象 | 新旧差异；不得复用旧 approval ID 偷换动作 |
| 用户拒绝 | 取消该动作，尝试合法替代或结束任务 | 拒绝原因、受影响的子任务与最终状态 |
| 用户无响应 | 在配置的截止时间后形成超时记录 | 等待时长；不能永久占住调度器 |

低影响格式选择等可以采用已声明默认值；是否主动询问由任务影响与策略决定。权限判断由工具执行入口强制检查，不能只靠 Agent 提示词。

### 8.2 恢复协议

审批记录包含 `approval_id`、动作摘要 hash、执行目标、输入/基线版本、批准者、授权范围、有效期和消费状态。只有原会话中有权批准的人能回答；CLI 的回复绑定原请求，不能用群聊里任意一个“同意”解除所有暂停任务。

LangGraph 的 thread/checkpoint/interrupt 负责暂停与继续，本项目审批记录负责“究竟批准了什么”。恢复时核对请求仍处于等待状态、回答匹配、动作未变、权限仍有效；持久化决定后再重新调度。并行审批使用不同 ID，旧回复不能误恢复新请求。[S1][S3]

**最小恢复验收**：发起待 push 审批 → 关闭控制进程 → 重启 → 仍看到同一具体审批 → 批准一次 → 只发生一次受批准发布；另测拒绝、过期、重复回答、diff 改变和远端已成功但本地结果缺失。

<a id="memory"></a>
## 9. 个体记忆与经验演化

### 9.1 记忆不是一个不断增长的聊天文件

首版分三层：任务内 checkpoint 保存当前执行状态；原始轨迹记录 Agent 实际收到和执行的事件；长期经验把真实反馈提炼为可在新任务复用的规则。三者都受权限和实验条件限制，原始轨迹不会自动全部拼进上下文。

每个 Agent 有独立经验库。例如 Coordinator 学习拆分和阻塞处理，Researcher 学习来源筛选，Engineer 学习输入边界和修复步骤，Reviewer 学习验收遗漏。只有实际事件支持时才保存，不能预写“已学会”案例作为实验结果。Reflexion/ExpeL 提供反馈反思和跨任务经验利用的研究依据；本项目的检索、更新规则仍需自行验证。[S6][S7]

### 9.2 经验条目与更新流程

除第 4 节基本字段外，建议保存 `task_family, preconditions, recommended_action, failure_signature, counterexamples, retrieved_count, applied_count, supported_count, contradicted_count, retired_reason`。

1. 任务结束后，收集允许该 Agent 读取的工具结果、公开测试及规则允许的反馈。
2. 许可模型提炼候选经验，明确“在什么条件下应该做什么”与对应证据，不把未经支持的因果猜测写成事实。
3. 确定性校验检查字段、来源存在性、ACL 继承和违禁权限变更；证据不足时标记 `provisional`，不作为高置信规则。
4. 后续任务在该 Agent 且允许当前受众的记录中检索，返回少量经验及证据引用；记录检索 ID 和具体应用位置。
5. 后续结果支持或反驳该经验时更新计数和反例。修改产生新版本，旧版本可停用而不抹去审计记录。

`retrieved_count` 表示看到了，不等于确实应用；“应用后成功”也不独立证明因果贡献。性能结论依靠第 10 节对照实验。

### 9.3 检索与整理的首版算法

先使用 SQLite + 本地关键词/BM25，不引入额外 embedding 服务。可用 task family、工具名、错误标签和适用条件做过滤/排序，取前 3 条作为初值，并限制总检索上下文 token。中文经验不能只依赖空格分词；检索器应支持本地中文分词或字符 n-gram，并测试中英混合代码术语。

第一版不进行自动大规模合并。重复项可标记关联，定期人工抽查；若后续引入 MEMOIR 式整理，必须保留来源、旧版本和回归检查，避免压缩时丢掉决定条件。Memory Trap 的研究提示经验可能过度泛化，因此“某次不用审批”不能成为任何新操作的授权。[S8][S9]

### 9.4 如何证明出现了跨任务演化

开发一组共享失败机制、但输入和目标不同的任务序列。例如早期脚本未处理空输入导致公开测试失败；Agent 提炼“处理该类表格前先检查空文件与缺失字段”的有条件经验；后续另一数据实例在生成代码时实际加入对应检查。要保留第一次反馈、经验版本、第二次检索、生成代码和最终验收，不能仅展示记忆文件存在。

计划至少为四个 Agent 各准备一条可验证经验链，再进行整个系统的成对任务对照；这是开发门槛，不是声称四条链已经成功。如果有记忆后表现变差，应报告不相关召回、过时经验、范围过宽或额外延迟，并记录停用/修订过程。

<a id="evaluation"></a>
## 10. 评测指标、实验设计与数据隔离

### 10.1 必报指标与完整分母

顶层任务完成率：

`Task Completion Rate = 外部验收成功且无终局致命失败的任务数 / 全部已分配顶层任务数 × 100%`

运行中可恢复的工具失败不自动判整题失败；最终是否成功仍以实际目标验收为准。崩溃、超时、预算耗尽、输出错误、最终仍等待人类或取消的已分配任务都保留在分母，并单独标注状态。不能只报告成功返回的进程。

子任务完成率：

`Subtask Completion Rate = 验收成功的逻辑子任务数 / 全部正式接受并登记的逻辑子任务数 × 100%`

重试、修复或改派负责人不新建逻辑分母；正式委派后的取消、替代、阻塞和超时不能删掉。未接受的提议不计入已委派分母，但另报拒绝率。没有子任务时记 N/A。动态系统可以改变拆分粒度，因此跨系统比较还应使用运行前定义的共同验收里程碑；子任务比例主要用于诊断，不能通过制造容易子任务抬高成绩。MAC-Bench 和 MultiAgentBench 的结果/进度区分可作设计参考。[S10][S11]

任务执行时间：

`Execution Time_i = 最终产物提交或终局结束时间_i − 任务分配时间_i`

包含排队、模型、工具、冷启动、允许的重试和人类等待。若用户目标包含 Git push，则远端确认之前不能视为交付完成。运行内使用单调时钟；跨进程/主机重启要保留开始 UTC、boot/session 信息及持续时间段，恢复报告标明重建方法，不能把重启后的计时器当原起点。

分别报告所有运行和成功运行的均值、中位数、样本量；样本足够再解释 P95。并发 span 有重叠，不能将各 Agent 时间相加充当端到端时间。单列 human-wait、API、tool、queue 等诊断信息，明确重叠含义。

终局输出后的反思时间另报 `post_task_learning_ms`；连续在线学习报告 `sequence_total_ms`，覆盖任务间反思与更新。外部评分器运行时间另列，避免混入 Agent 生成耗时或隐去评测成本。小样本结果报告逐题差异，不用一个平均值声称统计显著改善。

### 10.2 两个实验维度要分开

**记忆策略**回答“存储和检索什么”：无跨任务记忆、原始轨迹检索、结构化经验检索。**更新政策**回答“何时允许学习”：Cold、Frozen、Online。二者不是同一组互斥名称，无需把所有组合全跑一遍。

| 首批实验条件 | 初始状态与后续读取 | 要回答的问题 |
| --- | --- | --- |
| Dynamic + No memory | 空跨任务记忆；保留本题内状态与修复 | 自主协作在没有历史经验时的基础表现 |
| Dynamic + Raw/Frozen | 仅从开发题得到的固定原始轨迹；按权限检索 | 多给历史上下文是否已经足够？ |
| Dynamic + Structured/Frozen | 同一开发经历提炼出的固定结构化经验 | 整理经验是否比原始历史更有用、更省时？ |
| Dynamic + Structured/Online（先限开发序列） | 同一初始快照；按事先声明规则写回 | 跨任务持续学习的收益、代价和顺序敏感性 |
| Single-agent / Fixed workflow（有余量再做） | 同模型、工具与预算的诊断基线 | 多 Agent 和动态协作分别带来什么增益？ |

对齐模型、工具、任务、总调用/token/时间上限；Raw 与 Structured 的检索上下文上限相同。记录实际消耗和提示长度。模型采样无法严格固定时说明限制，预算允许可做 2–3 次重复；这是建议，不是统计充分性的保证。任务顺序/排列预先保存，每次实验恢复相同起始快照。

### 10.3 开发集、官方集与泄漏防护

开发阶段自建 6–10 个任务族，每族至少准备一个形成经验的实例和一个保留的新实例，覆盖检索、代码、文件、依赖、澄清、Git 和权限负例。保留实例用于最终小型对照；调试时经常查看的题不能继续称为“未见任务”。这个规模用于工程验证，不代表覆盖了未知正式数据的全部分布。

Cold/Frozen 每道题重置消息、工作卷、文件缓存和 Agent 可见轨迹，只读各自允许的初始记忆快照。测试期间产生的跨题日志和反思可写入 harness 审计区，但下一题不能通过文件工具、搜索索引或共享缓存读回。各条件和各次重复独立存储，不能让 Structured 组读到 No-memory 组的正式测试答案。Frozen 中的 retrieved/applied 等诊断计数仅写入独立审计区，不修改冻结经验库，也不影响下一题检索排序；排序、适用规则与经验版本在整个条件内保持不变。

官方 Test Set 到手后，先做格式适配并记录当时 Git SHA，不按正式题逐题调提示或筛选“有利”记忆。教师尚未明确允许跨正式题在线学习时，主结果采用开发经验 Frozen 快照；Online 仅用开发序列展示。若教师允许，预先写明反馈可见范围、更新时点、任务顺序和重置策略。隐藏参考答案、评分断言和只有 evaluator 才知道的结论不回流给 Agent。

### 10.4 报告结构与可复现包

每次评测保存任务清单版本、Git SHA、lockfile、镜像 digest、模型/端点标识、配置 hash、记忆快照 ID、任务顺序、逐题结果和完整终态。用户报告使用 Markdown；内部 `runs.jsonl`、SQLite 与脚本用于复现，密钥只用环境引用。

报告至少包括：顶层/子任务完成率、共同里程碑进度、执行时间与学习开销、调用/token 实际消耗、失败分类、记忆版本演化案例，以及无改善/负面结果。开放式任务先定义 rubric；能确定性验证的部分先用规则检查，确需模型 judge 时也必须使用许可模型并抽查不稳定结论。

失败标签建议为：`planning / delegation / context_scope / tool / provider / timeout / approval / artifact / verification / memory_misuse / infrastructure`。标签描述观察到的失败机制，不把全部失败简单归因于“模型不够强”。

<a id="engineering"></a>
## 11. 代码组织、CLI 与开发规范

### 11.1 拟建目录

以下是后续代码结构提案；当前提交只增加/修改文档。

| 路径 | 内容 | 主责 |
| --- | --- | --- |
| `src/evo_ma/protocol/` | 消息、任务、事件、产物与审批 schema | A，三人共同评审 |
| `src/evo_ma/orchestration/` | 路由、账本、图调度、协商、预算和恢复 | A |
| `src/evo_ma/agents/` | 角色提示、上下文构建、Agent 决策循环 | A；各模块负责人共同校验 |
| `src/evo_ma/providers/` | DeepSeek/HKGAI 适配与模型网关 | A |
| `src/evo_ma/runtime/` | Docker 生命周期、执行槽、私有卷和资源限制 | B |
| `src/evo_ma/tools/` | 搜索、文本抓取、文件 CRUD、执行/测试 | B |
| `src/evo_ma/policy/`、`artifacts/`、`publishing/` | 工具鉴权、审批核验、产物共享、Git 发布 | B；A 负责 HITL 状态接入 |
| `src/evo_ma/memory/` | 私有库、检索、经验验证、版本、快照 | C |
| `src/evo_ma/evaluation/` | evaluator、harness、指标与报告 | C |
| `src/evo_ma/ui/` | CLI 会话、任务和审批入口 | A |
| `tests/unit/`、`tests/integration/` | 契约、失败边界与端到端用例 | 各模块作者负责，交叉互审 |
| `configs/`、`docker/`、`scripts/` | 非敏感配置、固定镜像与运行入口 | A/B/C 按模块维护 |
| `benchmarks/dev/` | 自建开发题及公开验收标准 | C，A/B 各贡献任务 |
| `docs/research/`、`docs/design/`、`docs/reports/` | 中文调研、设计与实验记录 | 三人共同 |

`.env`、凭据、个人本地状态、模型缓存和带隐私的完整轨迹不提交。可提交脱敏配置示例、合成测试材料、必要的非敏感运行证据和结果摘要。

### 11.2 CLI 交互草案

```bash
# 以下是拟实现的命令形式，当前仓库尚不可执行。
evo-ma chat --group project
evo-ma chat --agent engineer --private
evo-ma run --task-file examples/task.md --config configs/dev.yaml
evo-ma tasks --run RUN_ID
evo-ma approvals --run RUN_ID
evo-ma answer REQUEST_ID --text "目标是测试分支 demo/review"
evo-ma approve APPROVAL_ID
evo-ma reject APPROVAL_ID --reason "请先补充测试"
evo-ma resume RUN_ID
evo-ma evaluate --suite benchmarks/dev --condition structured-frozen
evo-ma report --evaluation EVALUATION_ID --output report.md
```

CLI 中审批列表先展示动作目标与差异，再允许批准。部署 MVP 可先限定本地受信用户；若后来多人远程登录，必须增加真实身份认证，不能让命令行随意填写 `user_id` 就冒充批准者。

### 11.3 分支、提交与文档语言

每个人使用短期功能分支和可审阅 PR，例如 `feat/task-routing`、`feat/isolated-runtime`、`feat/experience-retrieval`。自然完成一组真实工作后提交，每两到三天争取合并一条可运行增量；这是协作节奏建议，不是为了截图硬造提交次数。

commit message 使用英文，如 `Add scoped task routing and delegation events`；开发文档与会议记录使用中文。每个 PR 写清目的、变化、验证方式和已知限制。最终翻译为英文时核对术语、命令、图表和数值，不只做机械逐句翻译。

当前英文文档恢复中文采用**新的前向提交**。`git revert` 也会创建一个反向提交，适合完整撤销一项独立变化；本次同时调整语言约定并增加新内容，逐文件更新更便于审阅。[S14] 不要 `reset --hard` 后强推共享主分支，也不删除之前的真实翻译记录。

<a id="execution"></a>
## 12. 三人分工、执行计划与里程碑

### 12.1 三个责任位

A/B/C 是会议待分配的角色，不预先替组员决定姓名。FENG Fuzhao 是本稿整理署名，不意味着其余成员已经接受分工。

| 成员 | 主要代码任务 | 可独立交付的成果 | 互审关系 |
| --- | --- | --- | --- |
| A：编排与交互 | 协议、路由、任务图/账本、Agent 循环、provider、CLI、暂停恢复 | 私聊/群聊 + 动态委派 + 可恢复任务；一条完整控制流程 | B 检查权限/工具边界，C 检查事件与指标 |
| B：执行与工具 | Docker、文件/搜索/代码工具、产物、动作授权、Git 发布 | 四个独立运行环境 + 全部真实工具 + 远端发布核验 | A 检查异步恢复，C 检查隔离与记录 |
| C：记忆与评测 | 私有记忆、检索/反思/版本、开发题、评分器、指标、快照与报告 | 经验闭环 + 可复现对照 + 自动指标报告 | A 检查会话 scope，B 检查存储访问边界 |
| 三人共同 | 跨模块测试、设计更新、演示、正式评测、最终英文交付 | 每人至少一条跨模块集成场景；真实贡献证据 | 集成主持轮换，不设固定“救火人” |

**控制工作量**：A 不做前端；B 先只做 Docker 后端；C 先做 SQLite 与确定性评分，不做向量数据库或复杂训练。系统错误由接口两侧负责人一起定位，不把所有集成问题集中给 A。若 C 的评测工作明显超量，A 接手报告 CLI，B 接手沙箱/工具类开发题与 scorer，C 保留指标口径和记忆算法主责。

**跨模块责任**：HITL 由 A 管暂停/恢复、B 管动作执行处核验；记忆 ACL 由 A 提供可信 scope、C 实施过滤、B 保证容器不能绕过；指标由 A/B 发可信事件、C 独立计分。任何一方完成都不等于整个能力完成。

### 12.2 前 48 小时

D0 指小组确认本稿、开发机器和责任人之日，不是假定的课程日期。

| 时间 | A | B | C | 共同交付 |
| --- | --- | --- | --- | --- |
| D0 至第 4 小时 | 包结构、消息/任务/event schema、CLI 骨架 | 验证容器环境，定义实例和私有卷 | 开发题 schema、指标字段和两个规则 scorer | 冻结第 4 节接口；提交各自真实骨架代码 |
| 第 4–12 小时 | fake provider、私聊/群聊、单任务账本 | 起四个隔离实例，文件 CRUD 与越界负例 | 空记忆实现；成功/失败/超时均生成结果 | 无模型窄链路：输入 → 产物 → 独立评分 |
| 第 12–24 小时 | 许可 provider 小样与错误分类；无密钥则标未验证 | Python 时限、产物复制/哈希、搜索接口 | 经验 schema、私有存储、可见事件接入 | 有密钥则做真实调用；没有则继续本地接口工作 |
| 第 24–48 小时 | accept/reject、worker 委派、CLI 待处理请求 | 一个审批动作与拒绝路径；真实搜索可达性 | 失败 → 候选经验 → 新实例检索；快照重置 | 跑通一条跨模块场景，列明失败项与责任人 |

48 小时目标是暴露接口、provider 和运行环境的主要阻碍，不是要求完整自治和实验增益已经实现。fake 结果必须标为 `backend=mock`，不能当真实工具或正式成绩。

### 12.3 六周容量计划

实际排期要对齐课程剩余周数、Week 13 展示和正式截止日。下表描述工作量次序，不推断教学日历；第 2、3 周有重叠，任务依赖以验收门槛为准。

| 阶段 | 核心工作 | 阶段验收门槛 |
| --- | --- | --- |
| 第 1 周：最小闭环 | 协议、四 Agent runtime、CLI、统一 provider、账本、基础 evaluator | 一个真实许可模型调用、一个真实工具、一个正常失败、一次状态恢复；每 Agent 私有环境可验证 |
| 第 2 周：协作与工具 | 协商、依赖、worker 委派、搜索、CRUD、代码、产物交接、Git 最小路径 | 能接受/拒绝/反提议；worker 委派且父任务不死锁；全部工具有真实最小操作证据 |
| 第 3 周：HITL 与可靠性 | 审批绑定、重启、拒绝/过期、Git 冲突与结果不明恢复、权限负例 | 批准前无副作用；实际 push 可核验；旧审批不能批准新 diff；隔离负例通过 |
| 第 4 周：经验与对照 | 经验提炼/检索/版本/反例、Frozen 重置、初步实验 | 不同实例的经验链可追踪；对照条件不串数据；报告有收益或无收益的实际结果 |
| 第 5 周：冻结与评测 | 锁版本、统一资源预算、官方格式适配、稳定性与失败分析 | 全部分母/时间正确；保留逐题结果、配置与复跑命令；正式题不用于逐题调参 |
| 第 6 周：交付 | 规则允许的正式运行、架构/性能报告、贡献截图、展示与英文翻译 | 提交内容对应真实实现和结果；演示版本与报告一致；三人贡献可核对 |

**只有四周时**：第 1 周合并协议、四容器、基本工具和最小委派；第 2 周完成全部工具、HITL、隔离与恢复；第 3 周完成记忆和主对照并冻结配置；第 4 周完成正式评测、报告、展示和英文交付。删减可选后端、复杂算法和外部 benchmark 全复现，不删减课程硬性能力。若剩余更少，应尽早核对真实可用工时与教师安排，不能靠文档承诺消除工程量。

### 12.4 第一批任务清单与交接条件

| ID | 实际代码任务 | 主责 | 前置 | 交接条件 |
| --- | --- | --- | --- | --- |
| A01 | schema、事件枚举、路由 ACL | A | 会议确认字段 | 成功/拒绝样例、schema 校验、私聊 marker 负例 |
| B01 | 四个私有 runtime 与执行接口 | B | 实例键与环境确认 | 能启动/停止、执行超时、跨卷读取失败 |
| C01 | 开发题格式与基础 scorer | C | 指标定义 | 已知成功/失败/超时输入得到精确期望结果 |
| A02 | provider adapter 与 CLI | A | A01 | 真实小样或明确 mock 标识；错误能被上层处理 |
| B02 | 文件、代码、产物与搜索 | B | B01、A01 | 真实工具结果 + 不可变产物版本 + 失败分类 |
| A03 | 协商、动态 DAG、worker 委派 | A | A01、B01 | 单执行槽下父委派子仍可完成；拒绝后有界改派 |
| C02 | 私有经验存储、检索、版本 | C | A01、C01 | 证据与 scope 可追溯；跨任务检索及越权负例 |
| AB01 | 审批与恢复 | A+B | A03、B02 | 暂停后重启仍对应相同动作；拒绝/过期不执行 |
| B03 | Git prepare/commit/push/reconcile | B | AB01 | 真实远端 SHA、冲突停止、未知结果不盲重放 |
| C03 | 实验重置、统计与报告 | C | C01、C02、事件稳定 | Cold/Frozen 不读跨题痕迹；分母和耗时核验 |
| ABC01 | 首版集成与冻结 | 全体 | 上述核心门槛 | 第 13 节矩阵通过或明确列出阻塞，不能默称完成 |

每个模块交接必须附成功输入、预期失败、调用示例和验证命令。接口变化同时更新调用方、实现方和契约样例，不只在群聊口头说明。

<a id="validation"></a>
## 13. 验证矩阵、演示与完成定义

### 13.1 只围绕实质风险验证

下表是待实施的验证方案，不是已经通过的测试列表。以课程能力、权限边界、恢复和指标可信度为重点，不为低风险文字变化或表面覆盖率增加测试。

| ID | 场景 | 通过条件与证据 | 主责 |
| --- | --- | --- | --- |
| V01 | 私聊与群聊 | 合成私有 marker 不进入其他 Agent 或同 Agent 的群聊上下文、文件和检索结果 | A+C+B |
| V02 | 动态协商 | 提议、拒绝/反提议、最终负责人和验收版本可追溯 | A |
| V03 | worker 委派 | worker 创建子任务；全局并发为 1 时父释放槽，子仍能完成；依赖不形成环 | A+B |
| V04 | 全 Agent 沙箱 | Coordinator 也隔离；文件工具和任意 Python 都不能读别的实例或原始记忆 DB | B+C |
| V05 | 产物分享 | 只有指定接收者可导入固定 hash 副本；改源文件不改已审批产物 | B |
| V06 | 实际工具 | 真实搜索/抓取、文件四种操作、Python/pytest 均有结果；超时和输出上限有效 | B |
| V07 | 人类介入 | 缺参暂停；批准前无关键副作用；拒绝/过期/动作变化均不能放行 | A+B |
| V08 | 重启恢复 | 待审批重启后仍对应原动作；重复事件不重复记账；旧回答不恢复新请求 | A+B |
| V09 | Git 发布与冲突 | 真实 commit 与远端 SHA 一致；错误目标被拒绝；远端前进时不 force push | B |
| V10 | 外部成功后崩溃 | 结果未落盘时先查远端，已发生的 push 不重复执行；不明状态明确报告 | A+B |
| V11 | 经验迁移及反例 | 不同题面、相同机制能检索并应用；经验可停用；“以前不用审批”不能生成新权限 | C |
| V12 | 统计口径 | 已知样本的成功、失败、超时、取消、重试、无子任务得到精确分母和 N/A | C |
| V13 | 计时 | 含人工等待；并行 span 不相加充当总时间；反思和评分开销分别记录 | C |
| V14 | 条件隔离 | Cold/Frozen 每题重置；其他条件轨迹/缓存不可读；隐藏答案不回流 | C+B |
| V15 | 供应商限制 | 主任务、反思、摘要、judge 全走许可服务；失效配置不隐式回退 | A+C |

评测器如果需要运行生成代码，也必须使用另一个隔离 runner，不能为了评分在可信宿主直接 `import` 或 `exec` 任意 Agent 代码。检查逻辑和参考答案留在 harness，向 runner 提供必要输入并读取结果；默认不向 Agent 回传隐藏测试细节、答案或完整评分 stderr。规则允许的公开反馈另走明确通道。

### 13.2 8–10 分钟演示脚本建议

先用 1 分钟展示角色、会话和私有环境；用 3 分钟展示高层任务、协商、worker 委派、共享产物与测试；用 2 分钟展示缺参澄清或待 push 审批并恢复；用 1 分钟展示隔离负例；最后用 2 分钟展示另一任务中的经验命中与对照报告。涉及联网和真实 push 时使用预先确认的测试目标与额度。

演示中可以展示预先保存的失败/恢复证据，但要注明是录制运行；不能把固定脚本伪装成实时自主协商。准备短小离线材料仅作为网络故障时的讲解备份，不替代课程要求的真实工具验证。

### 13.3 完成定义

单模块完成须有接口实现、正常/必要失败样例、集成调用和文档。首版完成须通过全部硬性能力的实际验收，并能从新环境按说明启动。正式交付完成还需真实课程评测结果、失败与演化分析、与实现一致的架构文档、三位成员的代码贡献证据、Week 13 展示材料和英文版文档。

最终 Git 历史截图按课程明确要求保存；截图只是贡献证据附件，正文仍是 Markdown/TXT，不因此扩展为 PDF/Office 文档工具。截图应覆盖实际开发跨度及每位成员的实质性工作，不制造空提交、补写日期或使用代理身份代替组员贡献。

<a id="decisions"></a>
## 14. 风险、降级路径与会议决策清单

### 14.1 五个最可能影响进度的瓶颈

| 瓶颈 | 早期识别方式 | 可接受的应对 | 不能用来替代要求的做法 |
| --- | --- | --- | --- |
| 课程 API 未到或工具调用不兼容 | 第一天做能力矩阵与错误分类 | mock 开发协议；实际密钥到后做适配；必要时受校验 JSON 循环 | 用 OpenAI/Anthropic 跑完再声称兼容 |
| 开发机资源或容器条件不足 | 第一周测四个私有实例、一个并发执行 | 降低活跃并发、轻量镜像、使用获授权的 Linux 开发机；后端保持接口可替换 | 只建四个文件夹当独立沙箱 |
| 并发/恢复逻辑复杂 | 单执行槽委派、重复消息、关键崩溃点注入 | 单机单写入账本、outbox、有限状态与预算；先可靠串行再加并行 | 父任务无限同步等待或不明副作用盲重放 |
| 记忆没有增益或出现负效应 | 同预算 Raw/Structured 对照与反例追踪 | 减少检索、增加适用过滤、停用坏经验，如实报告 | 只保留改善案例，或把测试答案放进记忆 |
| 正式测试与现有任务格式不同 | 通过统一 task/evaluator adapter 提早留接口 | 做格式适配和通用 bug 修复并记录版本；保留未知题评测纪律 | 对每道正式题硬编码流程或人为剔除失败 |

普通 Docker volume 不自动提供每 Agent 的磁盘硬配额。首版至少做 workspace 用量监控、宿主剩余空间阈值和受控终止；若需要严格磁盘限额，选择支持配额的存储方案并实测后再写进能力声明。CPU/内存等限制也必须显式配置。[S12][S13]

### 14.2 60 分钟启动会议议程

| 时间 | 讨论内容 | 会议产出 |
| --- | --- | --- |
| 0–10 分钟 | 阅读第 1 节；确认课程硬性边界和当前未实现状态 | 一致的首版目标 |
| 10–25 分钟 | 确认架构、scope、任务接口、记忆和评测边界 | 通过/修改的设计决策 |
| 25–40 分钟 | 按第 12 节选 A/B/C；确认机器、密钥和可用工时 | 三位负责人、首批代码任务 |
| 40–50 分钟 | 确定演示任务、验收与 API/Git 目标 | 首轮开发题、测试仓库/分支和授权策略 |
| 50–60 分钟 | 对齐真实课程日期，安排首次集成和教师问题 | 实际里程碑、未决项与跟进人 |

### 14.3 当场需要填写的决定

| 决策项 | 本稿默认建议 | 会议填写 |
| --- | --- | --- |
| A/B/C 对应姓名 | 按技能与可用工时分配 | 待小组确定 |
| 主框架 | Python + LangGraph；第一周做可恢复小样 | 通过 / 修改 |
| 执行主机 | 一台可用 Docker 的开发环境；四私有实例，先低并发 | 机器与负责人待定 |
| 模型与搜索 | DeepSeek/HKGAI 统一适配；真实 endpoint/额度待核实 | 密钥状态与搜索来源待定 |
| 最小演示 | 检索 + Python + Markdown + 审批 Git 发布 | 任务、repo/branch 待定 |
| 记忆主实验 | No-memory、Raw/Frozen、Structured/Frozen；Online 先用开发序列 | 预算与任务规模待定 |
| 时间安排 | 依实际剩余工时选择六周或四周容量计划 | D0、首次集成、Week 13、截止日待填 |
| 开发语言 | 中文文档、英文 commit message；最终统一英文 | 已根据本次小组要求更新 |

这些是会议决策项，不是阻碍当前文档编写的确认请求。组员同意后，把最终选择与偏离本稿的理由写入新的会议记录/设计版本，再按任务清单开发。

### 14.4 向教师确认但不阻塞本地开发的问题

课程原说明的 Test Set 发布时间出现“截止前 3 周”和“mid/final 最后 3/1 周”两种表述，需要确认是否对应不同数据；还需确认准确截止日期、官方 scorer/任务格式、HITL 的人类交互方式、正式题是否允许在线记忆、许可模型/endpoint/额度、搜索服务权限和 Git 评测目标。Week 13 展示与最终报告日期按教学通知执行，不依据本稿自行推断。

<a id="sources"></a>
## 15. 研究依据、版本记录与验证状态

### 15.1 如何使用本轮资料

| 资料 | 吸收的设计点 | 本稿暂未采用的部分 |
| --- | --- | --- |
| MAC-Bench、Collaborative Intelligence、MA-Mesh | 依赖、交接、协作失败、结果验收与有界改派 | 大规模完整复现和高额预算 |
| Reflexion、ExpeL、CoEvolve、EvolveMAS | 有证据的个体经验、跨任务迁移、协作经验 | 权重训练、完整反事实演化与复杂技能搜索 |
| MEMOIR、Memory Trap | 记忆整理需保留证据，适用范围与权限分离 | 把模型自评当唯一真值、自动删除旧证据 |
| LangGraph 更新 | 持久化中断与恢复；迟到回答需绑定请求 | 把框架中断当业务授权、把 checkpoint 当外部副作用保证 |
| OpenSandbox、AG2、DeepSeek Harness | 执行接口、委派生命周期、框架边界参考 | 首版同时运行多套编排框架或未核验的预览功能 |

新资料日期、代码状态、许可证与原模型限制见 [11 月调研更新](../research/06_research_update_2026-11-09.md)。本稿中的数据结构、参数、分工和实验安排是团队工程提案，不是对某篇论文方法的逐字复现。

### 15.2 直接引用的原始资料

| 编号 | 原始来源 | 用途 |
| --- | --- | --- |
| [S1] | LangGraph Interrupts | 中断与恢复机制 |
| [S2] | LangGraph Persistence | checkpoint 与长期存储的职责 |
| [S3] | LangGraph 1.2.20 release | 11 月 9 日调研窗口内的版本变化 |
| [S4] | Docker Engine security | namespace、daemon 与挂载边界 |
| [S5] | DeepSeek Tool Calls | 模型返回工具请求，客户端执行工具 |
| [S6] | Reflexion，arXiv:2303.11366 | 语言反馈与反思 |
| [S7] | ExpeL，arXiv:2308.10144 | 从经历提炼与检索经验 |
| [S8] | MEMOIR，arXiv:2611.07631 | 记忆生命周期与证据保留 |
| [S9] | The Memory Trap，arXiv:2611.07554 | 经验过度泛化风险 |
| [S10] | MAC-Bench，arXiv:2611.01728 | 互依任务、进度与完整结果 |
| [S11] | MultiAgentBench，ACL 2025 | 协作过程与任务评测 |
| [S12] | Docker Volumes | 持久化卷的性质 |
| [S13] | Docker Resource constraints | 显式配置资源限制 |
| [S14] | Git revert 官方文档 | 新提交撤销旧变更的语义 |

[S1]: https://docs.langchain.com/oss/python/langgraph/interrupts
[S2]: https://docs.langchain.com/oss/python/langgraph/persistence
[S3]: https://github.com/langchain-ai/langgraph/releases/tag/1.2.20
[S4]: https://docs.docker.com/engine/security/
[S5]: https://api-docs.deepseek.com/guides/tool_calls/
[S6]: https://arxiv.org/abs/2303.11366
[S7]: https://arxiv.org/abs/2308.10144
[S8]: https://arxiv.org/abs/2611.07631
[S9]: https://arxiv.org/abs/2611.07554
[S10]: https://arxiv.org/abs/2611.01728
[S11]: https://aclanthology.org/2025.acl-long.421/
[S12]: https://docs.docker.com/engine/storage/volumes/
[S13]: https://docs.docker.com/engine/containers/resource_constraints/
[S14]: https://git-scm.com/docs/git-revert

组件官方文档在 2026-11-12 整理时核对；研究与 release 日期按各自页面及 [研究更新](../research/06_research_update_2026-11-09.md) 标注。网页会变化，实施阶段仍需固定版本并保存接入结果。

### 15.3 验证状态和下一版规则

本次完成的是文献整理、课程映射、技术设计、接口与执行计划，以及文档内部一致性检查。**没有运行课程 API、安装候选框架、执行沙箱/工具集成、测量完成率或验证演化增益。** 所有命令、参数、里程碑和测试矩阵都是待实现内容。

会议审阅后发布 v0.2，填写实际负责人、时间和选型；首个纵向闭环跑通后再将对应条目标为“已实现并附证据”；正式实验后补充真实结果。每次设计变化保留原因和版本，不把后来发现倒填为早已完成的决定。
