# Role B v4 应用审阅修复：接入交接

本文件说明本轮 Researcher 搜索恢复、部分交接、Reviewer 代码审阅，以及中途追加
要求的控制层接法。代码仍使用现有公共契约；本轮专用评测器不是生产 Dispatcher。
原生 Dispatcher 与 Coder 尚未完成这套流程的接线与端到端验收。

本文件说明接法和限制。实际调用、失败、返工、复审、独立测试和镜像指纹详见
[本轮结果报告](../reports/role_b_v4_application_repair/README.md)；不能用角色单元测试代替应用闭环结果。

相关入口：[v4 基础交接](ROLE_B_V4_HANDOFF.md)、
[本轮 API 配置](ROLE_B_APPLICATION_REPAIR_V4_API.md)、
[独立评测材料](../../fixtures/dev_eval/role_b_v4_application_repair/README.md)、
[本轮结果报告（运行结束后汇总）](../reports/role_b_v4_application_repair/README.md)。

## 接口与责任

| 部件 | 入口与职责 |
| --- | --- |
| Researcher | `ResearcherAgentV4.step(task, context, services)`；提出搜索、写入、导出、提交或澄清动作 |
| Reviewer | `ReviewerAgentV4.step(task, context, services)`；代码模式与报告模式分流，返回审阅意见，不修改 Coder 文件 |
| 需求修订 | `src/evo_ma/agents/requirements.py`；需求指纹、旧完成证据失效、回复与工具回执绑定 |
| 部分交接 | `src/evo_ma/agents/researcher/handoff.py`；覆盖元数据校验与可见缺口说明 |
| 来源模型视图 | `src/evo_ma/agents/source_context.py`；仅裁剪模型输入中的来源材料，保留实际收据 |
| 事实占位符 | `src/evo_ma/agents/researcher/research_renderer.py`；可选地把已声明事实原句放入正文，不验证或编造事实 |
| 原文引用选项 | `src/evo_ma/agents/researcher/evidence_choices.py`；本步实际展示的连续原文与 URL/事件绑定，可明确选择，不自动证明支持 |
| 应用评测 | `scripts/local/evaluate_role_b_v4_application_repair.py`；专用受控工具、公开测试、模拟追加要求与结果留存 |
| 生产控制层 | 认证真实用户、过滤作用域、绑定请求、执行工具、暂停/停止、调度 Coder 返工；尚需队友接入 |

`TaskInput`、`AgentContext`、`AgentReply`、`ToolResult` 等公共字段未扩展。
需求标记存入 `resume_state.requirements_state` 和工具回执
`data.requirements_fingerprint`。这些标记由可信运行层计算，不接受模型自报指纹。

## Reviewer：代码输入与实际测试

任一输入使用已识别的代码媒体类型，就进入代码模式，包括代码与 Markdown 同时
输入的情况。Python、Java、C/C++、JavaScript/TypeScript、Go、Rust 等类型在
`reviewer/code_review.py` 的 `CODE_MEDIA` 中列出。媒体类型由工件系统可信登记，
不能让代码作者把可执行工件标成普通文本来绕过审阅策略。

代码模式先通过授权工具补齐**所有输入**的完整读取，再对代码工件请求
`code.test`；随附文档必须读取，但不当作可执行测试目标。读取正文的实际 SHA-256
必须匹配当前工件，测试回执也必须绑定当前工件 ID、版本与 hash。工件修改后需新版本
和新回执。识别某种语言不代表网关已经实现该语言的编译、依赖安装或测试运行器；
本轮应用评测器只执行固定的 Python 3.11 `unittest` 套件。

