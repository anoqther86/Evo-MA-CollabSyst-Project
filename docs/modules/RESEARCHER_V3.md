# Researcher v3：紧凑证据附录与官方文档发现

入口为 `evo_ma.agents.researcher:ResearcherAgentV3`，当前提示词版本为 `researcher-v3-compact-revision3`，可无参数实例化。此前 v3 各版的真实失败与正式对照记录保留；不能用本次修复覆盖旧成绩。v1/v2 的实现、提示词和保存结果不变；控制器必须显式选择 v3。本模块没有调用模型、保存记忆或执行工具的隐藏循环，仍遵循一次 `step` 返回一个动作、至多一次模型修复的公共接口。

## 报告呈现

正文由模型按公开任务的语言、标签和格式要求生成。自动附录用 `C1 → 正文行号 → S1` 关联主张与证据，只列短原文及适用条件；来源 S1 集中列实际 URL、fetch 事件和回执中的 `source_origin`。同一回执被多个主张使用时只列一次，附录不再复制整条 statement，也不改动原正文。跨行或相互包含的主张因此不会因插入标记而失去精确匹配。

自动标签目前支持英文、中文：优先识别公开 goal/acceptance 中明确的语言要求，否则根据正文文字选择。它不要求所有任务输出英文；其他语言的正文和原文引文仍由模型提供，自动标签并非通用翻译功能。引文保持来源原文，不为符合正文语言而翻译。没有明确来源类型的回执标记为 `unspecified`；不会因为 URL 看似公开就宣称实时联网。截断正文明确标为 partial，不能表示已核验完整来源。

示例布局（只是格式，不是任务答案）：

```text
## Evidence

- C1 (line 3) → S1
  - Quote: <原始来源中的连续片段>
  - Conditions: <该主张的适用条件或未确认范围>

- S1: <实际URL>; event: <实际事件>; origin: <回执标记>

Quotes establish provenance, not semantic support.
```

## 保留的检查

v3 复用原始工具/路径/URL/事件/产物检查，以及 v2 的 `validate_claims`、`_validate_submission`。仅绕过 v2 表格渲染器，替换为紧凑附录，不修改 v2 文件。

- write 仍要求 1–6 条六字段 claim；statement 必须出现在实际正文，quote 必须精确匹配相应成功 fetch 的正文，URL 与事件必须属于同一回执。空白可规范化，数字、否定、标点和大小写不改写。
- query 的主题标签、snippet、记忆内容和模型提供的验证字段都不能替代 fetched body。
- 正文引用只可来自本次匹配到的 claim 回执及其真实重定向别名；全文连同附录最多 8 KiB。
- submit 仍绑定实际 write 的 `validated_claims`、path/hash、之后的 export 和实际 ArtifactRef，并要求主张 fetch 事件及 export 事件。resume_state 中伪造的验证结果无效。当前范围仍是单个 Markdown/TXT 文件。
- 更新操作会与同一路径最近的成功 write 或可变路径 read 回执比较 hash。可变路径读取必须正文 hash 一致且没有不可变 ArtifactRef；旧版本 artifact read 不能把当前状态回退。发现旧 hash 时返回安全分类 `STALE_WRITE_HASH`，让模型在原有两次调用预算内改为导出已写好的报告，或先读当前文件再编辑，不代填 hash、不自动执行动作。若尚无可变路径回执，沿用原行为；文件宿主始终负责最终并发修改检查。
- revision2 在每一步的 system prompt 末尾追加可信执行状态摘要：按路径列成功且 claim 来源有效的 write、最近可变文件 hash，以及时间顺序/path/hash/ArtifactRef 均匹配的实际 export。摘要不读取 resume_state，不抄入正文或来源原文，不把其他文件的操作判为任务完成；最多 8 个近期路径、8 KiB，省略数量明确列出。模型仍自行选择 read/export/update/submit。每步使用实例浅拷贝，不修改共享实例或类的提示词，避免复用时串入其他任务的 hash。
- write 规范化只更新 `resume_state.claims`，其他进度及 `applied_memory_ids` 保留。记忆使用必须由可见 verified memory 支持；本模块不会自动检索、反思或写入记忆。记忆不是当前任务的来源证据。

