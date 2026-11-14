# Role B v1 接入交接：Researcher 与 Reviewer

面向 FENG 的调度层与 C 的工具/沙箱层。框架基线为 `feat/framework` 的 `18093a86ae3ed8b5b049fa7db90919d51ecaef04`；公共契约仍为现有 v1，未修改 `src/evo_ma/contracts/`。

## 入口与注册

| 角色 | 入口 | 输出与边界 |
| --- | --- | --- |
| Researcher | `evo_ma.agents.researcher:ResearcherAgent` | 来源检索/正文获取、研究 Markdown/TXT、真实导出引用及证据事件 |
| Reviewer | `evo_ma.agents.reviewer:ReviewerAgent` | 对指定产物版本给出 `pass`、`changes_requested` 或 `blocked`；普通问题可返回 `answer` |

两类均无参数构造，实现 `step(TaskInput, AgentContext, AgentServices) -> AgentReply`。实例不保存跨任务状态；每步一个动作，注入 `ModelClient.generate_json`，最多一次正常模型调用加一次格式修复。提示词版本分别为 `researcher-v1`、`reviewer-v1`。

```python
from evo_ma.agents.researcher import ResearcherAgent
from evo_ma.agents.reviewer import ReviewerAgent
from evo_ma.runtime.registry import default_registry

registry = default_registry()
registry.register("researcher", ResearcherAgent(), replace=True)
registry.register("reviewer", ReviewerAgent(), replace=True)
```

默认 registry 仍保留框架的脚本替身；采用正式角色必须显式注册。注册之后，执行层还须为每次角色执行构造 `AgentServices(model=..., memories=..., tool_catalog=..., log=...)`。模型、工具目录和过滤后的记忆由可信启动方提供，不能来自任务正文。仅注册而继续使用默认的空 `MockModelClient` 不会产生真实模型行为。`FakeSandboxBackend.services_factory` 可用于离线接入测试，生产执行应实现正式 `SandboxBackend`。

## FENG 侧接入

- 按绑定的角色、任务和 scope 构造输入，传入同 scope 消息、同角色/scope 记忆，以及当前精确的产物引用。保留 `resume_state`、剩余预算和独立任务上下文。
- 执行角色返回的动作，再把真实工具结果放进 `Observation.payload`；`request_id` 必须一致，`evidence_event_ids` 由控制层生成并追踪，不能采信模型自报的事件。
- 审查修订沿用原逻辑任务；新提交更新 Reviewer 的 `task.inputs`，旧版本证据不能批准新版本。`reviewed_artifacts` 必须与当前输入列表精确一致。
- 私聊分享、委派、人工批准和取消继续走公共调度流程。Role B 的路径/引用检查是额外防线，不能替代控制层授权。
- 经验学习需由控制层在任务结束后显式触发，绑定真实来源事件/产物并控制调用次数。`reflect` 默认关闭，冻结评测使用只读记忆；见 [记忆接入](ROLE_B_MEMORY.md)。

## C 侧工具与回执

网关实现 `ToolGateway.execute(BoundToolRequest) -> ToolResult`，以绑定的 `run_id/task_id/caller/scope_id` 做授权。错误使用 `ok=False` 与结构化 `error`；不要把失败、截断或缺失结果包装成成功证据。

| 工具 | 本轮角色需要的约定 |
| --- | --- |
| `search.query` | `data.sources` 含 `source_id/url/title/snippet` 等来源字段。B 提供 `SearchTools`，可组合进总网关 |
| `search.fetch` | 成功正文含 `data.source_id/url/status="fetched"/text`；保留截断和实际获取状态。缓存复用应说明来源，不声称新抓取 |
| `files.write` | Researcher 使用相对 `.md/.txt` 的 `path/content/mode`；更新带 `expected_sha256`。授权、目录边界、旧 hash 与实际写入由网关核验 |
| `artifacts.export` | 按实际文件生成不可变版本及 SHA256，在 `ToolResult.artifact_refs` 返回完整 `ArtifactRef`：`artifact_id/version/sha256/media_type` |
| `artifacts.import` / `files.read` | 只物化/读取授权版本；用于审查的完整读取回执含 `data.artifact_ref` 或 `data.checked_artifacts`，以及实际 `data.text`。仅导入成功不等于内容已检查 |
| `code.test` | 回执含 `data.tool_name="code.test"`、精确 `checked_artifacts`、`passed`、`exit_code`、`tests_run` 或 `tests_total`。测试确已执行但断言失败，与工具无法启动应分别表达 |

Researcher 的 `artifacts.import` 请求使用 `arguments.ref`。本地 Reviewer 演示使用 `files.read(arguments.artifact_ref=完整引用)`；通用文件工具仍需与 C 对齐请求参数及授权物化路径，上表描述的是角色实际消费的回执字段。