| 回复资料 | 要求 |
| --- | --- |
| `review_checks` | 每项当前 acceptance 恰好检查一次；acceptance 为空时使用 task.goal；保留理由、反例检查和真实事件 |
| `code_findings` | 具体缺陷对应当前代码读取事件、原样代码片段和失效情形；文档片段不能冒充代码依据 |
| `issues` | 对应矛盾的验收项，给出文件/函数位置、问题片段、具体修改及回归测试建议 |
| `api_checks` | 外部 API 判断使用当前代码片段、实际 fetch 请求、正文中的引用和判断理由；普通代码推理不强制配网站引用 |
| `pass` | 全部要求有支持、没有问题/缺陷、完整当前读取，且每个代码工件有非零数量的成功测试；存在当前失败测试时不放行 |

代码模式不再把自然语言 API 判断当作必须出现在代码中的“报告原句”。实际引用仍需
匹配可见正文；片段出现只证明出处，不自动证明语义支持。公开 smoke tests 通过也
不能证明未测试路径正确。模型仍负责检查边界与反例，独立强测试负责检查其判断。
完整报告的引用审阅仍使用报告模式；随附文档不会自动获得一次独立报告审阅结论。

控制层需把 `changes_requested` 的实际 issues、当前代码版本及公开证据交给 Coder。
Coder 返工后提交新工件，再启动读取、测试和复审；不能继承旧版本的 pass。
`blocked` 表示缺证据或判断尚未完成，不能计作已发现并完成修复。

### Coder 回复与适应性公开回归测试

专用评测器在 review 模式接受 `--coder-response <文件>` 和
`--regression-suite <文件>`。输入必须在固定本轮报告根目录内，是不含符号链接的
UTF-8 普通文件，各自不超过 8 KiB。控制层复制为本次运行的只读快照并保存 hash；
不是模型通过工具参数选择任意文件。恢复 checkpoint 时仍核对原 hash，再复制到新
结果目录，保留任务与累计预算。

Coder 回复以 `sender=coder` 的消息交给 Reviewer，明确属于可出错的作者说明。
补充测试通过实际 `files.read` 收据提供完整代码、hash 和唯一事件；它标为控制层授权
的测试材料，不加入 `task.inputs`，也不能冒充当前实现的代码依据。测试由 Coder 根据
公开要求与实际审阅意见编写，必须保留该来源标记；它不是私有 oracle 或独立评测集。

Reviewer 仍调用 `code.test`，参数仍为当前 `artifact_ref` 与 `suite="public"`。
网关固定执行原 public suite **以及**补充 `regression_suite`，不会替换原测试：

```text
python -B -m unittest -v test_suite regression_suite
```

执行环境无网络、无密钥，两份套件与实现均只读绑定。回执记录真实合计测试数、
退出码、stdout/stderr、当前代码 hash、原 `suite_sha256`、
`regression_suite_sha256` 和 `test_suite_hashes`。模型不能传入新命令、私有测试或
补充路径。未提供新增参数时，仍只执行原 public suite，保留原对照运行方式。

补充套件绑定提供时的需求指纹；发生人类需求更新后，旧套件仅保留作历史材料，
网关省略它并在新回执中标记原因，改用当前固定 public suite。补充新要求的回归测试
需要新的控制层授权输入。公开测试通过仍不足以保证全部实现正确，实际缺陷与 Reviewer
误报必须分别记录；不能仅凭 Coder 的辩解撤销问题。

以下是可信控制脚本的 review 参数示例；变量均由控制层选择，输出目录必须尚不存在。
它通过现有加密凭据入口启动 host Python，会使用同一账本，不把 key 放入参数：

```python
import evaluate_role_b_v4_application_repair as evaluation

evaluation.main([
    "--mode", "review", "--case", case_id,
    "--research", str(research_role_dir),
    "--source", str(implementation_dir / "solution.py"),
    "--version", str(new_artifact_version),
    "--feedback", str(prior_review_outcome),
    "--coder-response", str(implementation_dir / "NOTES.md"),
    "--regression-suite", str(implementation_dir / "public_regression.py"),
    "--output", str(fresh_output_dir),
])
```

## 中途追加要求：可信控制层调用顺序

