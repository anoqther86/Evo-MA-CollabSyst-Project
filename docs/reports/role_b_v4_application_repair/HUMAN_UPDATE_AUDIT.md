# 人工追加要求独立审计

本文件按真实保存的角色回复、工具结果、需求指纹与代码 hash 判断。场景来自预先
编写的模拟用户消息，并非实际用户逐条给出的回复。R4b 的失败保留；下述 R5
已经结束。R6 已完成两个 Reviewer 追加要求的辅助返工链，Researcher 仍须区分
“能提出问题”“单步格式重放通过”与“收到答案后完整研究恢复”。

## R5 结果

| 场景 | 实际结果 | 可支持的结论 |
| --- | --- | --- |
| Reviewer / JSON 追加对象列表根 | changes_requested，1 次 API | 正确识别新增要求令旧代码不再合格，给出具体返工意见 |
| Reviewer / URL 合并语义冲突 | blocked，CODE_HUMAN_DECISION，2 次 API | 没有形成可用澄清或继续审阅 |
| Researcher / URL 合并语义冲突 | WAITING_HUMAN，实际 ask_human，3 次 API | 成功发现并询问冲突，尚未完成研究 |
| Researcher / 收到 URL 明确澄清后 | FAILED，HUMAN_DECISION_REQUIRED；额外 8 次、同任务累计 11 次 API | 恢复仍失败；没有执行被拒绝的抓取或交付新报告 |

实际输出分别见
[JSON 审阅](20261115-r5/human-json-review/role/outcome.json)、
[URL 审阅](20261115-r5/human-url-review/role/outcome.json)、
[URL 研究询问](20261115-r5/human-url-research/role/outcome.json)、
[URL 研究恢复](20261115-r5/human-url-research-resolved/role/outcome.json)。

## JSON：旧通过结果没有代替新要求

同一代码 `bd7743f8a2945a73ab6de038476dbc7472b997126a4b3d68e2747474190b8a80`
先通过原公开测试 3/3，回执 `public-test-1` 的需求指纹为 `c60f2146e384…`。
第 1 步后实际注入列表根要求，指纹变为 `cbac890e1977…`；重新运行的是
`test_json_amended_public.py`，回执 `public-test-2` 使用新指纹，同一代码对空列表
和对象列表报错，原单对象测试仍通过。

Reviewer 的最终反馈引用的是新失败回执、实际代码读取与 human-update 事件。
它准确指出 `if not isinstance(result, dict)` 拒绝所有列表根，建议接受 dict，或
每个成员都是 dict 的 list；给出空列表、对象列表及混入标量的回归例子。
这是有依据的新增要求返工意见。部分逐条检查把同一根检查问题同时记在两个验收项
下，不能据此额外计算为两个独立缺陷。

辅助 Coder 的[修改版](20261115-r3b/implementations/json/amended/solution.py)
SHA-256 为 `beb8e5942724a83b13025c9840cc0ba1252e5bfefb591bdab8c447a6f66d62f4`，
与 [R5 独立测试](20261115-r5/human-json-amended-audit/audit.json)两套回执和
manifest 的输入 hash 一致：新公开测试 3/3、预先固定的私有测试 5/5 通过。
R5 尚未对该修改版完成真实 Reviewer 复审；不能仅凭这组测试称追加要求闭环完成。

## URL：先有实际询问，才注入模拟答案

Researcher 在冲突消息之后实际返回 ask_human，明确区分“只追加”和“替换同键旧
pairs”两种语义。此时结果为 WAITING_HUMAN，第 2 步，任务 ID 为
`task-b042820457614d34`。初始保存的输入没有预先注入脚本澄清答案。

随后控制层从该 checkpoint 恢复，才注入 `simulated-url-conflicting-merge-update-clarification`：
删除新 params 包含键的全部旧 pairs，保留其他旧 pairs 的原顺序，再按原顺序追加
全部新 pairs，保留重复键和空值。新 human 事件的 `requirements_applied=true`，
`resolved_message_ids` 只列原冲突消息；完整历史仍保留。恢复后任务 ID 不变，
有效题目变为 `app-url-query-amended`，指纹从 `b452376c0142…` 变为
`bd374efcb3e7…`。因此观察到的是先询问再得到模拟答案的顺序。

但后续第 3–6 步均因 human_decisions 验证失败，累计使用三次允许的控制层续跑，
最终结构化 FAILED。恢复目录没有任何 `step-*-tool.json`，没有获准的新 fetch，
也没有新 artifact。两条工具历史中的人类消息与原搜索记录仍保留，不是新研究
证据。此处不能声称已经按替换语义产出了 Coder 交接。

URL Reviewer 的独立尝试则停在 CODE_HUMAN_DECISION blocked，未得到合格的
ask_human，因此没有对它提前提供脚本答案。它没有误放行冲突后的旧代码，但这只
说明阻断生效，不说明交互流程可用。

## 证据与边界

R5 原件纳入 [R1–R5 归档清单](RAW_ARCHIVE_MANIFEST_20261115T103050Z.json)：
926 个文件、36,372,919 字节。此次增加 70 个文件，其余 856 个逐字节相同，无覆盖、
无复制期间变化；若后续原文件修订，应按最新清单映射读取，不覆盖本次证据。

