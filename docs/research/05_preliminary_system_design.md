# 候选系统设计、评测口径与开发计划

> 版本说明（2026-11-12）：本文件恢复为中文，保留 2026-10-26 的预研快照。后续文献与版本变化见 [11 月调研更新](06_research_update_2026-11-09.md)；正式实施建议以 [系统设计与执行文档](../design/01_system_design_and_execution_plan.md) 为当前讨论稿。

- **整理署名**：FENG Fuzhao
- **日期**：2026-10-26
- **阶段**：项目预研；以下均是供小组讨论的设计，尚未实现或测试。

## 1. 建议先验证的最小系统

采用 Python 后端、CLI、可持久化任务状态、显式消息协议，以及每 Agent 独立运行环境。候选编排组件为 LangGraph，备选为 CAMEL Workforce；二者的功能依据与差距见 [框架预研](04_open_source_frameworks.md)。

初始角色建议为 Coordinator、Researcher、Engineer、Reviewer。角色共享课程允许的 LLM backbone，差异来自职责、工具、权限、私有记忆和执行上下文。Coordinator 本身也作为 Agent 使用独立 sandbox；宿主的确定性路由/工具代理属于可信控制层，不让模型任意读取宿主文件。

| 模块 | 职责 | 必须自己明确的边界 |
| --- | --- | --- |
| CLI 与消息网关 | 私聊、群聊、查看任务、回答澄清和审批 | 实际用户身份、群成员、消息可见范围 |
| Coordinator Agent | 根据高层目标生成任务图，协商分配，有限重规划 | 不能独占所有委派能力；worker 也可发起子任务 |
| Researcher Agent | 搜索、抓取文本、核验来源、生成引用 | 只有自身及获分享的任务/材料可见 |
| Engineer Agent | 读写文件、编写/运行代码、修复失败 | 独立容器及私有卷，或等价的操作系统隔离；工具资源受限 |
| Reviewer Agent | 检查交付条件、请求必要修复、形成验收证据 | 可看获分享的产物；不访问其他 Agent 私有轨迹 |
| 每 Agent 的记忆服务 | 保存实际观察、执行轨迹和派生经验 | 身份/会话权限、版本与证据来源 |
| 工具与审批代理 | 执行许可工具、核验关键动作审批、导入/导出产物 | 权限由真实身份和策略赋予，不能由模型自报 |
| Evaluation harness | 接入任务、记录完整运行、独立评分、汇总指标 | 保留答案与评分程序不暴露给运行中的 Agent |

通用协作协议可借鉴 AgentVerse/Magentic-One，结构化交接借鉴 MetaGPT；学习闭环借鉴 Reflexion/ExpeL。这里是工程组合建议，不声明新算法贡献或已优于原系统。

## 2. 消息、任务与协商协议

### 2.1 私聊与群聊

建议消息对象包含 `message_id`、`run_id`、`conversation_id`、`scope`、`sender_id`、`recipient_ids`、`task_id`、`parent_task_id`、`message_type`、`content`、`artifact_refs` 和时间戳。

`scope` 区分私聊、群聊和任务交接；`message_type` 区分提问、计划、委派、接受/拒绝、结果、失败和审批请求。实际发送身份由网关注入，拒绝模型伪造其他 Agent 或人类身份。路由层先鉴权，再生成对接收者可见的上下文。

私聊内容既不能直接广播，也不能绕过限制从长期记忆中检索后写进群聊。记忆项保留原始可见范围；共享须显式选择必要内容和接收者。同一 Agent 的不同会话也应检查 scope，避免私聊内容通过摘要自动传播。

### 2.2 自动分解与相互委派

Coordinator 根据任务生成依赖图，每个子任务至少包括目标、输入/产物引用、建议负责人、依赖、验收条件、截止/预算及失败处理方式。控制层验证依赖无环、所需工具存在以及预算有效。

worker 收到提议后返回 `accept`、`reject(reason)` 或 `counterproposal`，再写入任务账本。worker 也可调用 `delegate_task(target_agent, task_spec)`：例如 Engineer 请 Researcher 核验某个接口，Researcher 请 Engineer 对收集的文本做计算。返回必须关联父任务并保留验收记录。