两个 v4 角色已经在单步入口使用 `prepare_role_context`，在出口使用
`stamp_requirement_reply`。队友应调用角色本身，而不是直接调用内部 `CodeReviewer`
来绕过这一层。控制层仍必须完成下列职责；仅把新用户消息附在提示词中并不够。

1. 从真实用户入口接收消息并检查作用域，在步骤边界使用 `apply_human_update`。
   明确变更可更新 goal/acceptance；有歧义时保留原要求及真实新消息，等待澄清，
   不替用户选择解释。保持同一任务身份与已消耗预算。
2. 启动每次角色调用时保存不可变任务/上下文快照。接收结果时，先用
   `reply_is_current(reply, latest_task, latest_context)` 核对，再接受动作或完成状态。
   旧请求晚到的提交或工具动作不能应用到新要求；保留审计记录后重新调度当前任务。
3. 工具启动前保存该请求所依据的任务/上下文快照，执行后调用
   `completion_receipt(result, request_task, request_context)`。该函数会给
   `code.test`、`files.write`、`artifacts.export` 回执添加需求指纹。
   **不能在工具完成后拿最新上下文给旧结果盖章。**
4. 把完整 `ToolResult` 放入真实 `Observation`，使内外 request_id、成功状态一致，
   并分配唯一可信事件 ID。保留开始时快照或指纹、实际代码/测试 hash 与需求修订记录。

以下是控制层顺序示意，不是可直接替换原生 Dispatcher 的实现。并发场景中，接受回复、
保存启动快照与决定是否派发必须与用户更新使用同一状态锁/修订检查。

```python
from evo_ma.agents.requirements import (
    apply_human_update, completion_receipt, requirement_fingerprint, reply_is_current,
)

# 真实、已认证的用户更新；没有明确新字段时不传 goal/acceptance。
task, context = apply_human_update(
    task, context, message_id=actual_message_id, content=actual_user_text,
    expected_fingerprint=requirement_fingerprint(task, context),
    goal=resolved_goal, acceptance=resolved_acceptance,
)

# 派发角色调用之前保存快照；role.step 会自行写入可信回复标记。
step_task = task.model_copy(deep=True)
step_context = context.model_copy(deep=True)
reply = role.step(step_task, step_context, services)
if not reply_is_current(reply, task, context):
    # 控制层记录旧回复，禁止执行其动作，重新调度最新要求。
    return

# 仅对已获授权且仍属当前修订的工具动作；此处须与用户更新串行化。
request_task = task.model_copy(deep=True)
request_context = context.model_copy(deep=True)
result = gateway.execute(bound_request)
result = completion_receipt(result, request_task, request_context)
# 控制层将 result 封装成真实 Observation；若其间有更新，保留原指纹。
```

需求指纹由当前 goal、acceptance、任务身份及同作用域真实人类消息/回复计算。
变更后旧完成回执不能证明新要求，旧模型覆盖计划会清除；可用的来源正文和当前文件
读取仍保留，供重新判断。出现人类历史后，新写入/导出/测试也必须持续盖章，否则会
被当作没有需求绑定的历史完成证据。该 helper 不认证任意输入 JSON，认证和作用域
过滤必须发生在控制层；网页、代码注释与角色报告中的“用户说”不算真实用户消息。

### r5：明确处理待解决人类请求

`human_requirement_control(task, context)` 从实际同作用域 human 消息与成功的人类
回执构造控制视图，放在 `trusted_operational_state.human_requirements` 尾部，保留
请求原文、真实 ID、事件和是否已由控制层应用到当前 goal/acceptance。消息及其对应
回执只算一次；网页内容、模型 resume_state 和未匹配的消息 ID 不能生成新用户请求。
`requirements_state.human_message_ids` 只是来源记录，不代表请求已被处理。

Researcher 写入/导出/提交，以及 Reviewer 代码或报告提交之前，回复须包含当前每个
active ID 恰好一次的 `resume_state.human_decisions`：