Reviewer 只能请求读取、来源查询/获取和公开 `code.test`。代码产物通过审查需要当前版本的成功公开测试、退出码 0、实际测试数大于 0。文档若也需要工具检查，可使用 `code.test: ...` 公开验收项。普通文档的语义判断由模型结合真实正文/来源完成；不能让模型填写的参数变成“工具已验证”的证明。

`pass` 还要求所有当前产物均有完整读取证据，并在 `resume_state.review_checks` 覆盖每条公开验收标准及支持事件。修订问题包含 criterion/location/expected/observed/severity/evidence_event_ids；缺少材料或必要检查时应阻塞。完整细节见 [Researcher](RESEARCHER.md) 与 [Reviewer](REVIEWER.md)。

## 跨公共目录的最小改动，请集成时 review

| 文件 | 改动与审查重点 |
| --- | --- |
| `src/evo_ma/runtime/dispatcher.py` | 仅当网关显式 `real_artifacts is True` 时，将 `artifacts.export` 交给网关；成功且未截断的回执引用按当前 owner/scope 登记，再执行原引用校验。拒绝 hash/归属/scope 冲突，默认 mock 导出保持原行为 |
| `src/evo_ma/providers/__init__.py` | 新增导出 `BudgetedModelClient` 和 `CallLimits`，保留原 mock 接口；采用真实适配器仍需可信配置和显式密钥注入 |
| `src/evo_ma/providers/budgeted.py` | 新增有预算账本的模型适配器，保持公共 `ModelClient` 签名；请求前预留、失败不自动重试，不能把 token 预算当作货币硬上限 |

Dispatcher 的上述接入**没有**把原框架升级为真实运行模式：其记录仍为 `mode=mock`、`grading=ungraded`，网关产物额外标记 `artifact_io="gateway"`。`src/evo_ma/role_b.py` 和本地 launcher 是单步执行入口，不替代整个正式调度器。默认注册、公共契约、审批和真实模式语义均应由 FENG/C 统一整合。

## 可复现的离线检查

在仓库根目录使用 **Linux/WSL + Python 3.11**。首次依赖安装需要包源或预先准备的 wheel 缓存；安装完成后，下列测试和 `--mock` 命令不需要网络或 API key。

```bash
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-deps --no-build-isolation -e .

python -m pytest -q
python -m pytest -q tests/agents tests/tools tests/memory tests/providers
python -m evo_ma.role_b --case fixtures/dev/researcher/official_source.json --mock
python -m evo_ma.role_b --case fixtures/dev/reviewer/revision_pass.json --mock
```

严格断网安装需先在匹配的 Python/Linux 环境准备 wheelhouse，再为安装命令提供 `--no-index --find-links <wheelhouse>`。记忆存储依赖 `fcntl.flock`、`O_NOFOLLOW` 等 POSIX 能力，不能把 Windows 原生 Python 当作全量测试环境。

`scripts/local/run_role_b.py`、`live_role_b_smoke.py` 与 PowerShell 凭据 helper 属于 Aurora 本机开发路径：固定 `/home/aurora/evocollab-sandbox`、镜像位置及 WSL 配置，**不是跨机器安装入口**。其他机器先使用上面的普通安装和离线测试；C 集成时再配置本机路径、镜像、资源限制与批准后的网络策略。不要复制个人密钥、DPAPI 密文或原始宿主环境。

## 验证证据与剩余工作

离线测试、实际文件流、真实模型调用量及本机环境见 [本地验证记录](../reports/role_b_local_validation_20261114.md)。已完成的真实小闭环使用预先抓取的 IANA 正文：Researcher 写入/导出/提交，Reviewer 读取并审查。它验证两个角色及真实文件证据流，不代表自主搜索质量、复杂代码审查或课程成绩。

仍需完成：

- **独立 evaluator 与实验设计**：公开角色不可读取隐藏答案/评分；准备开发、验证、冻结测试集与一致预算的对照实验。
- **泛化研究与记忆效果**：默认搜索后端只覆盖 Wikipedia；复杂检索、冲突来源和跨任务经验收益尚需独立任务集验证。记忆的 verified 表示结构/归属/事件校验，不等于经验一定正确。
- **生产 SandboxBackend 与完整工具链**：完整文件/代码/Git 工具、逐角色授权、磁盘配额、执行中断与恢复、日志和正式调度模式仍需整组集成。本地受限演示控制器只支持指定小任务，不是通用控制层。
- **学校端生成验证与版本控制**：适配器和模型白名单已有基础，HKUST 目录验证与官网小闭环分别留有记录；学校端生成调用及设置对齐按 [后续实验计划](ROLE_B_EXPERIMENT_PLAN.md) 推进，不直接替换当前固定 worker 的 key。

凭据、预算和允许的 API 配置见 [B_API_SETUP.md](B_API_SETUP.md)。不得清空持久账本来绕过请求上限，也不要将任何凭据加入任务、测试案例、日志或仓库。
