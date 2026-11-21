# 项目开发指南：公共契约、三人实施步骤与 Codex 工作说明

ARIN 5202 · FENG Fuzhao · v0.2 · 2026-11-14

**用途：** 供三位组员及各自的 Codex 会话执行开发。小组讨论先读 [精简设计与执行计划](01_system_design_and_execution_plan.md)。本文把该计划展开为可分开实现、测试和集成的工程任务。

**状态：** 本文保留完整课程系统的目标规范；当前实施范围仅为 §6.1 A0–A6 的候选接口 v1 和 mock 骨架。实际入口和接入方式见 [骨架接入说明](../modules/GETTING_STARTED.md)。是否通过以阶段报告和对应版本的真实测试输出为准；B/C 尚未接入时不能称为全组三人共同冻结。不得把 mock 通过写成真实 API、工具、隔离或正式评测结果。

<a id="reading"></a>
## 1. 如何使用本文

### 1.1 先固定范围，再开始编码

- 固定 **四个 Agent**：Coordinator、Researcher、Coder、Reviewer。Coder 是旧文档中的 Engineer，只是名称统一。
- 固定 **三人分工**：FENG 先搭公共骨架并负责 Coordinator；B 负责 Researcher、Reviewer、记忆与评测；C 负责 Coder、执行隔离、文件和 Git 工具。
- 本周完成课程基础版。本体关系图、训练/微调、复杂前端和分布式调度属于后续扩展。
- 全部运行时模型调用，包括反思、总结和可选模型评审，只使用 **DeepSeek 或 HKGAI**。Codex 用于开发辅助，不作为交付系统的运行时 Agent。
- 文档及用户交付说明使用 Markdown/TXT。源代码、配置、内部 JSON/JSONL 和测试数据按工程需要使用；不开发 PDF/DOCX/PPT 处理功能。
- 开发文档中文，代码标识符、CLI 和 commit message 英文；最终提交材料统一翻译为英文。

本指南中的预算和开发样例是团队建议，不是教师新增的评分标准。遇到课程规则与指南冲突，以课程要求为准，并记录调整。遇到现有代码与指南不一致，先定位具体差异；不要直接删除已经完成的实现。

### 1.2 阅读顺序

| 读者 | 必读内容 | 开始工作前应拿到什么 |
| --- | --- | --- |
| 全组 | 第 1–5 节：范围、边界、目录、契约和运行规则 | 同一版公共类型和示例 |
| FENG | 第 6 节，随后第 9–11 节 | 骨架交付清单、mock 链路、集成入口 |
| 组员 B | 第 7、9 节和自己的 Codex 提示词 | Task/Reply 类型、模拟工具、事件与产物样例 |
| 组员 C | 第 8 节和自己的 Codex 提示词 | Tool/Sandbox 类型、工作区规则、发布授权样例 |