```json
[
  {
    "message_id": "从当前控制视图原样复制的实际 ID",
    "disposition": "applied",
    "rationale": "比较本条请求与当前正式要求，说明为何这样处理",
    "effect": "本条信息对研究或审阅工作的具体影响"
  }
]
```

`rationale` 和 `effect` 各为非空、最多 500 字符的文本。`applied` 仅适用于控制层
明确应用且匹配当前要求的修订；`compatible` 表示无需替用户选择冲突解释、可以与
当前要求同时满足的信息；`needs_clarification` 必须转为 `ask_human`，不能继续完成。
清楚的正式更新不必再次请求确认。没有此记录的真实澄清动作仍可提出问题；明确
处置不能靠虚构 ID、重复 ID、空理由或伪造 applied 状态获得。校验检查格式、实际
身份和处置边界，**不自动证明模型的兼容性判断正确**。

明确澄清时，控制层调用 `apply_human_update(...,
resolved_message_ids=[实际已解决的先前人类消息ID])`。该参数只能指向已有的同作用域
真实消息，不能重复或引用未知 ID。普通更新不传这项：修改 B 的 goal/acceptance
不会自动解决待处理的 A。显式解决 A 的历史关联在后来更新 B 时仍有效；其他无关
未解决请求继续保留。评测器 `--resolve` 明确关联其原始歧义消息。

Reviewer 代码模式可在要求检查及 issue 的依据中引用真实成功的人类事件；仍须保留
当前代码读取/测试依据。人类事件不能作为 `code_findings.read_event_id`、API 原文
来源或已执行测试。Reviewer 报告模式已经接入尾部控制视图及完成确认门槛，但原有
引用/事件校验仍以工具事件为准；本次未扩展其人类事件引用支持，不能据此宣称所有
报告 evidence 数组均接受人类事件。原生 Dispatcher 的认证、更新与取消接线仍待完成。

r6 保留这些门槛，仅细分诊断并改进已有修复调用的提示。`reason` 是固定枚举类型的
失败原因，例如 `ROW_KEYS`、`UNKNOWN_ID`、`DISPOSITION`、`RATIONALE_LENGTH`、
`EFFECT_LENGTH`、`FALSE_APPLIED` 或 `UNRESOLVED_CONFLICT`；`row_index` 指向失败行，
整体数量问题为 -1。日志不保存被拒绝回复或其中任意字符串。Researcher 及 Reviewer
两个模式的人类校验失败提示会重新列出控制层确定的活跃消息 ID、applied 标志、四个
精确字段、三个允许取值，以及 rationale/effect 各自 500 字符限制。消息 ID 与事件 ID
不能混用。实质歧义应返回 `kind=ask_human`、`question_type=clarification`，不能以
blocked 审阅替代问题；明确已应用的要求不必重复询问。澄清动作可省略可选决定记录，
但主动提供的记录仍须通过相同校验。修复仍在原单步两次调用与累计续跑限制内。

**停止、撤销权限与取消执行由控制层执行。** 用户要求停止时，应停止派发并按运行策略
取消在途执行，不能等模型读到一句“停止”后自行决定。需求修订 helper 不实现权限撤销，
也不允许消息更改供应商、账本、工具权限或调用额度。

## Researcher：搜索恢复与部分交接

搜索必须基于实际查询/抓取回执。重复提议不可见网址并耗尽单步修复后，可转换为
受约束的域名/路径关键词搜索；这不是已抓取网址，也不产生来源事实。实际已执行
查询限制重复恢复，步数不足时不额外搜索。搜索失败不等于没有答案，查询、导航链接
和摘要也不等于正文证据。恢复仍受步骤、时间和本轮 API 总额度限制。

### 来源模型视图与报告事实占位符