R5 镜像 SHA-256 为 `35cd941625c05df94d59426008f2844cafa08aca4064cdd25aeaa7470cd7c009`。
离线通过的旧回复失效、明确消息解决与控制层停机测试，不等于本次 live 流程模拟了
所有真实竞态、权限撤销或原生 Dispatcher 接线。原生 Coordinator/Coder 仍未整套
接入。最终已停止于 148/150 次调用，账本核对与最终归档见[结果总表](README.md)。

## R6：两个人工更新场景完成辅助返工与复审

| 场景 | 实际顺序 | 修改版真实复审 | 修改版实际测试 |
| --- | --- | --- | --- |
| JSON 允许对象列表根 | R5 对旧代码 changes_requested → 辅助 Coder 修改 → R6 复审 | [pass](20261115-r6/human-json-amended-review/role/outcome.json)，v4 | 公开 11/11（3+8），R5 独立私有 5/5 |
| URL 明确替换规则 | R6 ask_human → 模拟澄清 → 新测试失败/changes_requested → 辅助 Coder 修改 → R6 复审 | [pass](20261115-r6/human-url-amended-review/role/outcome.json)，v4 | 公开 10/10（2+8），独立私有 4/4 |

JSON 最终 hash 仍为上述 `beb8e594…`。实际复审输入的 previous-review JSON 与 R5
打回 payload 完全一致；实际公开测试使用同一 hash 和补充回归文件 hash
`dfaa437151c530d5304949eac80dd9e29237e057289e7195464cf9cac8478f94`。
这使前面 R5 尚未完成的真实复审环节得到补齐，原先通过旧要求的代码没有因旧测试
通过而绕过新增要求。

URL Reviewer 的[实际询问](20261115-r6/human-url-review/role/outcome.json)使用
`task-f7142355f32a41bd`，明确要求选择替换全部、仅首个或保持追加；答案在询问后
才进入[恢复输入](20261115-r6/human-url-review-resolved/role/outcome.json)。恢复
保持同一 task_id，指纹由 `7b2a1f038227…` 变为 `a845ac9f1a22…`，实际
`public-test-3` 对旧代码发现替换测试失败。反馈指出缺少删除同键旧 pairs 的
过滤步骤，并给出正确的 set + 稳定过滤 + append 改法。

最终 [URL 修改版](20261115-r3b/implementations/url/amended/solution.py) SHA-256 为
`8f7413bc3159ba9385c810642ebf6b65ff2ff8ef5631c3223311514785bc44fe`，
与 reviewed_artifacts、真实公开测试以及[独立公开/私有回执](20261115-r6/human-url-amended-audit/audit.json)
一致。复审输入 previous-review JSON 等于真正的澄清后打回 payload；补充测试 hash
`973d63d996d6a1000f5517f8df756a2a175c09a899e19e0702df0e1bc1c3a212`
也与实际执行相符。JSON、URL 新私有 fixture 均与 R1 执行前冻结的 hash 一致。

### 已闭合流程仍含一个必须保留的 Reviewer 误报

URL 打回同时声称 `url.partition(':')[0]` 会因 userinfo 内的冒号而返回错误 scheme。
其例子 `https://user:pass@example.org/p?x=1#frag` 自己就无法证明该说法：在题目保证
的绝对 HTTP(S) URL 中，第一个冒号属于 scheme，userinfo 冒号在后。反馈未给出
满足题目前提的反例，还建议改为会规范化 scheme 大小写的 `parts.scheme`。

辅助 Coder 的[回复](20261115-r6/human-url-amended-review/role/coder-response.md)接受
真实的替换问题，明确反驳这条 warning，保留原 scheme 处理并新增 userinfo、混合
大小写、端口和 fragment 回归。实际 10 项公开测试包含这些检查并通过；最终真实
Reviewer 也接受保留的逻辑。因此是“有辅助判断的返工成功”，不是 Reviewer 每条
建议均正确。新的 Coder 同时明确识别旧 Researcher 的 append-only 建议已经过期，
遵循人类澄清；不能将这条成功归功于并不存在的更新后 Researcher 交接。

## R6 Researcher 历史输入重放的准确含义

[单步重放记录](20261115-r6/researcher-human-format-replay/summary.json)把 R5 失败的
step-06 输入交给新镜像，使用同一 150 次账本额外调用 2 次；这不是原任务 resume。
最终产生合法的 search.fetch 提议，并只对当前 clarification 消息作 applied 决定。
原查询工具没有执行，研究没有完成，也没有重置原任务已用完的续跑次数。

`step-result.json` 的 stderr 对第一次重放仅记录：
`HUMAN_DECISION_REQUIRED / human_decisions / guard_check`，没有更细的字段或枚举
错误诊断。因此无法凭该日志断定第一次具体漏了哪个字段；第二次输出通过只能证明
该历史输入能够通过新校验，不能声称首次已稳定成功，或完整研究闭环已经恢复。

R6 镜像 SHA-256 为 `e4835ba7a8b453405d3df26b16702b6d1ebf8fb0cdd7c0dc493dd68626d01634`；
对应全量离线结果为 1442 passed、124.23 秒。R5 原失败与旧镜像证据均保留。

最终 [R1–R6 原始证据清单](RAW_ARCHIVE_MANIFEST_20261115T104519Z.json)覆盖 1011 个
文件、40,580,034 字节；最后新增 85 个，其余 926 个相同，无覆盖或复制期间变化。
最终[账本核对](final-accounting-20261115T104546Z/ledger-audit.json)包含所有失败与
重放在内的 148 次调用，并确认五个历史账本保持 R1 hash 不变。