限制最大委派深度、活跃子任务数、每任务尝试次数和总时间；相同任务的重复请求使用幂等 ID。建议先用较小的上限做开发验证，具体数值由额度和开发题决定。禁止以“所有 Agent 都发言过”作为完成标准。

### 2.3 运行状态与恢复

```mermaid
stateDiagram-v2
    [*] --> Planned
    Planned --> Negotiating
    Negotiating --> Running: accepted
    Negotiating --> Planned: counterproposal
    Running --> WaitingHuman: clarification or approval
    WaitingHuman --> Running: valid response
    WaitingHuman --> Failed: denied or timeout
    Running --> Verifying: artifact ready
    Verifying --> Running: bounded repair
    Verifying --> Succeeded: checks passed
    Running --> Failed: fatal error or budget
    Verifying --> Failed: retries exhausted
    Succeeded --> [*]
    Failed --> [*]
```

每次状态变化持久化；记录请求 ID、工具结果与已发生的副作用。恢复时复用已完成的工具结果，避免再次 push、再次删除或重复计费。父任务依赖未完成时保持等待状态，不伪造成功。

若外部动作已经成功而进程在结果落盘前崩溃，checkpoint 本身不能保证恰好执行一次。恢复应先通过 action ID、commit SHA 或远端状态核对执行结果，再决定是否重试；不具备幂等/状态查询能力的操作保留“结果待核实”状态并请求处理，不盲目重放。

## 3. HITL：让暂停成为工具执行前置条件

自然语言模型可以识别需求歧义，但关键动作权限由代码执行层判断。典型需要澄清的内容包括目标仓库/分支不明确、需求相互冲突、必要输入缺失。典型关键动作包括推送到远端、覆盖重要文件、删除保留产物等；一次明确的、范围受限的批准可覆盖其指定动作，具体课程策略待组内确认。

审批请求应显示目标、操作、具体文件或 diff、预期影响和有效范围。保存 `approval_id`、动作内容摘要或哈希、批准者、有效期/使用状态。恢复时验证动作与目标未变化；若重新规划产生了不同 diff 或分支，旧批准不自动沿用。

拒绝、超时或无法联系用户均须有终止/恢复策略。测试不仅检查“有没有问”，还应检查关键动作在批准前未发生，批准后只发生一次。LangGraph 提供中断和持久化机制，但这些动作级策略需要项目自行实现。[Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) · [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)

## 4. 每个 Agent 的执行环境和文件隔离

推荐按 `run_id + agent_id` 建立独立 workspace；每个 Agent 的长期记忆存放在仅供该 Agent 使用的持久卷。Agent runtime 和它发起的代码执行都处在该 Agent 的隔离边界内，不只把一段生成脚本扔进共享容器。