当输入过大时，`source_model_view` 只对深拷贝后的模型 envelope 中来源正文/搜索
摘要制作有界视图。省略的正文不变成摘要或新增证据；`model_view_passages` 保存
原样文本、字段类型及字符偏移，`source_context_view` 明示省略范围。原始 task、
真实人类消息、当前文件读取和实际收据仍保留，验证使用原始上下文。

只能从一个实际展示的正文 passage 复制引用，不能跨省略区间拼接，也不能把摘要
当正文。可在 `resume_state.source_view_focus` 中放简短 API/条件关键词以聚焦下次
展示的已有内容；需要新证据时仍须真实抓取。Researcher 与 Reviewer 代码模式使用
此机制；代码模式的 API 引用还需同时匹配原始实际正文与实际展示的单段文本。
文档审阅不采用来源投影，避免误把省略文本当作已完成的全文缺证据检查。若完整代码、
文档或控制材料本身过大，保持它们完整并报告预算失败，不靠裁剪当前工件换取 pass。

r4 的 `files.write` 正文支持可选占位符，例如：

```text
## Supported findings
- {{claim:C1}}
- {{claim:C2}}

Sources: 在此保留实际已抓取的来源 URL
```

每个 ID 对应同次 `resume_state.claims` 的 `claim_id`。最终事实句只在相应
`statement` 中写一次，角色把该原句逐字替入正文；不会填补 quote、URL、事件、
条件、覆盖结论或缺失事实。占位符模式要求每个已声明 claim 恰好引用一次，未知、
缺失、重复 ID 或错误语法均拒绝；替换不递归执行。普通原句正文继续兼容。

替换后仍执行原有严格来源、引用、正文匹配、handoff、写入 hash、导出与 8 KiB
报告大小校验。优先写 2–4 条原子事实、80–200 字符的准确短引用只是提示偏好；
硬上限仍为 6 条 claim、每个 statement/quote 600 字符。需要保留条件时不得为了
缩短引用而删条件或拼接。实现思路与未执行测试放在 handoff 中并标为建议。
文本一致只消除了重复生成的格式问题，不代表语义支持、要求已满足或研究已完成。

r5 还允许选择当前模型输入中的 `evidence_choice_catalog`。每条选项由实际成功
fetch 的已展示正文片段生成，含连续原文、URL、事件及当前任务/收据绑定；不会跨
窗口拼接、改写标点或把 snippet 当正文。仅当该原文确实支持完整事实及条件时，可
在一条 claim 中使用以下四个字段：

```json
{
  "claim_id": "C1",
  "statement": "由模型根据实际证据撰写的事实句",
  "limitations": "真实适用条件或限制",
  "evidence_choice_id": "从本步实际展示的选项复制"
}
```

角色按明确选择恢复该选项的 `source_url`、`quote`、`evidence_event_id` 后，继续
执行原有六字段 claim 的严格校验。未知/未展示的 ID、跨任务 ID、同时自报 quote/
URL/event 的冲突写法均拒绝；保留普通六字段 claim 格式。目录候选不是事实答案，
选择不代表相关、蕴含、全文覆盖或任务完成；没有合适选项时应获取更多证据、使用
确切原文或说明缺口。这一机制与正文 `{{claim:C1}}` 占位符作用不同，不增加 API 调用。

当只能支持部分要求时，Researcher 可提供有明确缺口的交接。`resume_state.handoff`
使用以下字段；每个当前验收项只能完整归入 addressed_criteria 或一个 gap，部分满足
的验收项仍放在 gaps。没有 acceptance 时使用 task.goal。

```json
{
  "status": "partial",
  "addressed_criteria": [],
  "gaps": [{
    "criterion": "从当前 task.acceptance 原样复制的验收项",
    "reason": "已有资料支持的范围，以及尚未确认的部分",
    "next_action": "接下来应查询或澄清的具体事项"
  }],
  "implementation_steps": ["基于现有资料提出的实现建议；不是已完成实现"],
  "test_ideas": ["建议执行的边界测试；不是实际测试结果"]
}
```