**目录：** [架构边界](#architecture) · [目录与所有权](#ownership) · [公共契约](#contracts) · [调度与恢复](#runtime) · [FENG 指导](#feng) · [组员 B 指导](#member-b) · [组员 C 指导](#member-c) · [评测](#evaluation) · [一周集成](#schedule) · [Codex 提示词](#codex) · [参考资料](#sources)

<a id="architecture"></a>
## 2. 最小架构与执行边界

### 2.1 复用什么，自己实现什么

使用 Python 3.11、LangGraph、Pydantic、httpx 和 pytest。CLI 首版使用标准库 argparse 即可。依赖的精确版本由 FENG 在真实环境通过 smoke test 后锁定，不在本文中虚构已验证组合。

LangGraph 提供图和状态转换的执行机制，不强制使用某个模型供应商，也不要求使用 LangChain 的模型封装。[S1](#sources) 本组自己实现课程需要的角色协议、可见范围、委派、审批、经验与评测。首版采用一个控制进程、顺序调度，不增加消息队列、数据库服务或单独的向量数据库。

| 层次 | 做什么 | 明确边界 |
| --- | --- | --- |
| CLI / Human Inbox | 输入任务、查看可见消息、回复澄清、批准具体动作 | 真实人类操作入口；Agent 不能伪造人类回复 |
| 可信控制层 | 任务登记、调度、身份绑定、权限、预算、状态保存、产物转交 | 确定性程序，不是第五个 Agent |
| 四个角色执行器 | 在私有环境运行固定角色代码，调用许可模型，返回结构化动作 | Coordinator 也不能绕过权限或直接控制宿主机 |
| 工具网关 | 验证请求，执行搜索、文件操作、沙箱任务及 Git 发布 | Agent 提出请求；网关决定是否可执行 |
| 独立评测器 | 按冻结标准检查交付物，生成完成率与耗时 | 不向 Agent 提供隐藏答案；不是 Reviewer 的别名 |

### 2.2 四个角色与两类执行环境

四个角色均有独立工作区、上下文及记忆访问范围。可以共用只读镜像和公共 Python 基类；不能共用可写工作目录或把全组消息直接拼进每个角色的 prompt。

**角色执行环境**运行团队编写的固定 `role_worker`。为了控制实现量，首版允许它通过统一 `ModelClient` 直接调用许可模型；只注入必要的模型凭据和过滤后的任务上下文。它不执行模型生成的 Python、不导入工作区脚本、不接受任意 shell。

固定 worker 及依赖安装在只读镜像内，以隔离模式启动，例如 `python -I -m evo_ma.role_worker`；入口和启动目录由可信框架指定，不把可写工作区加入 `sys.path/PYTHONPATH`。否则工作区中的同名模块也可能被隐式导入。[S11](#sources)

**生成代码执行环境**是另起的短生命周期工具沙箱。只挂载本次获准的输入、工作文件和输出；不继承模型/Git 凭据、完整角色消息、原始记忆库或控制账本。代码测试、Reviewer 运行待审代码、评测器运行提交代码，都走这个入口。

搜索和 Git 发布由可信网关处理。接口保持统一，后续若改为模型调用代理，不需要修改四个 Agent 的动作协议。本周不为此另造 RPC 平台。

### 2.3 状态保存的首版选择

精简计划允许 JSONL/SQLite；本指南把首版具体化为：**每个 run 一份原子更新的 `state.json`，配套 `events.jsonl` 审计记录。** 不同时引入另一份权威数据库或 LangGraph 持久状态。

原因是 SuperPOD 的 HOME/PROJECT 使用 NFS，而 SQLite WAL 不支持网络文件系统。[S5](#sources)[S6](#sources) JSON 方案仍需验证本平台的原子替换与崩溃恢复，不能宣称有数据库级事务或断电零丢失保证。

- `state.json` 是任务、请求、审批、计时、预算和产物引用的权威状态。
- `events.jsonl` 用于追踪和报告辅助；日志缺口不能使失败任务从统计分母中消失。
- LangGraph 每次执行一个有界 step，外层 dispatcher 从状态中选择可运行任务。
- 人类/子任务等待通过状态落盘后返回；重启重新装载状态即可继续。
- 首版不用 `interrupt()` 维护另一套暂停状态。若以后迁移，需注意官方说明中恢复会重新运行所在节点，节点前半段的副作用可能重复。[S2](#sources)

<a id="ownership"></a>
## 3. 目录、模块所有权与独立开发

### 3.1 目标代码目录

统一 Python 包名 `evo_ma`，使用 `src/` 布局。下表路径均相对仓库根；子目录只在实际需要时创建，不先堆空文件。

| 路径 | 内容 | 维护者 |
| --- | --- | --- |
| `pyproject.toml`、`requirements.lock`、`.env.example`、`.gitignore` | 安装、锁定依赖、配置模板、忽略运行数据 | FENG |
| `src/evo_ma/contracts/` | 公共类型、动作验证、错误码、服务 Protocol | FENG |
| `src/evo_ma/runtime/` | LangGraph 单步图、调度、状态、会话权限、审批、角色注册 | FENG |
| `src/evo_ma/providers/` | DeepSeek/HKGAI 模型适配及 MockModelClient | FENG |
| `src/evo_ma/cli.py`、`__main__.py` | CLI、Human Inbox、运行入口 | FENG |
| `src/evo_ma/agents/base.py`、`src/evo_ma/role_worker.py` | 公共角色基类及固定沙箱入口 | FENG，与 C 对齐启动方式 |
| `src/evo_ma/agents/coordinator/` | Coordinator 代码、prompt、反思策略 | FENG |
| `src/evo_ma/agents/researcher/`、`agents/reviewer/` | 两个独立角色模块及 prompt | B |
| `src/evo_ma/memory/`、`evaluation/` | 记忆后端、检索、独立评测、指标报告 | B |
| `src/evo_ma/tools/search.py` | 搜索及网页正文抓取适配 | B |
| `src/evo_ma/agents/coder/` | Coder 代码、prompt、反思策略 | C |
| `src/evo_ma/sandbox/`、`artifacts/` | 沙箱后端、工作区、不可变产物与授权复制 | C |
| `src/evo_ma/tools/files.py`、`execution.py`、`git_publish.py` | 文件、代码执行、受控发布工具 | C |
| `tests/contracts/`、`tests/runtime/`、`fixtures/contracts/` | 公共协议和状态机样例 | FENG |
| `tests/agents/<role>/`、`fixtures/dev/<role>/` | 对应角色的开发样例和行为测试 | 该角色维护者 |
| `tests/memory/`、`tests/evaluation/`、`fixtures/dev_eval/` | 记忆与评分验证 | B |
| `tests/sandbox/`、`tests/tools/`、`scripts/superpod/` | 隔离、执行、发布及平台验证 | C；搜索测试由 B 维护 |
| `docs/modules/`、`docs/reports/` | 各模块运行说明、真实评测及贡献证据索引 | 各自负责内容 |

公共接口文件由 FENG 合并。B/C 发现接口缺项时给出具体字段、使用场景及兼容影响，不各自复制一份类型定义。各人可新增自己目录内的实现；跨目录改动先同步，保持可单独审阅的小提交。

### 3.2 运行数据与代码分开

使用 `EVO_DATA_DIR` 指定运行数据根，位于仓库之外。至少区分：

| 运行路径 | 保存内容 | 可访问者 |
| --- | --- | --- |
| `runs/<run_id>/state.json` | 权威状态、待执行请求、计时、批准记录 | 可信控制层与人类管理入口 |
| `runs/<run_id>/events.jsonl` | 带可见范围的事件 | 可信控制层；CLI 按 scope 过滤 |
| `private/<agent_id>/<scope_id>/memory.jsonl` | 单个角色的经验条目 | 绑定身份的记忆服务 |
| `workspaces/<run_id>/<agent_id>/<scope_id>/` | 角色工作文件及授权输入副本 | 对应角色的受限工具 |
| `artifacts/<artifact_id>/<version>/` | 不可变产物和 manifest | 产物服务；按授权复制给接收方 |
| `inbox/<run_id>/` | 真实人类控制端提交的回复/批准 | 人类入口写、控制进程消费 |
| `publish/<publication_id>/` | 准备发布的独立 Git 工作目录 | 可信发布器 |

不将整个仓库、HOME、全部 `EVO_DATA_DIR` 或 `.git` 绑定进任一 Agent/代码沙箱。镜像只包含需要的运行代码与依赖，不能夹带 `.env`、正式测试答案或私有运行记录。

### 3.3 如何让三人不互相等待

FENG 首日提供公共类型、角色注册、固定样例，以及可注入的 `MockModelClient`、`FakeToolGateway`、`FakeSandboxBackend`、内存版状态/记忆替身。

- 替身只返回可预测结果；`FakeSandboxBackend` 不在宿主机执行生成代码。
- 每个角色都可输入一个固定 Task，收到模拟工具/队友回复，再输出 AgentReply。
- B 用模拟代码检查结果开发 Reviewer；C 用模拟 Researcher/Reviewer 回复开发 Coder。
- 模块完成后替换为真实实现，沿用同一接口和测试样例。
- 所有 mock 运行明确标记 `mode=mock`；不会混入正式完成率或“真实隔离通过”的证据。

<a id="contracts"></a>
## 4. 第一天必须冻结的公共契约

### 4.1 单步接口与核心对象

```python
Agent.step(task: TaskInput, context: AgentContext,
           services: AgentServices) -> AgentReply
```

一次 step 返回一个动作。不能在其中等队友执行完、调用 `input()` 等人类，或循环调用工具直到超时。Agent 的工作状态通过受限 JSON `resume_state` 返回，下一次调用再恢复。

| 对象 | 必需字段/语义 |
| --- | --- |
| `TaskInput` | `schema_version`, `run_id`, `task_id`, `parent_task_id`, `assigned_agent`, `scope_id`, `task_kind`, `goal`, `inputs`, `acceptance` |
| `AgentContext` | `phase`, `messages`, `observations`, `memories`, `resume_state`, `remaining_budget` |
| `AgentReply` | `schema_version`, `task_id`, `kind`, `payload`, `resume_state` |
| `ArtifactRef` | `artifact_id`, `version`, `sha256`, `media_type` |
| `Observation` | `request_id`, `type`, `status`, `payload`, `evidence_event_ids` |
| `ToolResult` | `request_id`, `ok`, `data`, `error`, `artifact_refs`, `elapsed_ms`, `truncated` |
| `MemoryEntry` | `memory_id`, `owner_agent`, `scope_id`, `trigger`, `lesson`, `avoid`, `source_task_id`, `evidence_event_ids`, `status` |
| `ExperienceProposal` | `trigger`, `lesson`, `avoid`, `evidence_event_ids`；身份、scope 和来源任务由框架补齐 |

具体约定：

- `schema_version` 固定为字符串 `"1"`；角色 ID 为小写 `coordinator/researcher/coder/reviewer`。
- `phase` 为 `offer` 或 `work`；`task_kind` 为 `goal/work/review`。邀请阶段只允许接受或拒绝/调整。
- `parent_task_id` 可为 null；`inputs` 是 ArtifactRef 列表；`acceptance` 是角色允许看到的验收条件列表。
- `messages/observations/memories` 均经过 scope 过滤。`resume_state` 仅包含小型 JSON 数据，开发默认上限 8 KiB。
- 身份、scope、预算、事件 ID、时间戳和产物摘要由框架绑定或核实。模型不能通过自称身份取得权限。
- 不传 Python 活对象、pickle、函数或宿主绝对路径。跨沙箱边界传 JSON；服务对象由固定 worker 在内部重新构造。

`AgentServices` 首版包括统一 ModelClient、已过滤的记忆视图、工具目录及日志接口。原始记忆库由 B 的受信任存取服务管理，控制层在每次 step 前检索后注入 `context.memories`。角色不能自选另一个 owner/scope；工具执行通过下面的 `tool` 动作请求。

### 4.2 八类动作及处理规则

| `kind` | `payload` 必需内容 | 控制层处理 |
| --- | --- | --- |
| `plan` | `items[{local_key, proposed_agent, goal, input_refs, acceptance, depends_on}]`, `updates`, `wait_for` | 验证新任务及调整，登记/更新邀请，保存父任务等待条件 |
| `accept` | 可选 `reason` | 接受当前邀请，等待依赖满足后运行 |
| `decline` | `reason`，可选 `counterproposal` | 通知分配者调整；不自行扩大范围 |
| `tool` | `tool_name`, `arguments` | 权限检查，生成请求 ID，调用已注册工具 |
| `delegate` | `target_agent`, `goal`, `input_refs`, `acceptance`, `reason`；可选 `existing_child_task_id` | 创建子任务或重新邀请未接受的直接子任务，保存父任务状态并让出执行位置 |
| `ask_human` | `question_type`, `question`, `options`；审批另需 `action_ref` | 创建澄清/审批请求，等待匹配回复 |
| `submit` | `result_type`, `summary`, `artifact_refs`, `evidence_event_ids`；审查附 review 字段 | 检查引用，进入审查或结束对应阶段 |
| `fail` | `error_code`, `message`, `recoverable` | 记录原因，按预算决定恢复或结束，并通知请求方 |

拒绝未知字段、未知动作和非法组合；格式错误最多给一次修复机会，仍失败则记录 `INVALID_REPLY`。这里的格式验证由程序执行，不能交给另一个 LLM 猜测原意。

`plan` 由 Coordinator 用于初始分解和有界调整；`local_key` 只在该提案内解析。未登记的提案不是正式子任务。模型不能删除已经登记的失败任务，或在重试时换一个 ID 来刷新成绩。

`plan` 的等待与调整约定如下，三项数组都必须提供，允许为空：

- `depends_on` 和 `wait_for` 的每项使用 `{"local_key": "research"}` 或 `{"task_id": "已登记 ID"}`，二选一；框架解析后只保存真实 ID。
- `updates` 每项含 `task_id` 及待修改的 `proposed_agent/goal/input_refs/acceptance/depends_on` 字段，只能调整自己分配、尚未被接受的任务。重新邀请沿用原 task_id，保留拒绝/调整历史；已开始的任务不能靠该动作重置。
- `wait_for` 只能引用当前任务的直接子任务。动作接受后父任务进入 WAITING_CHILD；等待项全部 DONE 时唤醒，任一项拒绝、反提议或异常终止也立即唤醒并附 Observation。空等待仅在没有未完成子任务时有效。
- 依赖完成时，框架验证来源版本与接收权限，将获准产物引用及受限副本加入下游 `inputs`；不把其他角色路径或完整上下文直接转交。前置失败则按第 5 节收尾。
- 父任务提交最终结果前，必须收尾所有已登记的必要子任务；不能通过少列 `wait_for` 隐去未完成工作。

`submit.result_type` 取 `answer/research/code/review`。只有 Reviewer 可提交审查结论。`ask_human.question_type` 取 `clarification/approval`；审批的 `action_ref` 必须引用已经准备好的具体动作。

**2026-11-14 已确认的协议补充：** `delegate.existing_child_task_id` 只能指向调用任务自己委派、仍为 OFFERED 且尚未接受的直接子任务。重新邀请保留 task_id、首次分配时间、步骤预算和拒绝记录，增加 invitation_round/revision；新的邀请请求有新 request_id，旧请求明确收尾为 DECLINED。同角色保留其恢复状态，换角色时清空角色私有恢复状态。不能借此重置已接受或终态任务。

**邀请调度：** 未回应的 OFFERED 与 READY 均可被调度；decline 后标记本轮邀请已回应，等待分配者调整或明确收尾，不能自动重复邀请。

### 4.3 完整委派样例

以下是开发 fixture，ID 仅作示例；真实 ID 和引用必须来自运行状态。

```json
{
  "schema_version": "1",
  "task_id": "task-code-01",
  "kind": "delegate",
  "payload": {
    "target_agent": "researcher",
    "goal": "核实所选 Python 库的官方导出用法，返回来源和最小示例。",
    "input_refs": [],
    "acceptance": ["包含官方文档 URL", "说明适用版本", "标明未能核实的内容"],
    "reason": "当前资料不足以可靠实现导出功能。"
  },
  "resume_state": {"stage": "await_export_api_evidence"}
}
```

控制层保存该动作并生成 `request_id`，Researcher 接受子任务后执行。结果作为同一请求的 Observation 返回，Coder 再执行下一步。子任务失败也必须返回失败 Observation，不能让父任务一直等待。

### 4.4 Reviewer 的结果格式

审查仍使用 `AgentReply(kind="submit")`，payload 在公共提交字段之外增加：

| 字段 | 约定 |
| --- | --- |
| `result_type` | 固定 `review` |
| `verdict` | `pass`、`changes_requested` 或 `blocked` |
| `reviewed_artifacts` | 实际检查的 ArtifactRef 列表；必须匹配当前待审版本 |
| `issues` | 问题列表：`criterion`, `location`, `expected`, `observed`, `severity`, `evidence_event_ids` |

缺少输入或必需检查未完成时不能 pass。`changes_requested` 返回可操作的问题，由控制层安排修复；Reviewer 不直接改 Coder 文件或任务状态。过期版本的 pass 不适用于新产物。

### 4.5 统一服务边界与错误

| 服务 | 最小接口语义 | 实现者 |
| --- | --- | --- |
| ModelClient | `generate_json(messages, schema, budget)`，返回内容、调用状态及用量 | FENG |
| BoundMemoryStore | 绑定身份后 `retrieve(query, limit)`、`add_verified(proposal)` | B；框架先验 scope/证据 |
| SandboxBackend | `run_role(input)`、`run_code(request)`、`cancel(execution_id)` | C |
| ArtifactStore | `export(paths)`、`grant(ref, recipient)`、`materialize(ref)` | C；授权策略由框架决定 |
| ToolGateway | `execute(bound_request)`，统一返回 ToolResult | FENG 管路由，B/C 提供工具 |
| Evaluator | `evaluate(case, final_artifacts, run_record)` | B，复用 C 的隔离检查能力 |

基础错误码固定为：`INVALID_REPLY`、`PERMISSION_DENIED`、`NOT_FOUND`、`VERSION_CONFLICT`、`DEPENDENCY_FAILED`、`BUDGET_EXCEEDED`、`MODEL_ERROR`、`TOOL_ERROR`、`TIMEOUT`、`SANDBOX_UNAVAILABLE`、`PUBLICATION_UNKNOWN`。错误必须带简明原因；不能把空字符串或空文件当成功。

### 4.6 候选接口 v1 的序列化外壳

所有公共类型及 Protocol 从 `evo_ma.contracts` 导入；`python -m evo_ma.contracts` 输出实际 JSON Schema。嵌套类型、枚举和正反样例以该包及 `fixtures/contracts/` 为准，不由各角色复制定义。

- `RoleExecutionRequest`：schema_version、execution_id、task、context、step_seq、revision、mode。
- `RoleExecutionResult`：execution_id、ok、reply/error、usage、elapsed_ms、mode；成功与错误互斥，回执必须匹配 execution_id。
- `ModelResult/ModelUsage`：结构化内容或明确错误，调用和 token 用量；mock 的计数不代表实际计费。
- `BoundToolRequest`：框架绑定 request_id、run_id、task_id、caller、scope_id，加工具名称和参数；任务文本不能替换 caller。
- `HumanReply`：reply_id、run_id、request_id、scope_id，加 answer 或 decision；批准必须包含 action_hash。
- `PreparedAction`：action_ref、kind、run/task/scope、recipient、message_excerpts、artifact_refs、purpose、details、action_hash。摘要绑定完整规范 JSON，状态由权威账本另存。

固定 worker 使用一行 JSON 输入和 JSON 输出，日志不混入 stdout。`AgentServices` 在 worker 内构造；不序列化 Python 活对象。A0–A6 的 FakeSandbox 仅执行可信固定角色，最多 60 秒/step 且受剩余 run 预算约束；它不构成隔离证明，也不执行生成代码。

<a id="runtime"></a>
## 5. 调度、恢复、会话与审批规则

### 5.1 一次调用怎样执行

外层 dispatcher 选择一个可运行任务，将 `run_id/task_id` 交给 LangGraph 单步图。图执行“读取权威状态 → 构造可见上下文 → 调角色 step → 验证动作 → 保存动作/新状态”。工具、子任务和人类回复由对应处理器登记为 Observation，再进入后续 step。

LangGraph 中不保存全局无限聊天列表，也不让一个节点等待队友整个任务结束。单步图的临时 state 不能覆盖比它更新的 `state.json`；处理动作时核对任务 revision/step 序号。

### 5.2 任务状态

| 状态 | 含义 | 主要出口 |
| --- | --- | --- |
| `OFFERED` | 正式登记，等待角色接受 | READY；拒绝后由分配者调整或记录失败 |
| `READY` | 接受且依赖已满足 | RUNNING |
| `WAITING_DEPENDENCY` | 已接受，但前置产物未就绪 | READY 或 BLOCKED |
| `RUNNING` | 正在执行一个有时限的 step | 就绪、等待或终态 |
| `WAITING_TOOL` | 已保存工具请求 | 结果或错误到达后 READY |
| `WAITING_CHILD` | 等待委派子任务 | 子任务结束后 READY，并收到结果/失败 |
| `WAITING_HUMAN` | 等待指定问题的回复 | READY、拒绝或超时 |
| `WAITING_REVIEW` | 工作产物已提交 | 审查通过后 DONE；需修改则 READY |
| `WAITING_REVISION` | Reviewer 等待被审方提交新版本 | 新版本到达后 READY |
| `DONE/FAILED/TIMED_OUT/CANCELLED/BLOCKED` | 流程终态 | 保存原因并通知依赖方 |

`DONE` 只表示运行流程结束；最终是否完成目标由独立评测器判断。

调度实现要点：

1. 收到 `accept` 后检查依赖，不能把缺输入的任务直接运行。
2. 接受 `plan/delegate` 前检测依赖环，拒绝自我委派及等待祖先的循环依赖。
3. 角色是服务类型，不是只能同时持有一个任务的锁。相同角色可有多个独立任务状态，顺序轮流执行。
4. 拒绝/反提议发送给分配者；若分配者正在 WAITING_CHILD，也要用失败/调整 Observation 唤醒它。
5. 无 READY 任务时，区分合法人类等待、外部执行进行中、上游失败和死锁。不能直接宣告成功。
6. 同一逻辑任务的重试、审查修复沿用 task_id，增加 attempt/revision；失败历史保留。
7. 全局达到期限时，收尾所有未结束任务并保存原因，不能无限增加预算。

### 5.3 审查与返工

普通工作任务产物提交后，由框架按预先设定的审查策略创建稳定的 `task_kind=review` 任务。以下是同一工作任务的阶段切换：

1. Coder 提交版本 1：Coder 任务进入 WAITING_REVIEW，Reviewer 接受并检查授权副本。
2. Reviewer 要求修改：审查任务进入 WAITING_REVISION，原 Coder 任务回到 READY，收到具体问题。
3. Coder 提交版本 2：框架更新待审引用，唤醒同一审查任务；旧证据不能用于新版本。
4. Reviewer 通过：审查任务与被审任务都结束，向父任务交付指定版本；超过修复预算则明确失败。

Reviewer 拒绝、返回 blocked、崩溃或超时时，控制层把原因发给获准的分配者，并在剩余预算内重试或创建明确的澄清请求。需人类补充时，被审任务进入 WAITING_HUMAN，审查任务暂存为 WAITING_DEPENDENCY；回复后重新检查条件。无法恢复时同时收尾两项任务为相应失败/阻塞终态，通知依赖方，不能永久停在 WAITING_REVIEW。

不能实现成“Coder 同步等 Reviewer，Reviewer 再委派 Coder 并同步等待”。首版对**群聊任务**的待交付研究/代码及最终汇总启用审查；不审查审查结果，不让审查产物递归产生新的 Reviewer 任务。最终汇总发生实质改动时需审查对应新版本，不能沿用旧通过结论。

私聊普通回复不自动引入 Reviewer。确需审查时，先按第 5.5 节取得具体信息/产物的分享授权，再创建受限审查任务。用户拒绝时记录未审查或阻塞原因，不自动把内容传给 Reviewer 或 Coordinator。

### 5.4 保存与重启

- 每次状态更新使用同目录临时文件、flush/fsync、`os.replace`；平台支持时同步目录。替换必须在同一文件系统内。[S7](#sources)
- 同一 run 只允许一个 dispatcher 写状态；启动时取得独占运行锁。重启恢复先确认旧进程已经结束，不自动删除仍有效的锁。
- state 保存逻辑任务、step 序号、待执行请求、工具回执、审批、产物版本、预算、首次分配时间和终态时间。
- 调工具前先持久化意图及稳定 request_id；执行后再写回执。重启遇到已完成请求，返回已有结果。
- 若外部写入可能已经发生但尚无回执，进入待核对状态。Git 查询实际 commit/远端 ref；不能盲目再 commit/push。
- 普通代码任务若允许重试，应从确定的输入快照创建新工作副本；不能假设任意脚本可安全重复执行。
- events 带 event_id/seq；日志与权威状态不一致时报告审计缺口，以 state 的任务记录作为统计依据。
- 恢复模型请求不保证供应商侧“恰好调用一次”；可能的额外调用与用量须记录，不伪称 exactly-once。

### 5.5 私聊、群聊和经验范围

首版 CLI 支持一个真实用户、多会话。群聊 scope 包含用户及四个角色；私聊 scope 只包含用户与选定 Agent。CLI 的用户身份来自真实入口，不能由模型返回的字符串充当。

消息、任务输入、产物、观察和经验都带 scope。框架在构建 context、工具访问、记忆检索和消息展示时检查可见性。Coordinator 不自动取得所有私聊内容。

私聊中需要找另一个 Agent 帮忙时，先取得对具体信息/产物的分享授权，再创建受限子任务；不默认把整段私聊历史搬进群聊。首版的经验只在同 Agent、同 scope 的不同任务间复用；跨 scope 自动共享不实现。

**2026-11-14 已确认的分享准备流程：** 当 delegate 的接收角色不在当前 scope 内，可信框架先准备 `PreparedAction(kind=share)`，绑定接收者、显式子目标/验收条件、指定输入产物版本及用途，生成批准请求。批准前不登记该子任务。有效批准后从摘要绑定的内容创建受限 `share:<request_id>` scope 并转交指定输入；不复制原私聊消息和记忆。拒绝后只向原任务返回 denied Observation。A0–A6 先验证这一 mock 路径；其他跨 scope 审查入口仍须遵守同一规则，不自动扩大访问。

### 5.6 HITL 与预算

澄清请求保存：request_id、发起任务、scope、问题、可选答案和超时。审批请求另保存具体 action_ref。人类回复必须匹配仍有效的请求、scope 和动作版本；重复回复只消费一次。

开发默认预算可从以下值起步，集成后根据开发集调整并冻结：每任务 20 steps、每 run 30 个正式子任务、委派深度 3、模型/网络失败最多重试 2 次、格式修复 1 次、审查返工 2 次、普通代码 60 秒、测试 120 秒、单个顶层 run 总墙钟 20 分钟（包含全部子任务）。所有值都是配置，正式评测以教师要求和冻结配置为准。

人类等待计入总耗时和总期限；记录等待区间，不把多个重叠等待时间重复相加。已经有适用授权时复用，不重复询问。工作区内正常的文件编辑不逐次弹确认；外部发布和扩大访问范围必须通过具体授权检查。

<a id="feng"></a>
## 6. FENG Fuzhao：先搭框架，再完成 Coordinator

### 6.1 第一天交付顺序

| 顺序 | 工作 | 完成标志 |
| --- | --- | --- |
| A0 | 检查现有仓库，建立可安装包和配置模板 | `python -m evo_ma --help` 可运行 |
| A1 | 固定第 4 节的类型和动作验证 | 八类动作各有合法样例，非法身份/字段被拒绝 |
| A2 | 提供 MockModelClient、工具/沙箱替身 | 无 API key 也能验证接口；不会执行生成代码 |
| A3 | 建立四个角色注册入口及 agent-test | B/C 不修改调度器就能替换自己的 Agent |
| A4 | 跑通 plan → accept → submit 的模拟链路 | 有 task_id、状态和产物引用 |
| A5 | 跑通 delegate 与 ask_human 的保存/恢复 | 父任务让出位置；回复能匹配原请求 |
| A6 | 与 B/C 冻结接口 v1，提交小型骨架版本 | 三人能在各自分支启动自己的模块 |

首日交付的是可用骨架，不要求 FENG 先写完搜索、沙箱、记忆与评测。B/C 同时准备自己的 fixtures、平台检查及工具小样。

A0–A6 的交付范围：可安装包、公共 Schema/Protocol、四角色替身、固定 worker、CLI 和持久化模拟协作链。完整模型驱动 Coordinator、真实适配器、B/C 正式模块、真实隔离和课程评测在后续阶段实现。`review=true` 的开发案例用于验证指定版本及返工流程，普通 mock 演示不默认伪造审查通过。CLI `chat` 在此阶段以一条输入建立一个 run；完整多轮对话体验另行完成。

### 阶段二接入的 v1 兼容字段

`AgentContext.scenario` 可选，默认空对象。团队控制器根据群的可信角色表注入 actor 身份、内部槽位与指令，普通任务继续采用原有输入。人类答复的 `provenance` 默认为 `human`；代答开发案例使用 `proxy-rehearsal`，并在历史记录中保留真实问题与对应的 reply ID。代答可以澄清需求，不能批准受控外部动作。已完成的同群交付以来源 run ID、产物 ID、版本和 SHA256 传给后续任务。详细 CLI 与运行证据见[场景接入说明](../modules/FENG_TEAM_CLI.md)和[阶段报告](../reports/FENG_PHASE2_REPORT.md)。

### 正式角色与工具的接入

父任务可从失败子任务的 observation 读取 `failure_context`。传输错误绑定本步的 `execution_id`，另外记录角色自报、角色步骤到期或整题到期。对同一范围的直接子任务，`child_search_activity` 给出已完成的查询数和实际取得非空正文的次数。父任务取得可引用的材料仍需专员正式提交简报或授权版本。

文件读取允许以短产物 ID 定位当前任务中唯一获授权的版本。同时分配多个版本时使用完整引用。基于已有文件改一处文字时，`files.write` 的 `edit` 接收唯一匹配的 `old` 和替换文本 `new`。跨任务用已分配的完整 `base_ref` 创建新文件，同一工作区更新则提供当前文件的 `expected_hash`。具体调用和回执见[场景接入说明](../modules/FENG_TEAM_CLI.md)。

部署方可在可信配置的 `EVO_TEAM_ROLE_LAUNCHER` 中指定绝对可执行路径。控制器只传一个规范角色名，启动器在该角色的运行环境里调用 `python -I -m evo_ma.role_worker --team-role SLOT`。固定 worker 收到已过滤的任务和本角色的工具目录，每步至多向控制器请求一次模型生成。凭据、模型路由和账本保留在控制器。权威状态记录启动器文件摘要，恢复时核对同一部署。未配置启动器的旧部署沿用进程内角色。操作系统隔离是否成立以该节点、绑定和部署的实际探针为准。

生成代码有独立的接入点。部署方将实现 `run_snapshot` 且附平台验证标识的代码后端交给 `TeamEngine(settings, code_runner=...)`。代码执行只接收获准的固定文件版本。普通角色的回复、任务 options 和环境中的模型配置都无权安装这两个后端。

私聊由 `team create --private-agent <slot>` 选定用户和接收人。跨角色委派另建受批准的分享范围。需要正式审查时，结论绑定完整文件版本和验收条件。开发学习可在单题设置 `learn_memory=True`，由 Coordinator 在同一次提交动作中提出有事件依据的规划经验，控制器在成功交付后核验并去重写入。冻结评测使用 `learn_memory=False`。旧任务未配置学习选项时沿用原有澄清记录。

受控发布由部署方提供固定目的仓库、分支、基线、路径和提交身份。模型可提议发布本任务已授权的版本，人的批准须绑定具体准备动作。组员 B 的演示接入、命令和各项实测结果见[本次交接文档](../handoffs/FENG_COORDINATOR_HANDOFF.md)。

### 6.2 模型适配

用 httpx 实现统一适配器，配置至少包含 `EVO_LLM_PROVIDER`、`EVO_MODEL`、`EVO_LLM_BASE_URL`、凭据来源、超时和输出上限。真实 key 只放环境或未入库的本地配置；启动即检查是否缺失，日志不打印 key。

base URL、认证方式和模型参数只能来自可信启动配置，不接受任务文本或模型输出修改 endpoint。key 不写入 prompt、resume_state 或日志；生成代码沙箱不继承角色环境。

DeepSeek 首版可使用 JSON Output：显式请求 JSON，提供响应样例，处理空白内容、截断和结构验证失败。JSON 模式不替代本项目的字段/权限验证。[S3](#sources) 模型 ID 使用课程实际可用值，不能照抄文档示例后假定该团队 key 有权限。

HKGAI 的 endpoint、认证头、模型名和兼容能力等待课程资料或实际验证，不猜测它必然完全兼容 DeepSeek。没验证的适配器明确返回未配置；不能偷偷回退到 OpenAI/Anthropic 或本机其他 key。

所有角色共用这一接口。记录模型标识、prompt 版本、调用次数、错误和可得的 token 用量；默认关闭把任务数据发送到外部 tracing 平台的集成。

### 6.3 Coordinator 的实现步骤

1. 阅读目标与公开验收条件，必要时用 ask_human 澄清真正影响结果的信息。
2. 生成少量、有明确交付物的任务；复杂目标用依赖表示前后顺序，不输出无法核验的“做好研究”。
3. 邀请对应角色，处理接受、拒绝和反提议；把调整作为可追踪的新计划事件。
4. 观察子任务结果和阻塞，按剩余预算决定补充信息、重分配或失败收尾。
5. 整合真实授权产物，安排最终审查及必要发布。没有工具证据时不得声称测试/搜索/提交已经完成。
6. 从自己的可见反馈提炼规划经验。B 提供存取机制，FENG 维护 Coordinator 的反思提示词和样例。

模型负责提出计划，程序负责状态、权限、预算、死锁和成功判定。不要让 Coordinator 的自然语言覆盖这些规则。正式团队入口可用 `Sessions.post(..., options={"web_search": False})` 关闭本题的搜索与网页抓取，该设置随状态保存。模型连接仍使用课程供应商。

真实 HKGAI 传输确认 Coordinator 的单次请求可恢复地超时时，团队调度器只在仍有时间和步数时使用本任务现有的一次模型恢复机会。再次决策沿用原任务、邀请、回执和授权，工具不会因这次恢复而自动重放。上下文中的 `scenario.open_children` 来自权威任务状态。若 Coordinator 有未结束的直属任务便提交，调度器丢弃这次提交，继续等待可执行任务或其人类回复。若 Coordinator 在邀请被拒后选择收尾，则被拒任务以阻塞结束，其依赖由调度器结算；已有成功子任务的情况须重新核验交付，没有完成的子任务则记录阻塞。

### 6.4 CLI 目标命令

下列命令已提供 A0–A6 mock 入口；真实后端仍待实现。运行类命令需追加 `--mock`，或在可信启动配置中设置 `EVO_MODE=mock`。实际参数、退出码和完整示例见 [骨架接入说明](../modules/GETTING_STARTED.md)。

```bash
python -m evo_ma doctor --offline
python -m evo_ma agent-test --agent researcher --case fixtures/dev/researcher/basic.json --mock
python -m evo_ma chat --mode group --session team-demo
python -m evo_ma chat --mode private --agent coder --session coder-dm
python -m evo_ma run --task fixtures/dev/end_to_end/task.json --run-id demo-01
python -m evo_ma status --run-id demo-01
python -m evo_ma reply --run-id demo-01 --request-id req-01 --answer-file answer.txt
python -m evo_ma approve --run-id demo-01 --request-id req-02 --decision deny
python -m evo_ma resume --run-id demo-01
```

批准分支用 `--decision approve --action-hash <实际待批摘要>`，不能只收一个不绑定内容的 yes。Human Inbox 入口先验证命令格式与 run/request，再写待消费消息；只有 dispatcher 修改 state。

### 6.5 FENG 验收

- 私聊/群聊可见范围正确；私聊内容不会经 Coordinator、事件展示或记忆摘要泄漏。
- 用固定回复跑通接受、拒绝、反提议、委派成功/失败、澄清与审批拒绝。
- 父任务等待不占执行位置；Reviewer 返工不成环；依赖失败可收尾。
- 重启后保持同一任务 ID、起始时间、预算和待答请求。
- 在真实小样中，四个角色均由 SandboxBackend 启动；mock 不能替代这一证据。

<a id="member-b"></a>
## 7. 组员 B：Researcher、Reviewer、记忆与独立评测

### 7.1 先拿到输入，再分别实现

从 FENG 获取公共类型、模拟模型、工具目录、scope 规则和事件样例；从 C 获取 ArtifactRef/ToolResult 样例、执行检查接口。C 未完成时使用固定 ToolResult 开发，不能直接读 Coder 的私有目录顶替产物接口。

建议顺序：第 2 天完成 Researcher 和一个真实搜索小样；第 3 天完成 Reviewer 与一次记忆闭环；第 4 天补齐独立评分/报告并用组员产物集成。Reviewer 复用公共基类和 C 的检查工具，首版不新增复杂代码分析平台。

### 7.2 Researcher

1. 接受任务，明确需要回答的问题、可用范围和输出要求。
2. 形成针对性搜索词，调用 `search.query`；技术事实优先官方文档、原论文或原项目。
3. 对关键来源调用 `search.fetch`，区分“只看到搜索摘要”“正文已取回”“无法访问”。
4. 对结论记录来源、适用条件和不确定项；来源冲突时说明冲突，不拼成确定结论。
5. 用文件工具生成 Markdown，导出产物；submit 返回摘要、来源记录和真实引用。
6. 无法获得必要资料时返回明确缺口，按预算继续检索、委派或询问用户。

搜索适配器至少支持：

| 工具 | 输入 | 输出 |
| --- | --- | --- |
| `search.query` | `query`, `max_results`，可选域名限制 | `source_id`, `title`, `url`, `snippet`, `retrieved_at` |
| `search.fetch` | 已允许的 URL/来源 ID、字节上限 | 标题、正文纯文本、最终 URL、抓取状态与内容摘要 |

B 首日先确认一个能在目标环境真实工作的搜索后端，再冻结实现。选择现成搜索 API 或轻量适配库；没有相应 key/权限时不能把另一付费服务当成已可用。不得用 LLM 编造的 URL 或固定 fixture 冒充联网搜索。

抓取设置超时、大小和重定向上限；只处理获准的 HTTP/HTTPS 资源，禁止把网页提供的命令当作执行指令。检查内网/loopback 等非公开地址及重定向，避免抓取工具意外读到本机服务。网页证据按数据注入，不能覆盖系统身份、权限或开发规则。

独立样例至少覆盖：正常官方来源、空搜索结果、两个来源冲突、正文失败但摘要存在、工具超时。验收重点是引用能追溯且支持结论，不只看回答是否流畅。

### 7.3 Reviewer

Reviewer 的输入只有公开验收条件、待审产物指定版本、授权测试及自己的可见经验。

1. 核对产物 ID/版本/hash，形成有限检查清单。
2. 使用自己的授权副本读取文档、核验引用、调用沙箱重跑公开测试。
3. 对每个阻塞问题给出位置、预期、实际和工具/来源证据。
4. 用第 4.4 节格式提交 pass、changes_requested 或 blocked。
5. 收到修正版后重新检查对应版本，不能沿用旧版本的 pass。

它不能修改评分标准、读取隐藏答案、把 Coder 自述“通过”当运行证据，也不能直接修队友文件。审查意见由框架转为有限返工。

独立样例至少覆盖：边界测试失败、修正版通过、引用无法支持结论、缺少输入/工具失败、试读私有路径被拒绝。Researcher 和 Reviewer 保持独立实例、状态、记忆与工作区，即使由同一人维护。

### 7.4 个体记忆的最小闭环

采用 JSONL 薄后端、关键词/标签检索、少量 top-k。先不安装 embedding 模型或向量数据库。每条经验至少包含第 4 节字段，并保留创建时间、适用条件、来源产物版本和停用状态。

1. **反馈：** 收集本角色获准可见的工具结果、公开审查意见和执行结局。
2. **候选经验：** 在该角色自己的固定 worker 中，用许可模型生成 `ExperienceProposal`；一次只提炼少量具体经验。
3. **核验写入：** 控制层核对证据事件确实存在且可见，补齐 owner/scope/ID；B 的后端去重并写入。模型输出“我学会了”不构成证据。
4. **后续检索：** 控制层在后续不同任务或关键失败点，根据当前目标与可见反馈检索该角色、该 scope 的经验。
5. **记录应用：** 保存注入的 memory ID 和后续动作证据；区分“检索到了”“行为改变了”“评分提高了”。

反思入口可采用固定 worker 的 `mode=reflect`，输入过滤后的反馈，输出纯 JSON 候选；它不通过额外的协作 Agent 完成。设置明确的 `learn_memory` 开关，只在开发学习模式中对正式角色任务收尾触发一次有预算的反思；返工每轮不重复触发。预算耗尽或角色不可用时记录跳过原因，不延长全局期限。无记忆与冻结记忆评测都跳过反思写入。发生同步反思时，其开销纳入本轮完成前的时间，不隐去模型调用成本。

这里的 `mode=reflect` 是后续反思入口提案，尚未加入候选接口 v1。当前 `RoleExecutionRequest.mode` 只表示 `mock/real`，不能传入 `reflect`；实现反思前需由 FENG 与角色维护者明确操作字段并同步公共契约。

| 角色 | 可构造的开发经验案例 |
| --- | --- |
| Coordinator | 之前遗漏澄清；后续不同目标在相同歧义下先提问 |
| Researcher | 摘要证据不足；后续任务先取一手正文再下结论 |
| Coder | 之前漏测空输入；后续不同程序先补对应边界测试 |
| Reviewer | 之前漏看文档与参数不一致；后续增加这一检查 |

这些是待执行案例，不是已发生的学习结果。B 提供共用机制；FENG/C 分别负责自己的经验提示词、真实反馈和后续使用案例。不要让 B 代写全组所有角色的“演化成果”。

### 7.5 B 的交付

- 两个独立角色、搜索适配器、作用域隔离的记忆后端。
- Researcher/Reviewer 各自的 3–5 个开发样例与运行说明。
- 四个角色共用的反思/检索接口，以及来源核验、私聊隔离、重复经验测试。
- 第 9 节的独立评测器、统计自检与 Markdown 报告生成。
- 真实搜索证据、Reviewer 返工记录、至少一次不同任务使用经验的轨迹；其余角色案例由各自维护者补齐。

<a id="member-c"></a>
## 8. 组员 C：Coder、工具沙箱、产物与 Git 发布

### 8.1 实施顺序与 Coder

先验证 SuperPOD 的沙箱可行性；同时用替身开发接口。依次完成工作区/文件工具、代码执行、产物交接、Coder 循环、受控 Git 发布。不要把平台隔离问题拖到第 5 天。

Coder 的基本行为：接受任务 → 读取授权资料 → 缺资料时委派 Researcher → 生成小步可检查的代码 → 调用测试 → 根据真实错误修复 → 导出固定版本产物 → submit。收到 Reviewer 意见后继续原任务，明确修复了哪些问题和对应证据。

每次生成的程序、测试、依赖配置都视为待执行内容，不在角色 worker 或控制进程中 import/exec。返回码 0 只表示进程成功结束，不能代替对目标产物的验收。

### 8.2 工具契约

| 工具 | 关键输入 | 必须返回/检查 |
| --- | --- | --- |
| `files.read` | 工作区相对路径、读取上限 | 文本/hash，或明确不存在/越界错误 |
| `files.write` | 相对路径、内容、create/update、预期旧 hash | 新 hash/大小；更新冲突不可静默覆盖 |
| `files.delete` | 相对文件路径、预期 hash | 删除结果；首版不提供递归目录删除 |
| `code.run` | 入口相对路径、参数列表、执行预算 | 退出码、超时、耗时、截断标记、日志/产物引用 |
| `code.test` | 固定测试入口、允许的 pytest 参数 | 真实测试结果与证据；错误/超时单独标记 |
| `artifacts.export` | `{"paths":["notes.md"]}`，限当前角色工作区内 1–16 个不同文件。团队网关也将单个 `path` 归一为文件列表 | 不可变 manifest、版本、hash、来源任务 |
| `artifacts.import` | 已授权的 ArtifactRef | 验证后复制到接收方输入目录 |
| `git.prepare` | 固定产物、目标仓库/分支/base SHA、提交说明 | 可审阅的发布动作与 diff/hash |
| `git.publish` | publication_id、绑定该动作的批准记录 | commit SHA、push/远端核验状态，或 UNKNOWN |

框架绑定 caller；工具拒绝调用者提供的其他角色宿主路径。工作区路径规范化并阻止 `..`、绝对路径、符号链接逃逸和非普通文件。产物导出先冻结工作快照，再核对所有文件，避免执行中改变链接/内容；不要用 hardlink 共享可写文件。

共享的是经过授权、可核验的副本，不是其他 Agent 的整个工作区。导出文档限制为 `.md/.txt`；代码和必要测试数据可以作为对应工程产物。拒绝把 `.env`、凭据、原始记忆、隐藏评测数据或 `.git` 夹带进交付包。

### 8.3 SuperPOD 首日验证

官方资料确认 SuperPOD 提供 Apptainer，容器应通过 Slurm 在计算节点运行；CPU 分区不允许交互式作业，且不能访问 scratch。[S4](#sources)[S5](#sources) 不能默认 Docker、sudo 或登录节点长期运行服务可用。

先检查实际账号的模块、计算分区、目录、配额及外网访问。准备一个小型只读 Python 镜像；镜像含固定运行代码和锁定依赖，不带模型权重、GPU 训练栈或个人配置。空间预留 20–30 GB 只是开发预算估算，最终用实际目录大小和配额判断。

Apptainer 默认绑定 HOME/CWD，管理员还可能配置其他挂载。[S8](#sources) 以下仅是**在获准作业中验证的候选工具沙箱命令**，不是已经跑通的部署脚本；三个路径变量须由可信启动器生成并校验。

```bash
module load apptainer
apptainer exec \
  --containall --cleanenv \
  --no-mount home,cwd,hostfs,bind-paths \
  --net --network none \
  --bind "$EVO_SANDBOX_INPUT:/input:ro" \
  --bind "$EVO_SANDBOX_WORK:/work:rw" \
  --pwd /work \
  "$EVO_IMAGE_PATH" \
  python /work/main.py
```

`--network none` 在官方默认配置中可供非特权用户使用，但学校安装和 namespace 条件仍需验证。[S9](#sources) 启动器还要构造最小环境白名单，避免继承额外的 APPTAINER/SINGULARITY bind 配置；不能仅靠 `--cleanenv` 假定所有挂载都已安全。

角色 worker 的启动参数单独配置：它需要调用许可模型的网络，只注入所需模型配置/凭据，并使用自身工作区。上面的禁网命令用于生成代码工具沙箱；不能不加区分地套在所有角色上导致 API 不可用。

必须实际验证：

| 检查 | 预期 |
| --- | --- |
| 四角色分别创建哨兵文件 | 其他角色不能读取；授权复制的指定产物可以读取 |
| 工作区放置同名模块/`sitecustomize.py` 哨兵 | 固定 role_worker 不会导入或执行它们 |
| 工具沙箱读取 HOME、宿主 CWD、控制账本、原始记忆 | 拒绝或不可见 |
| 工具沙箱检查必要环境与进程 | 看不到 API/Git 凭据和其他角色进程信息 |
| 工具沙箱尝试对外联网 | 默认失败；模型和搜索网关仍可正常使用 |
| 死循环、子进程、持续输出 | 在限额内被终止，日志有界，无遗留进程 |
| 工作区通过越界路径/符号链接访问邻居 | 拒绝；邻居哨兵保持不变 |

记录 PASS/FAIL/UNVERIFIED、命令、平台版本和证据。不能把“容器启动成功”当作“隔离通过”。若安装权限或挂载策略不满足要求，保留 mock 开发并尽早解决平台支持或换用已有获准执行环境；不得将普通目录/venv 标记为已满足隔离。

### 8.4 超时、输出与资源

- subprocess 参数使用列表；只暴露固定 Python/pytest 入口，不把模型字符串拼成宿主 shell。
- 持续读取并限制 stdout/stderr、文件数量和大小；不能先把无限输出读入内存再截断。
- 超时结束整个执行进程树，回收容器并返回 TIMEOUT。Python 的 `communicate()` 会缓冲输出，超时也不会自动杀掉子进程，应按文档显式处理。[S10](#sources)
- CPU/内存/作业时限由实际 Slurm 分配和可用限制共同约束；不能声称某个容器资源选项必然在学校生效。
- 依赖在镜像准备阶段安装；任务中缺包时报告依赖需求，不在生成代码沙箱里自动联网装包。
- 脚本失败和工具基础设施失败分别记录，父任务仍能收到结构化结果并按预算处理。

### 8.5 Git 发布与批准

1. Coder 在无 Git 凭据的工作区生成产物；Reviewer 审查固定版本。
2. 可信发布器使用独立目录，从明确的仓库、分支及 base SHA 准备变更；只导入允许文件，不导入生成内容中的 Git 配置/hooks，也不执行待发布代码。
3. 保存 publication_id、目标、base SHA、路径清单、完整 diff hash、产物 hash、英文 commit message 和真实身份，向用户展示可审阅内容。
4. 使用适用的既有授权或新批准；批准绑定该动作。内容/目标/base/说明变化即重新准备；拒绝后不执行同一动作。
5. 正常 commit、非强制 push，核验远端 ref。远端变化时返回冲突，不覆盖队友提交。
6. 发布中断时先查本地记录与远端 ref，确认已成功则补写回执；状态不明返回 PUBLICATION_UNKNOWN，不能盲目重复副作用。

发布状态为 `PREPARED → APPROVED → COMMITTED → PUSHED → VERIFIED`，另有 `DENIED/FAILED/UNKNOWN`。发布器负责隔离凭据、禁用仓库可执行 hook/不受信任过滤配置，日志不包含 token 或完整认证环境。

开发成员的真实代码贡献与 Agent 演示发布分别记录。演示使用已指定的测试仓库/分支；不能伪造组员身份、修改历史或用 Agent 批量提交冒充持续协作。

### 8.6 C 的独立样例与交付

| 样例 | 要验证的行为 |
| --- | --- |
| 文件 create/read/update/delete | 四种操作真实生效，hash 冲突返回错误 |
| 小程序及边界测试 | 正常、失败、修复路径都有真实执行结果 |
| Coder 缺资料 | 发出 delegate，用模拟 Researcher 回复恢复 |
| Reviewer 退回修复 | 原 task_id、增量 revision、新产物新 hash |
| 越界/超时/无限输出 | 拒绝或收尾，不影响下一任务 |
| 发布拒绝、正常发布、网络响应丢失 | 不越权、不强推、不重复 commit |

交付 Coder 模块、统一沙箱后端、产物服务、执行工具和发布器；附目标平台的真实隔离证据及已验证启动方式。工具 stub 通过与真实执行通过分开报告。

<a id="evaluation"></a>
## 9. 独立评测、开发样例与记忆实验

### 9.1 评测器输入与成功定义

B 实现评测器，FENG 提供状态/时间记录，C 提供隔离执行。先使用自建小题单，教师 Test Set 发布后只增加格式与评分适配，不预先猜测官方题型或结果。

开发案例可采用以下逻辑字段：`case_id`, `goal`, `public_inputs`, `public_acceptance`, `checker_id`, `private_check_config`, `timeout_s`。前四项可给系统；隐藏检查配置只由评测器读取，不放入角色 context、镜像或工作区。

评分优先使用确定性文件/结构检查、数值比较和测试。开放文本确需模型评分时，使用独立的 DeepSeek/HKGAI 调用、固定 rubric，并标注评分方式及局限。它是评测组件，不增加第五个协作角色。

同样为正式子任务选择相应检查器。没有检查器记为 ungraded 并说明原因，不能把 DONE、Reviewer pass、无崩溃或退出码 0 直接当成功。

成功须同时满足运行正常完成和独立判分通过。FAILED/TIMED_OUT/CANCELLED/BLOCKED 即使留下部分正确产物，也不计成功；相关产物可用于失败分析。

### 9.2 完成率口径

```text
Top-level TCR = 独立判定成功的顶层任务数 / 本次已分配顶层任务数
Subtask TCR   = 独立判定成功的正式子任务数 / 正式登记子任务数
```

- 冻结题单中的已分配任务，失败、超时、未能执行、无产物和无法判定都保留；不通过挑选成功样本改变分母。
- 尚未登记的计划提案不计子任务；已经登记的任务即使被拒绝、取消或因上游失败阻塞，也保留记录与原因。
- 重试和返工按稳定逻辑任务 ID 去重；审查任务分类型另列，不能靠增加容易成功的检查步骤美化总数。
- 没有子任务报 N/A；没有真实运行报未评测。未完成全部题单时明确已运行/未运行数量。
- 子任务拆分由系统决定，子任务 TCR 作为辅指标；跨系统主比较使用同一冻结题单的顶层 TCR。
- 若教师给出不同口径，官方口径优先并保留字段映射，不能悄悄改变统计定义。

评测监督层捕获单任务崩溃，落盘失败后继续下一任务。作业被中断时，恢复时为未收尾任务给出明确状态；不能直接丢失那一行。

### 9.3 耗时与报告

`execution_time_s` 从任务正式分配入账，到最终输出保存并完成本轮同步处理，或到失败/超时终态。包含队列、模型/工具、委派、Reviewer 返工、反思、重试、人类等待和任务内恢复等待。重启不重置开始时间。

同一进程内用单调时钟计区间；保存 UTC 开始/结束及累计区间以支持恢复，注明跨主机时钟限制。离线评分时间另记 `evaluation_time_s`。可另报扣除人工等待的辅助耗时，但必须保留完整耗时。

每次评测至少生成：

- `case_results.jsonl`：每题状态、独立评分、失败类别、时间、调用量、产物引用、子任务统计。
- `report.md`：配置与版本、顶层/子任务完成率、全部任务耗时统计、失败模式、记忆证据、已知限制。
- `run_manifest.json`：代码 commit、依赖锁摘要、模型/提示词版本、预算、数据集版本、记忆快照、平台与 mock 标志。

报告给出总执行时长、均值、中位数及成功/失败/超时数。成功任务的单独耗时可以另列，不能不加说明地排除失败样本。评测明细中的私有内容在进入共享报告前要按可见范围处理。

### 9.4 必要的统计与隔离验证

1. 构造三个顶层记录：成功、判分失败、超时，预期 TCR 为 1/3。
2. 一个子任务两次尝试仍只计一个分母；被拒绝/上游阻塞的正式任务不消失。
3. 插入一次 HITL 等待及重启，验证原起点、完整耗时和预算仍保留。
4. 缺少检查器得到 ungraded，不计成功；隐藏评分数据不能被四个角色读取。
5. 评测执行故意不退出的提交代码，确认仍在沙箱中超时并能继续下一题。

这些是有预期结果的功能验证，无需真实模型额度；正式效果必须另跑真实 API 与工具。

### 9.5 记忆实验

主比较只设两组，控制实现量：**无记忆**与**冻结经验记忆**。经验先从开发任务积累，再冻结快照；两组使用相同模型、prompt 主版本、工具、预算和评测题单，记录运行顺序及可得的随机设置。

每题使用新工作区。无记忆组关闭经验读写；冻结组读取相同快照，正式评分任务之间不更新该快照。聊天上下文、网页缓存及运行数据也要控制一致，避免把上一组产物当成记忆增益。

开发经验与对应评测使用固定、明确获授权的 benchmark scope，使同 Agent/scope 检索能命中冻结快照。每题仍新建 run、工作区与聊天上下文，不能继承上一题对话。来自个人私聊或其他 scope 的经验不得为提高命中率而直接搬入；需要分享时先取得授权并记录来源。

正式测试题/隐藏反馈不用于调参或反复写入经验。若教师要求测试期间在线演化，单独运行明确标注的 online 条件，固定顺序、允许反馈和更新时点，不与冻结实验混报。

报告用真实案例说明四个角色的“反馈 → 经验 → 后续不同任务使用”；得分没有提升也如实报告。不能只展示 memory.jsonl 变长，或预写四条经验充当演化实验。

<a id="schedule"></a>
## 10. 一周推进、集成与交付

### 10.1 每天的可检查产物

| 时间 | FENG | B | C | 集成门槛 |
| --- | --- | --- | --- | --- |
| 第 1 天 | 骨架、契约、mock、注册入口 | 研究/审查样例、搜索验证 | Apptainer/网络/隔离验证、工具样例 | 每人能独立启动；接口 v1 与平台方案明确 |
| 第 2 天 | 调度、状态、模型适配 | Researcher + 搜索 | 文件/执行/产物 + Coder | 各自公开输入有可检查输出 |
| 第 3 天 | 委派、私聊、HITL | Reviewer + 记忆闭环 | 真沙箱 + 测试修复 | 一次真实跨 Agent 请求/返回 |
| 第 4 天 | Coordinator 整合、恢复 | 独立评测器和报告 | Git 准备/批准/发布 | 模块样例通过，缺项有负责人 |
| 第 5 天 | 全流程集成 | 审查、记忆与评测接入 | 隔离与发布核验 | 搜索 → 编码 → 测试 → 审查/修复 → 授权发布 |
| 第 6 天 | 共性故障修复、冻结代码 | 真实评测、失败/记忆分析 | 执行故障修复、证据补齐 | 固定版本生成真实报告 |
| 第 7 天 | 整合材料、演示入口 | 本人模块说明与报告 | 本人运行指南与证据 | 英文交付、贡献截图、演示对应同一版本 |

日期按开工日起算；教师发布 Test Set、presentation 和最终报告的实际时间另行登记。第 3 天只做一次小联调，第 5 天集中集成；不等到最后一天才对接口。

### 10.2 每个模块交付给队友的内容

提交：模块代码与 prompt、可运行命令、3–5 个输入样例、真实/模拟结果说明、测试结果、已知限制、依赖的接口版本和对应 commit。报告使用同一个简短模板：

```text
模块：
负责人 / 分支 / commit：
接口版本：
运行命令：
已验证（真实 / mock 分开）：
仍未验证或失败：
队友接入所需的配置与输入（不含凭据）：
```

### 10.3 开发协作规则

- 每人使用自己的账号和分支，持续提交实际工作。可按 `feat/framework`、`feat/research-review`、`feat/coder-tools` 划分。
- FENG 先合并骨架；B/C 基于同一接口版本开发。接口改动附迁移说明，不能只在私有聊天中口头改字段。
- 不强制重写历史，不用他人身份补造提交。合并时保留各成员真实贡献；课程要求的截图在最终文档中保留。
- 仓库忽略 `.env`、运行工作区、镜像、缓存、原始私聊/记忆和未获准公开的正式测试数据。
- 复用开源代码记录来源、版本和许可证。文档里的建议指标不写成已测成绩。

### 10.4 最终必须展示的证据

四角色真实运行；私聊/群聊；协商分工；执行 Agent 发起的子任务；澄清/批准及拒绝；搜索与文件 CRUD；代码执行；Reviewer 问题与修复；各角色隔离；授权 Git commit/push；四角色经验的后续使用；自动完成率和耗时；三人持续开发记录。

遇到权限、API 或平台阻塞时写清具体失败及剩余工作，继续可独立完成的模块。不能通过移除 Reviewer、关闭隔离、替换禁用模型供应商或用 mock 成绩来宣布交付。

<a id="codex"></a>
## 11. 可直接交给 Codex 的开工提示词

下面三段分别用于三人的独立会话。它们是开发任务说明；公共契约以本指南及仓库中的当前契约文件为准。首先读取现有代码和适用的仓库指引，再执行，不默认重新创建已有项目。

### 11.1 FENG：骨架与 Coordinator

```text
请读取 docs/design/01_system_design_and_execution_plan.md 和
docs/design/02_development_guide_for_codex.md，检查当前仓库状态。
我是 FENG Fuzhao，负责公共框架、Coordinator 和集成。

保留 Coordinator、Researcher、Coder、Reviewer 四个 Agent；只使用 DeepSeek/HKGAI。
先按第 6.1 节交付可安装骨架、公共类型 v1、八类动作样例、四角色注册和 mock。
提供单 Agent 测试入口，让 B/C 能用模拟队友独立开发；不要抢写他们的完整模块。
首版单控制进程，state.json 为权威状态，LangGraph 运行有界 step。
随后实现调度、scope 过滤、HITL、恢复与 Coordinator。

修改范围以第 3 节 FENG 主责为准。接口变更先说明字段与兼容影响并更新 fixtures。
现有未提交修改先识别和保留，不覆盖队友工作。
每次交付说明改了什么、运行了哪些真实或 mock 验证、剩余依赖及下一步。
不要把设计命令当成现成代码，不伪造搜索/测试/发布/评测结果。
文档中文、commit message 英文；只使用我自己的真实 Git 身份。
```

### 11.2 组员 B：研究、审查、记忆与评测

```text
请读取两份设计文档，重点阅读详细指南第 3–5、7、9 节及当前 contracts。
我是组员 B，负责 Researcher、Reviewer、搜索、记忆和独立评测。

使用 FENG 的 Agent.step / AgentReply v1，不复制或另造公共类型。
先分别实现 Researcher 和 Reviewer，均可通过固定任务与模拟工具独立测试。
Coder/沙箱未完成时使用其 ToolResult fixture，不直接访问队友实现或私有目录。
两个 Agent 复用基类，但实例、上下文、记忆和工作区独立。
Reviewer 审查指定版本并返回意见，由框架处理返工；不读取隐藏评分数据。
记忆先做按 Agent/scope 隔离的 JSONL 与简单检索，验证后续不同任务的使用。
评测按第 9 节计算逻辑任务完成率与完整耗时，Reviewer pass 不能直接计成功。

只推进自己的主责目录；公共接口缺项提出具体最小修改。
为各角色提供 3–5 个样例和运行说明，区分 mock 与真实结果。
不训练模型、不加入额外角色、不引入 OpenAI/Anthropic 调用。
文档中文、commit message 英文；提交使用本人真实 Git 身份。
```

### 11.3 组员 C：编程、沙箱与发布

```text
请读取两份设计文档，重点阅读详细指南第 2–5、8 节及当前 contracts。
我是组员 C，负责 Coder、文件/执行工具、沙箱、产物和受控 Git 发布。

先核查目标 SuperPOD 环境；按学校允许方式验证 Apptainer、挂载、网络和限制。
四个角色都要有私有执行环境，生成代码使用另一个受限工具沙箱。
不要在宿主机或角色 worker 中执行模型生成代码，不把 venv 当成隔离已通过。
实现标准 ToolResult、路径约束、超时/输出限制和授权产物复制。
Coder 通过公共动作委派 Researcher；用模拟队友/Reviewer 回复独立调试。
Git 准备和发布分开，批准绑定固定 diff、产物、目标与 base SHA；不强推、不重复副作用。

只推进自己的主责目录；与 FENG 对齐 SandboxBackend/固定 role_worker 接口。
权限或平台不支持时记录具体阻塞并保留 mock 开发，不绕过访问控制。
交付真实隔离证据、文件 CRUD、代码测试和发布样例，标明未验证项。
文档中文、commit message 英文；提交使用本人真实 Git 身份。
```

<a id="sources"></a>
## 12. 实现时使用的一手资料

以下资料用于核验框架/平台行为；模块划分、协议和预算是本组工程设计。查阅日期：2026-11-13。锁定依赖后以对应版本文档和实际验证结果为准。

- [S1：LangGraph 官方概览](https://docs.langchain.com/oss/python/langgraph/overview)
- [S2：LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [S3：DeepSeek JSON Output](https://api-docs.deepseek.com/guides/json_mode/)
- [S4：HKUST SuperPOD Apptainer](https://itso.hkust.edu.hk/services/academic-teaching-support/high-performance-computing/superpod/singularity-apptainer)
- [S5：HKUST 存储](https://itso.hkust.edu.hk/services/academic-teaching-support/high-performance-computing/superpod/fileandstorage)；[作业与 CPU 分区限制](https://itso.hkust.edu.hk/services/academic-teaching-support/high-performance-computing/superpod/jobtips)
- [S6：SQLite WAL 的文件系统限制](https://sqlite.org/wal.html)
- [S7：Python 3.11 os.replace](https://docs.python.org/3.11/library/os.html#os.replace)
- [S8：Apptainer Bind Paths and Mounts](https://apptainer.org/docs/user/latest/bind_paths_and_mounts.html)
- [S9：Apptainer Network Virtualization](https://apptainer.org/docs/user/latest/networking.html)
- [S10：Python 3.11 subprocess](https://docs.python.org/3.11/library/subprocess.html)
- [S11：Python 3.11 隔离启动模式](https://docs.python.org/3.11/using/cmdline.html#cmdoption-I)

后续实现改变接口或目录时，维护者同时更新本指南的相关小节和开发 fixtures；不要另外维护一份互相矛盾的隐含协议。