revision3 将引用关联失败细分为 `SOURCE_BODY_MISSING`、`SOURCE_URL_INVALID`、`SOURCE_EVENT_INVALID`、`QUOTE_NOT_EXACT`。精确摘录要求不变：HTML 转成纯文本后，内联链接可能留下如 `name ,` 的标点空隙，模型不能擅自还原成 `name,`。仅 quote 不匹配时，可从同一 URL/event 的实际正文选一个短近邻片段，作为明确标记为非指令的 user 修复提示；它不是自动替换、不是语义评分，也不保证主张受支持。该片段不进入 system prompt 或诊断日志。无有效近邻时仅给静态说明，所有修复仍合计至多两次调用。

实际 discovery 旧失败已确认 query/fetch 成功、正文完整且事件存在；因未保存被拒绝的模型原始输出，不能断言根因就是标点、错误 URL 或事件混用。该改版改善分类与修复反馈，不倒推或改写旧失败原因。公开任务要求 bullet 时，提示词强调逐行使用准确的 `- Label:`；不自动更改正文，也不改变冻结评分规则。

这些是机械出处约束，**不证明语义蕴含或主张覆盖完整**。例如从“仅批量模式支持 64 条”摘取真实引文，却声称“所有模式支持 64 条”，仍需独立 Reviewer 和评分器识别错误。更短的报告也不等于更高的研究质量。

## 有界官方索引

新模块 `evo_ma.tools.official_sources` 独立于原 `search.py`：

```python
from evo_ma.tools.search import SearchTools
from evo_ma.tools.official_sources import OfficialSourceIndex, OfficialSearchTools

index = OfficialSourceIndex()
generic_tools = SearchTools(query_backend=index)
official_tools = OfficialSearchTools(index=index)
manifest = index.manifest()
```

`OfficialSourceIndex` 是无网络、确定性排序的人工主题索引，可作为原 SearchTools 的 query_backend。`OfficialSearchTools` 另外在回执保留完整索引清单、hash、覆盖范围与来源标记；建议实验使用该入口，并在宿主清单冻结 `index.manifest()`。控制器维持同一 tools 实例时可使用查询返回的 source_id；该 ID 受 run、role 和 scope 限制，不能跨角色拿来 fetch。

默认版本 `python-stdlib-official-1` 仅收录 2026-11-14 已核验的三个官方文档入口：

- [Python 3.14 json](https://docs.python.org/3.14/library/json.html)
- [Python 3.14 pathlib](https://docs.python.org/3.14/library/pathlib.html)
- [Python 3.14 asyncio coroutines and tasks](https://docs.python.org/3.14/library/asyncio-task.html)

索引 hash 为 `46e67d87454d36650dc34d479d722f2a774a004116de372e6bbd0fecf6fb04a1`。它冻结的是发现元数据，**不是网页正文**；3.14 文档仍可能有补丁更新。query 回执标记 `curated_official_index`、`body_fetched=false`、`network_used=false`。查不到仅说明当前索引无匹配，不能推断整个网络不存在来源。

默认 fetch 仍实际调用原来的 `fetch_public`，保留逐跳公开 IP/重定向检查，成功回执标记 `public_web_fetch`。注入快照 fetcher 时保留其原 `source_origin`，未标记的注入后端记为 `injected_fetch_backend`。主题摘要从不充当正文。默认条目只允许明确核验的 HTTPS URL，域名过滤按主机名边界匹配。

## 验证范围

新增 Researcher v3 专项离线回归覆盖紧凑字节数、正文行号、重叠主张、语言标签、实际来源类型、partial、错引文/事件、query snippet 冒充正文、write/export/hash 绑定和记忆使用 ID 保留。官方索引专项覆盖排序、域名过滤、冻结 hash、入口 URL 限制、真实/注入 fetch 标记以及跨角色 source_id 拒绝。

这些测试使用固定模型/受控工具回执，不调用付费模型。真实 query→fetch→报告和同题版本对照由宿主单独运行，须保存模型、来源快照、工具回执、索引/源码/镜像 hash、所有失败及成本；不能将本地回归通过写成真实任务成功或隐藏测试表现。