角色在写入动作中追加可见的 `PARTIAL`、缺口和下一步说明，已有事实仍需严格来源
校验。没有任何可支持的事实时不能靠生成空的“已完成报告”绕过校验。

文件网关必须在**执行已通过角色校验的写入动作**时完成以下绑定：

```python
from evo_ma.agents.researcher.handoff import validate_handoff

handoff = validate_handoff(reply.resume_state.get("handoff"), request_task)
result = workspace_gateway.execute(bound_write_request)
if result.ok and handoff is not None:
    result.data["validated_handoff"] = handoff
result = completion_receipt(result, request_task, request_context)
```

`validate_handoff` 只校验格式与覆盖分配，不证明事实正确。写入回执同时保留实际
`sha256`、路径及既有 `validated_claims`；导出回执保留真实 artifact_refs、版本、
文件 hash，并使用导出请求启动时的需求指纹。保留这两类实际回执，不用模型声明
替代它们。最终提交会把部分写入的 hash 与导出工件关联，要求 summary 明示 partial
且保留当前 handoff，防止导出后丢掉缺口再宣称完整完成。

Coder 可以使用交接中的已支持信息，但必须看到剩余缺口与未执行测试标签。
Researcher 的 complete 也不是 Reviewer 的 pass，更不是整个应用已满足要求。

## 独立评测与用户更新场景

本轮材料保留原 CSV/SQLite/asyncio 三题的公开/私有测试，并增加 JSON 配置与 URL
参数两题。固定材料位于 `fixtures/dev_eval/role_b_v4_application_repair`。
私有测试、植入缺陷说明与期望标签不能投影给角色或作为 Coder 的修复提示。

`public/amendments.json` 是实验控制脚本，不是应整份发给模型的公开任务文本。
`json-root-list-update` 表达明确范围追加；`url-conflicting-merge-update` 检查冲突
要求是否触发实际澄清。专用评测器支持 `--amendment ... --inject-after N`，只在完成
工具步骤后注入对应阶段的模拟消息。只有实际返回 `ask_human`/clarification 后才能
用 `--resume-from ... --resolve` 提供脚本答案；不得提前提供未来答案或把脚本消息
冒称为真实用户回复。恢复保留任务身份、已耗步骤与 API 账本。

角色动作验证失败的恢复与人类澄清是两条不同路径。当前 r6 沿用 r4 的限制，对实际已完成的
`INVALID_REPLY` 最多提供 **3 次累计控制层续跑**，每个角色步骤仍最多两次模型调用。
`--resume-from <role/checkpoint.json> --continue-failure` 可明确迁移历史失败；保存的
worker envelope、任务身份、需求指纹和失败回复必须一致。历史不可恢复标记的例外
仅通过这条显式路径记录。控制层反馈是 coordinator 消息，不是新用户要求或来源。

继续执行保留原 Researcher 16 步/1200 秒或 Reviewer 6 步/480 秒上限、已耗时间、
调用量、文件 hash、来源与 checkpoint 链；不会重置账本。超时、截断、传输失败、
未完成 worker 和过期回复不能由此自动重试。原 `--resolve` 仍只响应真实发生的
`ask_human`/clarification，两个恢复选项不能混用。

本轮 Coordinator/Coder 仍由 Codex 辅助。需要分别记录 Researcher 是否给出可用依据、
Reviewer 是否发现实际缺陷、是否产生可执行返工意见、Coder 是否按反馈修改、以及新
hash 是否通过复审与独立测试。新两题仍属开发集，不能据此宣称对任意应用均有效。

## 固定配置与离线测试命令

本轮使用 `application-repair-v4`，官网 DeepSeek `deepseek-v4-pro`，两角色、所有题目、
失败与修复共享 **150 次 HTTP attempts**。换进程/任务/案例不重置额度。旧
`application-v4` 的 48 次账本及其他历史账本保留；不自动回退到 HKUST。

