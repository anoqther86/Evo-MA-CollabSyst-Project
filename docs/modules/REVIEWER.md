# Reviewer 接入与验证

入口为 `evo_ma.agents.reviewer:ReviewerAgent`，无参数构造，实现公共 `step(task, context, services) -> AgentReply`。实例不保存跨任务状态；当前版本、邀请阶段、工具结果、人工回复、记忆和恢复状态均由控制器注入。

每步通过 `ModelClient.generate_json` 决定一个动作，正常调用后最多追加一次 JSON 结构修复。提示词版本为 `reviewer-v1`，用量写入 `reviewer_model_usage` 日志。正式模型及额度配置沿用 Role B 注入服务，不在角色内读取密钥。

## 审查与证据

角色可接受或拒绝邀请并提出修改、请求澄清、委派具体问题、读取授权产物、获取来源、请求公开测试以及提交审查。只允许 `files.read`、`artifacts.import`、`search.query`、`search.fetch`、`code.test`，且必须存在于注入的工具目录。角色不编辑队友文件，不执行任意代码，也不访问隐藏评分或内部状态文件。

工具返回的 `ToolResult` 应放在 `Observation.payload`，控制器生成的证据 ID 放在 `Observation.evidence_event_ids`。每个回执的 `request_id` 必须与 Observation 一致。

| 检查 | 网关提供的字段 |
| --- | --- |
| 实际读取当前产物 | `data.artifact_ref` 或 `data.checked_artifacts` 包含完整 ID、版本、SHA256、媒体类型；`data.text` 为实际读取内容 |
| 公开测试 | `data.tool_name="code.test"`、完整 `data.checked_artifacts`、`data.passed`、`data.exit_code`、`data.tests_run` 或 `data.tests_total` |
| 来源核实 | `search.fetch` 正文回执及真实事件 ID，结合当前研究文档的读取回执检查支持关系 |

只有成功且未截断的回执能证明读取完成。代码产物必须有当前版本的成功公开测试，退出码为 0 且实际测试数大于 0；同版本仍有失败测试时不得通过。文档如果也必须执行检查，可将对应公开验收项写为 `code.test: ...`。普通文档的语义标准由模型依据真实内容及来源判断，不伪装成工具自动证明。

`pass` 必须精确使用 `task.inputs` 的产物列表，完成所有当前版本的读取与必需测试，并在 `resume_state.review_checks` 中记录每条公开验收标准和其支持事件。不存在、伪造或旧版本的证据不能批准当前产物。`changes_requested` 的每条问题须包含标准、位置、预期、实际、严重程度和当前版本证据。缺少材料、检查工具不可用或证据不足时返回 `blocked`，也可先向人类澄清。

修订反馈沿用框架中的逻辑任务；重新提交后审查新的版本和 hash，旧版本的读取和测试不能作为新版本通过依据。普通私聊问题可提交 `answer`，不强制生成审查 verdict。只向模型提供本角色、本 scope 的已验证记忆。

## 本地验证

保留 `fixtures/dev/reviewer/basic.json`，新增以下独立模拟案例：

| 文件 | 预期行为 |
| --- | --- |
| `boundary_failure.json` | 公开边界测试失败，给出可执行的修订意见 |
| `revision_pass.json` | 新版本完成读取及公开测试后通过 |
| `unsupported_citation.json` | 引用正文与研究文档冲突，要求修订 |
| `missing_inputs.json` | 未收到产物时阻塞，不消耗模型调用 |
| `tool_failure.json` | 测试工具失败时阻塞，不能把缺失检查当成通过 |
| `private_path_denied.json` | 拒绝访问队友私有目录 |

```bash
python -m pytest tests/agents/reviewer tests/runtime
```

测试覆盖正式 Reviewer 与公共类型、证据伪造、旧版本、无效模型回复、邀请协商、私有路径、跨 scope 记忆和预算耗尽。Dispatcher 集成回归使用真实临时文件导出及读取，并注入固定模型。`tools.real_artifacts=True` 才将 `artifacts.export` 路由到真实网关；回执引用由 Dispatcher 按当前任务的 owner/scope 登记，默认 mock 导出保持原状。

这些测试证明本地实现与接口、文件流及证据约束，不能证明真实模型审查质量。控制器继续标记 `mode=mock`、`grading=ungraded`；整套测试可在外层 Apptainer 中运行，但不把 `FakeSandboxBackend` 宣称为生产级逐角色隔离。