建议容器使用独立可写挂载、非特权用户、只读基础镜像及受限临时目录，设置 CPU、内存、进程数、执行时长和输出长度上限。禁止挂载宿主根目录、其他 Agent 私有卷或 Docker socket；Docker 控制由可信宿主代理负责。Docker 默认没有资源限制，具体部署配置必须显式设置并验证。[Docker 安全](https://docs.docker.com/engine/security/) · [资源限制](https://docs.docker.com/engine/containers/resource_constraints/)

文件工具既检查规范化路径，也处理符号链接等路径逃逸；但只检查路径不能限制任意 Python 的文件读取，所以还需要操作系统层面的边界。独立进程或不同目录本身不构成完整沙箱；普通容器也不是绝对安全保证，报告应明确实际隔离机制和测试范围。

外部搜索/抓取可以通过受控代理访问网络；模型 API 密钥、GitHub 凭据和 evaluator 私有数据不挂到可执行任意代码的 Agent 卷中。所有 Agent 通过身份受限的工具端点获得自己被允许的能力。

### 显式产物交接

Agent 通过 `export_artifact(path, recipients)` 提交要共享的文件，由代理生成带来源、版本和哈希的引用；接收者经授权 `import_artifact(ref)` 得到副本。每次移交只复制指定产物，不共享整个 workspace 或记忆库。Reviewer 在自己的环境中检查导入副本。

Git 修改可交付为针对已知基础版本的变更，再由发布工具应用、检查并推送。Git worktree 能辅助开发，但共享 Git 对象和宿主权限，不能单独当作 Agent 安全隔离。模型不应直接获得宿主 Docker/Git 凭据。

### 初期隔离验收建议

- A 在自身 workspace 成功读写，而读取 B 的私有 marker 失败。
- 私聊中提供的测试文本不会出现在其他 Agent 上下文或其可检索记忆中。
- 显式分享给 B 的产物可读，未分享版本不可读。
- 越界路径、符号链接、超时脚本和过量输出得到受控失败。
- 某 Agent 的进程崩溃不会删除其他 Agent 产物，也不会让 harness 丢掉该任务记录。

以上是计划中的检查，不是已经验证的安全结论。

## 5. 从执行经验到未来行为

### 5.1 三类状态分开保存

| 状态 | 用途 | 共享/更新方式 |
| --- | --- | --- |
| 任务内状态 | 当前消息、计划、依赖、工具结果 | checkpoint；只向有权限参与者提供 |
| 原始经验轨迹 | 保存该 Agent 实际收到和执行的事件 | 追加记录；用于追溯，不自动全部拼进 prompt |
| 可检索经验 | 提炼适用条件、建议行动、失败征兆与证据 | 验证后写入；版本化、可停用、受 scope 限制 |

经验条目建议包含 `experience_id`、`owner_agent_id`、`visibility_scope`、`source_task_ids`、`applicability`、`lesson`、`evidence_refs`、`validation_status`、`success_count`、`failure_count`、`version` 和时间戳。字段是本项目提案，不照搬成既有论文的算法定义。

### 5.2 最小闭环

1. Agent 执行任务，获得真实工具结果和可见验收反馈。
2. 成功或失败结束后，使用同一许可 backbone 总结一条有适用条件的候选经验；保留证据来源。
3. 根据可验证事实区分已支持的经验与仍待验证的推测；不将“我认为成功”直接标为成功经验。
4. 后续新任务先在本 Agent 有权限的经验中检索少量相关项，再生成行动。
5. 记录检索命中、实际应用位置与后续验证结果；出现反例时调整或停用旧版本。

第一版可使用 JSONL/SQLite 与关键词或 BM25 检索，避免依赖额外 embedding API。Reflexion 支持从语言反馈改进后续尝试，ExpeL 支持跨任务归纳与检索；本项目是否产生有效迁移必须自己验证。[Reflexion](https://arxiv.org/abs/2303.11366) · [ExpeL](https://arxiv.org/abs/2308.10144)

演示应选择不同实例但共享可泛化问题的任务，例如第一次因缺失参数触发测试失败后，未来相关任务会主动检查该参数。仅重复完全相同的题目并保存答案，不能支持“对未来任务能力改善”的结论。经过测试的代码技能库可参考 Voyager，但放在文本经验闭环稳定之后。[Voyager](https://arxiv.org/abs/2305.16291)

## 6. 工具层与统一 API

建议工具分为搜索/网页文本获取、私有文件 CRUD、Python 执行/测试、Agent 委派、人工澄清/审批、产物交接、Git 发布七组。工具结果返回结构化状态、输出引用、耗时和错误类型，而不是让模型从任意终端文本猜测是否成功。

所有 LLM 请求经过统一 provider adapter：普通对话、工具调用、反思、摘要、judge 和可选用户模拟都记录实际 provider/model、请求数、tokens 与延迟。DeepSeek 官方文档支持兼容 API，但工具仍由本地客户端实现和执行；格式正确不代表调用已成功。[官方入门](https://api-docs.deepseek.com/) · [Tool Calls](https://api-docs.deepseek.com/guides/tool_calls/)

HKGAI 的正式文档和密钥尚未取得；必须实测认证、工具 schema、结构化输出、流式返回、超时和限流。拒绝隐式回退到未许可的供应商。也不要把当前公开模型名写死成课程最终模型，最终以分配额度和教学配置为准。

Git 运行记录包括目标 repo、目标 branch、基础 SHA、变更列表、审批依据、commit author、commit SHA 和 push 后远端 SHA；只有远端确认后才记为 push 成功。分支冲突返回明确错误，不能自动 force push 覆盖协作者变更。

## 7. 自动评测设计

### 7.1 必报指标

> 历史口径提示（2026-11-14）：现行指南 §9.2 以正式登记的逻辑任务作为分母，OFFERED 后被拒绝的任务仍保留；只有尚未登记的提案不计数。下文保留早期设计供追溯。

定义任务总数为 N，任务 i 的外部验收通过且未发生致命失败时记 success_i = 1，其余为 0。

`Task Completion Rate = sum(success_i) / N × 100%`

分母包含全部已分配任务；运行超时、崩溃、预算耗尽或截至超时仍待人工回复的任务不能消失。区分正确完成、正常结束但内容错误、超时、工具失败和崩溃。开放式任务可用事先固定 rubric 加许可模型 judge，但标注其不确定性，并保留人工抽查条件；可自动验证的目标优先使用确定性检查。

同时报告 `Subtask Completion Rate`。运行时自主分解得到的子任务数量会因策略改变，因此该比例用于诊断，并记录分解版本、取消/被替代任务及原因。跨系统比较优先使用同一预定义验收里程碑，防止通过增加容易子任务抬高分数。MultiAgentBench 的里程碑与协作轨迹可作参考。[正式论文](https://aclanthology.org/2025.acl-long.421/)

本地开发口径建议为：`Subtask Completion Rate = 验收成功的逻辑子任务数 / 全部正式委派的逻辑子任务数`。以唯一 `subtask_id` 为统计单位，重试不新增分母；正式委派后的取消、替代、依赖阻塞、超时分别报告，并保留在总分母中。未被接受的分工提议不算正式委派；没有子任务时报告 N/A。最终如有官方统计口径，以官方为准并说明差异。

`Execution Time_i = final_output_or_terminal_time_i − assignment_time_i`

使用单调时钟测 elapsed time，并记录用于追溯的绝对时间。保留从任务分配到最终产物/终止的墙钟时间，包括人工等待；另报 human-wait、queue、API、tool 等分解。并行 span 不可直接相加当总耗时，重叠时间需明确说明。失败运行同样保留时间，超时报告超时阈值及终止原因。建议汇报全体运行与成功运行各自的均值/中位数及 tail latency，并给出样本量。

可额外记录 LLM 调用/token、工具失败、反思/检索耗时、重规划次数、重复委派和人工介入次数。反思若在最终输出之后进行，单独报告 post-task learning 时间，并纳入下一任务开始前的端到端连续运行开销；不能把演化成本藏在指标之外。

### 7.2 基线与记忆对照

| 条件 | 内容 | 回答的问题 |
| --- | --- | --- |
| Single-agent | 同一模型与工具，单 Agent 执行 | 协作收益是否抵消额外开销？ |
| Fixed workflow | 固定职责和交接顺序 | 动态协商与重规划是否必要？ |
| Dynamic / Cold | 自主分工，空记忆且不跨题写回可检索经验 | 动态协作的基础能力 |
| Dynamic / Frozen | 使用仅由开发题产生的固定记忆快照 | 过去经验能否迁移到新任务？ |
| Dynamic / Online | 同一快照起步，按固定规则持续更新 | 顺序学习的收益、成本和顺序敏感性 |

前两项属于预算允许时的诊断基线；必需项仍以课程评分规则为准。不同条件使用同一模型、工具、任务输入和事先设定的预算口径；记录预算配置及实际消耗。Online 的任务顺序预先固定，若用多个排列，每次恢复相同初始快照。若随机性无法完全固定，保留配置并做预算允许的重复，不将偶然单次优势写成稳定结论。

### 7.3 正式测试隔离

开发题用于调试、构建经验和选择配置；正式 Test Set 与标准答案不写入开发经验。评分进程及其答案在 Agent 沙箱之外；原始测试轨迹也不能跨条件互相泄漏。

Cold/Frozen 对每个新任务重置任务级消息、workspace 和任务缓存。Agent 可读的跨任务状态仅限该条件的初始记忆快照，Cold 快照为空；测试中产生的轨迹与反思可写入 Agent 不可读的 harness 审计区，或只对当前任务开放，不能在后续任务经文件工具绕过冻结规则。各条件、重复运行和任务排列使用独立目录和快照。上述限制不影响同一任务内的恢复、反馈利用和有界修复。

在教师尚未明确允许跨正式测试题在线学习前，主结果采用开发记忆冻结的模式；在线演化先在自建的训练/后续新任务序列上展示。如果正式规则允许在线学习，事先声明哪些反馈可见、何时写入、任务顺序和重置方式，不把隐藏评分或标准答案暴露为反馈。

GAIA、τ-bench、AgentBench 等用于借鉴任务组织与验证思想，不能取代课程标准数据；尤其 GAIA 有多模态/复杂附件及数据使用条件。详细边界见 [评测文献](03_memory_and_evaluation_literature.md)。

### 7.4 建议的开发任务与错误分类

自建开发题至少覆盖：带来源的 Markdown 检索简报、Python 编写与测试修复、缺参澄清后继续执行、多任务依赖/并行、带审批的 Git 发布、私有文件访问负例、不同实例之间的经验迁移。每题先定义可观察的完成条件；初期小集合规模由团队预算决定。

失败类型可参考 MAST 的系统设计、Agent 间错位、任务验证三类，再结合工具错误、超时、审批/权限、记忆误用等项目诊断标签。MAST 提醒多 Agent 的错误不仅是单个模型回答不准确；本项目仍需根据自己的轨迹具体判断。[Why Do Multi-Agent LLM Systems Fail?](https://arxiv.org/abs/2503.13657)

## 8. 持续开发与小组分工建议

| 阶段 | 可提交的真实成果 | 完成证据 |
| --- | --- | --- |
| P0：本次预研 | 需求映射、文献与项目对比、候选设计 | 可追溯来源；未决事项明确 |
| P1：最小纵向闭环 | 一个许可模型接入、CLI、私聊/群聊协议、任务记录 | 一个简单任务从输入到产物和 metrics |
| P2：自主协作 | 协商、Agent 间委派、依赖图、有限失败恢复 | worker 发起委派与父任务汇总的 trace |
| P3：隔离与 HITL | 每 Agent sandbox/记忆卷、产物共享、暂停恢复、Git 发布审批 | 隔离负例、拒绝/恢复与真实远端验证 |
| P4：经验机制 | 反馈提炼、私有检索、版本化、Cold/Frozen 对照 | 后续新任务的经验命中与行为证据 |
| P5：正式评测与展示 | 版本冻结、官方 harness 适配、真实结果、失败分析、架构与历史截图 | 可复跑命令、配置、原始记录与 Week 13 展示 |

不预先替成员分配姓名；若 4 人，可分别负责编排/通信、工具/沙箱、记忆/学习、harness/集成，并让每人都承担相关测试和代码。若 2 人，可合并职责，但仍各自持续提交实际功能并互审。持续开发应随工作自然形成，不通过人为拆空提交或补写历史制造进度。

最先需要小组决定的是候选框架、开发运行环境、角色与工具最小集合、允许的关键动作审批范围。涉及官方数据时间、模型配置、在线记忆与评分细节的问题向教师确认；其余协议开发可先进行。

## 9. 本版的验证状态

已做：课程要求映射、原始资料检索、机制与实现边界分析、初步架构和评测方案。

未做：安装候选框架、课程 API 调用、容器隔离实验、工具/Git 集成、性能测量、课程 Test Set 运行。本文件不填造完成率、耗时、通过截图或代码贡献记录。