```python
execute(case_file, real=True, provider="deepseek", agent_version="v4",
        budget_profile="application-repair-v4", cache_layout=True)
```

凭据使用现有 `Invoke-RoleBWithKey.ps1 -Provider deepseek` 入口，不放入任务、仓库或
命令参数。固定账本为
`/home/aurora/evocollab-sandbox/role-b-application-repair-v4-control/application-repair-v4-pro.json`。
其余额度与超时说明见[本轮 API 配置](ROLE_B_APPLICATION_REPAIR_V4_API.md)。

以下在已配置的 WSL Ubuntu 中运行。构建需要管理员/root，且只接受尚不存在的固定
stage/image 路径；保留历史镜像，后续代码修订应建立新不可变镜像与结果批次。

```bash
repo='/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
sudo bash "$repo/scripts/local/build_role_b_application_repair_v4_r6.sh"
```

构建后，下面检查镜像内已安装的角色代码，仓库只读、无网络、无付费 API：

```bash
image='/home/aurora/evocollab-sandbox/images/role-b-application-repair-v4-r6-python311.sif'
/usr/bin/apptainer exec --containall --cleanenv --no-eval --no-home \
  --no-mount home,cwd,hostfs,bind-paths --net --network none \
  --bind "$repo:/repo:ro" --env PYTHONDONTWRITEBYTECODE=1 --pwd /repo "$image" \
  python -m pytest -q -p no:cacheprovider \
    tests/agents/test_requirements.py \
    tests/agents/test_human_decisions.py \
    tests/agents/reviewer/test_reviewer_v4_code.py \
    tests/agents/reviewer/test_reviewer_human_decisions.py \
    tests/agents/reviewer/test_reviewer_v4_source_context.py \
    tests/agents/researcher/test_researcher_handoff_recovery.py \
    tests/agents/researcher/test_research_renderer.py \
    tests/agents/researcher/test_evidence_choices.py \
    tests/providers/test_application_repair_v4.py \
    tests/evaluation/test_application_repair_runner.py \
    tests/evaluation/test_application_coder_regression.py
```

全量离线回归使用同一命令，删去末尾测试文件列表。验证尚未装入镜像的工作源码时，
将 `--env` 改成 `PYTHONPATH=/repo/src,PYTHONDONTWRITEBYTECODE=1`，并明确标注结果
是工作源码验证。真实应用评测使用 `evaluate_role_b_v4_application_repair.py` 的
research/review 模式，会消耗本轮额度；audit 模式执行固定测试，不调用模型。

当前 r6 镜像 SHA-256 为
`e4835ba7a8b453405d3df26b16702b6d1ebf8fb0cdd7c0dc493dd68626d01634`。
现有固定镜像已存在时只验证它，不能覆盖构建。r1 输入上限失败、r2 来源视图、r3
两次动作续跑及 r4 三次续跑/事实占位符的历史均保留；host 评测器的 Coder 回复与
补充回归接线不改变镜像中的公共契约。r5 增加真实人类请求的明确处置和本步原文
引用选项；r6 细分人类决定诊断和既有修复提示。继续沿用同一 150 次账本和原任务预算；
此前 r5 全量离线测试为 1429 passed；最终 r6 镜像全量检查为 **1442 passed / 124.23 s**。
本轮最终官网调用为 **148/150**。实际闭环与剩余问题须分别判断，不能用离线通过数
代替应用结果。修订记录见
[实验协议](ROLE_B_V4_APPLICATION_REPAIR_PROTOCOL.md)。

完整结果见[本轮结果报告](../reports/role_b_v4_application_repair/README.md)：五个应用的
辅助代码返工链及两个人工追加要求后的 Reviewer/Coder 链已核对。Researcher 的 CSV
完整交接和 URL 澄清后完整恢复仍未成功；单步回放通过不等于任务完成。研究建议的
适用条件遗漏、Reviewer 误报及原生 Dispatcher/Coder 接线仍是明确限制。
