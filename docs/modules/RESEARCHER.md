# Researcher 接入与验证

实现入口为 `evo_ma.agents.researcher:ResearcherAgent`，使用框架候选 v1 的 `TaskInput`、`AgentContext`、`AgentServices` 和 `AgentReply`。类可无参数实例化，实例本身不保存任务状态。邀请、工具结果、人工回复和子任务反馈均通过公共上下文进入下一步。

角色由注入的 `ModelClient.generate_json` 决定每次动作，每步最多一次正常调用和一次结构修复调用。提示词版本为 `researcher-v1`。模型调用量通过 `researcher_model_call` 日志事件记录。运行中使用框架提供的剩余时间，超过步骤或时间预算返回结构化失败。

## 行为与证据

模型可以接受或拒绝邀请、提出调整、请求澄清、委派具体工作、调用研究工具和提交研究产物。工具动作必须同时属于研究工具集合和可信启动方提供的工具目录。

- `search.query` 返回 `ToolResult.data.sources`，每项包括 `source_id`、`url`、`title`、`snippet` 等来源字段。
- `search.fetch` 接收已观察到的来源 URL/ID，或任务中明确提供的公开 URL。成功正文回执使用 `data.source_id`、`data.url`、`data.status="fetched"` 和 `data.text`。
- 回执放入 `Observation.payload`，真实证据 ID 放入 `Observation.evidence_event_ids`。失败回执不能授权产物或证明正文已获取。
- 研究文件限定为工作区内相对 `.md/.txt` 路径。写入的引用必须出现在来源回执里，角色自动附加正文获取状态。
- `artifacts.export` 完成后，提交必须使用实际回执里的完整产物 ID、版本和 hash，并引用可见来源事件。
- 原始网页和摘要作为数据提供给模型。权限、目标身份、工具目录和可见范围仍由框架及工具网关核验。

URL 的 DNS、重定向、实际网络目的地和响应大小由搜索网关继续核验。正文与结论之间的语义支持关系需要 Reviewer 和独立评测结合实际材料检查。

## 独立开发案例

`fixtures/dev/researcher/` 中保留原有 `basic.json`。新增五个带固定 `model_responses` 的模拟案例。

| 文件 | 要检查的行为 |
| --- | --- |
| `official_source.json` | 从搜索回执选择官方来源并请求正文 |
| `empty_results.json` | 搜索无结果时向用户澄清项目身份 |
| `conflicting_sources.json` | 保留不同版本来源的差异及适用范围 |
| `body_unavailable.json` | 正文失败时明确使用摘要并标记未核实项 |
| `search_timeout.json` | 返回可追踪的超时失败和恢复状态 |

Python 测试直接注入 `MockModelClient`、真实公开类型和工具目录，覆盖正常动作、一次修复、伪造引用/证据/产物、越界路径、任务状态独立、外部 scope 记忆拒绝和网络异常脱敏。

```bash
python -m pytest tests/agents/researcher/test_researcher.py
```

上述案例使用固定模拟模型回复，实际联网质量、真实模型规划行为与付费用量由真实 API 验收单独记录。
