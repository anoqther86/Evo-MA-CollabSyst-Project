# Researcher v2：逐条主张的证据对应

入口为 `evo_ma.agents.researcher:ResearcherAgentV2`，可无参数实例化。`ResearcherAgent` 仍保留 v1 提示词和规则，用于对照。v1 仅增加默认提示词、版本、guard 和诊断的挂钩；默认诊断不改变 v1 行为。公共 `TaskInput`、`AgentContext`、`AgentReply` 契约不变。已冻结配对实验的提示词版本为 `researcher-v2`；当前诊断改版为 `researcher-v2-diagnostic-1`，必须另存镜像与结果，不能覆盖或合并成原实验结果。

2026-11-14 后续修复批次已验证该诊断版的完整写入、导出、提交：最终 HKUST 三轮 3/3，官网小规模同题验证 1/1。正式角色与实际文件网关的离线集成测试还覆盖跨步重新实例化、可信回执恢复及错误提交 hash 修复；不是仅单步写入成功。[本轮证据](../reports/role_b_v2_repair/README.md)

本文所列回归测试仅使用固定输入与模拟模型，不产生 API 费用。测试证明约束可以执行，不构成真实研究质量提升的结论；真实模型实验与诊断运行应以各自独立保存的记录为准。

## 写入时的主张记录

在 `files.write` 动作的 `resume_state.claims` 中提供 1–6 条记录，模型必须覆盖报告中的重要事实。每条有且仅有以下六个字段：

```json
{
  "claim_id": "C1",
  "statement": "Batch mode supports 64 records.",
  "source_url": "https://docs.example.org/export/v2",
  "quote": "The exporter supports 64 records only in batch mode.",
  "evidence_event_id": "event-source-1",
  "limitations": "Batch mode only; no other mode was established."
}
```

上例为合成说明，不是实际网页事实。`statement` 与 `quote` 各不超过 600 字符，`limitations` 不超过 300 字符，主张 ID 不重复。正文加自动附上的证据表最多 8 KiB UTF-8；整个恢复状态还受公共契约的 8 KiB 上限约束。

先写完 `arguments.content`，再从中逐字复制 `statement`。若子串包含 Markdown 粗体或字段标签，应保留这些字符；只允许规范化空白。`quote` 复制对应正文回执的 `data.text`，`evidence_event_id` 必须取同一 `Observation.evidence_event_ids`，不能填写 `source_id` 或 `request_id`。诊断版提示词提供完整、无题目答案的写入模板，明确 claims 放在 `resume_state` 中。

v2 检查：

- `statement` 在模型提供的原始报告正文中出现，允许空白差异；不能只靠自动表格补出正文没有的主张。
- URL、事件 ID 和引用片段必须指向同一份成功的 `search.fetch` 回执；引用片段只能规范化空白，不改写数字、大小写、否定词或标点。
- 报告里的来源 URL 必须属于这些主张记录。单有可访问 URL，或某个别的来源的事件，都不满足要求。
- 搜索摘要、失败回执、错误 request_id、无事件、空正文及其他工具的数据不能冒充正文。正文记录须有 `tool_name="search.fetch"`、`status="fetched"`、有效 URL 与非空 `text`。
- 合法的 `requested_url` 与重定向后最终 URL 可以引用同一正文，但来源事件仍需一致。
- 截断的正文只可支持所见片段；证据表自动标记 `partial; full source not verified`。未截断记录标为 `complete returned text`，仅指该次回传文本完整，不代表实时联网或语义结论正确。

表格包含主张、片段、来源、事件、适用条件和获取范围。模型不要重复生成该表。后续步骤可只保留小型进度状态，不必在每次回复中重复全部 claims。

## 网关回执与提交绑定

控制层必须验证固定角色的回复后实际写文件，再把验证后的六字段 claims 存入真实写入回执。不能从模型自报的“已验证”对象制造工具结果。可使用 `v2.validate_claims(raw, content, context)` 做相同的机械检查；该函数不判断结论与证据之间的语义支持。

```json
{
  "tool_name": "files.write",
  "path": "research.md",
  "sha256": "实际写入文件的 SHA-256",
  "validated_claims": ["上面的六字段对象；此处仅表示结构"]
}
```

随后成功导出的 `ToolResult` 需要包含实际 `artifact_refs` 及：

```json
{
  "tool_name": "artifacts.export",
  "paths": ["research.md"],
  "file_sha256": {"research.md": "实际导出文件的 SHA-256"}
}
```

提交时只信任这些成功、未截断且有真实事件的回执：写入必须早于导出，路径和文件 hash 一致，文档 `ArtifactRef.sha256` 必须与文件 hash 相同；同时引用所有主张的来源事件及对应导出事件。恢复状态里伪造 claims 或产物状态不能替代真实回执。当前 v2 使用直接 Markdown/TXT 文档产物的字节 hash；若 C 导出的是归档包，需要另行对齐包内文件证据，不应将归档 hash 假装成文件 hash。

来源可由受信任工具从实际网页或明确标注的公开/合成快照取得。原 `source_origin`、`cache_reused` 等上下文信息继续保留，固定开发快照不能声称是新联网结果。源 URL 检查不进行联网；实际 DNS、网络访问和权限仍由工具网关负责。

## 与 Reviewer 共用的机械检查

`evo_ma.agents.evidence` 提供：

- `normalize_whitespace(text)`、`quote_matches(quote, text)`。
- `source_evidence(context)`，返回只读 `FetchedSource` 记录，包含最终 URL、允许的 URL 别名、正文、真实事件、partial 标记和 request_id。
- `match_source_evidence(sources, source_url=..., quote=..., evidence_event_id=...)`，无法对应时抛出 `ValueError`。

**片段存在不等于结论成立。** 例如“仅在 batch 模式支持 64 条”的真实片段，不能支持“所有模式都无条件支持 64 条”。当前确定性检查会验证片段、正文声明和事件对应，不能自动证明推理正确、适用条件充分，也不能保证模型已经枚举所有重要事实。模型提示词要求逐条覆盖并保留限制；Reviewer 的语义审查及独立评测负责发现遗漏、过度推断和冲突处理错误。测试中明确保留了这种反例，避免把结构验证宣传成事实判分。

## 验证

诊断版对每次回复验证失败生成 `researcher_validation_failure` 事件。字段只包括版本、尝试次数、安全分类、白名单字段名／错误类型和固定修复提示；不输出 Pydantic 的 input/context、任意额外字段名、正文、引用片段或异常原文。可信 worker 可只保留分类元数据。两次都失败时，最终 `INVALID_REPLY` 消息保留两次安全分类，即使日志接收器未配置也不会完全丢失原因。类别包括 `CLAIM_STATEMENT_NOT_IN_REPORT`、`SOURCE_QUOTE_EVENT_MISMATCH`、`CLAIM_SCHEMA_INVALID`、`REPLY_SCHEMA_INVALID` 等；未识别错误统一归为 `ACTION_VALIDATION_FAILED`。

历史失败未留存原始模型回复，无法仅凭最终 `INVALID_REPLY` 倒推出确切原因。诊断版旨在定位并减少格式歧义，离线通过不代表原失败原因已确认或真实任务质量已提升。

```bash
python -m pytest tests/agents/researcher -q
```

覆盖 v1 对照行为、正常引用、空白规范化、数字/否定词错配、伪造事件、引用与来源错配、摘要冒充正文、失败回执、重定向、部分正文、冲突来源、证据表转义、字节上限，以及提交时的写入/导出/hash/事件绑定。所有示例是固定的开发输入和模拟模型输出，未向角色提供独立评测答案。
