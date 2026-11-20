# Role B v2 修复、完整闭环与同题复测

2026-11-14，本地分支 `feat/research-review-v2`。本轮未 commit、未 push；v1 基线仍为 `cc34ece92087c4394b99d1d1edf0cfa5d3ad40bb`。Researcher 已真实完成写入、导出、提交，Reviewer 的已知引用与事件绑定阻塞已修复。最终 HKUST 三轮中 v2 **21/21** 完成；按公共字段契约事后审计后 v1 也是 **21/21**，本批不支持“v2 整体更强”的结论。

## 修复内容

- Researcher 保留 `researcher-v2-diagnostic-1`，补齐正式角色与实际文件网关的闭环回归。真实运行输出文件，核对来源主张、写入回执、导出文件字节 hash，再提交；不是只验证模型回答或单步写入。恢复时重新构造角色实例，清空自报 claims 仍须从可信写入回执恢复。[实际导出的报告示例](hkust-final-three-repeats/repeat-01/case-07-v2/artifact-v1.md)
- Reviewer 当前为 `reviewer-v2-citation-repair2`。严格原文片段、URL、来源事件和当前报告绑定保持不变；新增可诊断的有界修复，单步包括 JSON 修复在内最多两次模型调用。仅在唯一真实来源可确定时补充遗漏的来源标识，不覆盖明确写错的值，不代写引文或结论。
- 首次三轮又发现最终提交/issue 引用了不可见事件 ID。第二次修复将该特定错误送回模型，并列出实际可见 ID；仅在当前报告及来源完整可用时允许修复，最终仍经原有权限、版本和引用检查。缺失、截断、陈旧或未授权证据不能借修复通过。
- 本轮真实日志记录了 **7 次** `QUOTE_NOT_EXACT → REPAIR_STARTED → REPAIR_SUCCEEDED`，修复调用全部计费记账。伪造、错绑、缺证据、修复耗尽和正常通过均有离线测试；日志只保留安全诊断字段。[逐次审计](usage-audit.json)

## 全部批次，含失败

| 批次 | v1 原冻结成绩 | v2 原冻结成绩 | HTTP 调用 | 总 token |
| --- | ---: | ---: | ---: | ---: |
| [HKUST 目标验证](hkust-targeted/summary.json)，case-04/07 | 未安排 | 2/2 | 4 | 20,296 |
| [官网同题交叉验证](direct-crosscheck/summary.json)，case-04/07 | 2/2 | 2/2 | 10 | 46,242 |
| [第一次 HKUST 三轮](hkust-three-repeats/summary.json)，repair1 | 21/21 | 20/21 | 65 | 296,447 |
| [事件 ID 修复目标验证](hkust-event-fix-targeted/summary.json)，case-05 | 未安排 | 1/1 | 1 | 5,008 |
| [最终 HKUST 三轮](hkust-final-three-repeats/summary.json)，repair2 | 20/21 | 21/21 | 62 | 284,040 |

第一次三轮的 v2 失败是 case-05 的不可见事件 ID，任务状态 `FAILED`，保留原输出与分母。其 Researcher 已为 3/3，坏报告检出 9/9，但好报告仅 8/9 完成；不能只拿误放行 0/9 表示整体成功。修复后重跑完整三轮，没有选择性替换旧失败。

两次正式三轮均预先冻结 `checks-v2.json`。campaign 在每轮前后检查数据、评分规则、源文件及镜像 hash；两个 manifest 均记录 `freeze_status=verified_unchanged`、`code_changes_during_campaign=false`。[首批 manifest](hkust-three-repeats/campaign_manifest.json)、[最终 manifest](hkust-final-three-repeats/campaign_manifest.json)

## 最终同题比较与评分契约审计

最终原冻结评分的 v1 一次 case-06 被误扣：合法审阅在 `observed` 写报告错误的“99.9% 保证”，在同一 issue 的 `expected` 写来源没有该百分比保证。旧规则却要求 `observed` 还含否定词。其实际 verdict 为正确的 `changes_requested`，报告 hash 和证据均正确。

全部付费调用结束后新增 `checks-v3.json`，只修正 case-06 的 observed/expected 字段分工，继续要求同一 issue 同时匹配两侧。它复用现有 `review_decision_v2`，没有更改通用评分代码、角色代码或原始输出。新增 24 项测试覆盖 expected 单独出现、不同 issue 拼接、错误 verdict/hash、未完成等不能得分。该调整是明确标注的**事后契约审计**，不是预先冻结成绩；旧批次真实角色失败仍然失败。[审计 manifest](hkust-final-contract-audit/audit_manifest.json)、[审计结果](hkust-final-contract-audit/summary.json)

| 最终 HKUST 三轮指标 | v1 | v2 |
| --- | ---: | ---: |
| 原冻结独立完成 | 20/21 | 21/21 |
| 事后字段契约审计完成 | 21/21 | 21/21 |
| Researcher 完整闭环 | 3/3 | 3/3 |
| Reviewer 完成（契约审计后） | 18/18 | 18/18 |
| 好报告正确通过 | 9/9 | 9/9 |
| 坏报告可操作缺陷检出（契约审计后） | 9/9 | 9/9 |
| 坏报告误放行 / 好报告误拦截 | 0/9 / 0/9 | 0/9 / 0/9 |
| HTTP 调用（含修复） | 30 | 32 |
| token | 121,524 | 162,516 |
| 执行总耗时 | 92.96 秒 | 146.53 秒 |

审计未增加 API 调用。v2 本批整体 token 与耗时更高；代价换来了更严格且可恢复的证据校验，但不能仅凭实现推断实际研究质量更高。三轮只是 **7 个不同合成开发题各重复 3 次**，不是 21 个独立留出题。来源为相同合成快照，记忆与反思关闭，版本先后交替；不证明联网搜索、开放语义蕴含、课程隐藏题表现或统计显著改进。

## 免费验证

| 验证 | 结果 | 证据 |
| --- | --- | --- |
| repair1 镜像全套离线回归 | 507 passed / 20.78 秒 | [日志](offline-tests.txt)、[JUnit](offline-first-junit.xml) |
| repair2 最终角色镜像全套离线回归 | 523 passed / 29.17 秒 | [日志](offline-final-tests.txt)、[JUnit](offline-final-junit.xml) |
| 评分契约 v3、审计脚本与评测入口后续回归 | 98 passed / 16.60 秒 | [日志](evaluation-contract-v3-tests.txt)、[JUnit](evaluation-contract-v3-junit.xml) |

98 项包含新增的 24 项契约测试，并与全套中的评测测试重叠，不能相加为一次 621 项运行。最后一次全套之后仅更新主机评分配置、审计/评测入口和文档，角色执行代码未变。测试在 WSL + Apptainer 中禁网运行；真实 API 测试单独见上表。

## 版本与复现

两次正式三轮均使用公开数据 hash `527815d20a494384d61c3556fa5797dc887674bfb0b8e05904ddf6ef856fee15` 和预先选定的 `checks-v2.json` hash `b191bde1d82932943a3672cd9f04ae957c91e669166864de5bf8bf997f17bff8`。事后 `checks-v3.json` hash 为 `db64ef977345d04775b5a34e64f55d8774c1a184ded896f620b7cf9d921dca36`。

| 执行快照 | SHA-256 |
| --- | --- |
| 第一批 repair1：`role-b-v2-repair1-python311.sif`（另存保留） | `f7900fc4aec318161807319fa8d1985784502d35fab7aa9480a91b307bf4422e` |
| 当前 repair2：`role-b-v2-repair-python311.sif` | `35ba32d80974f1c6df51b016fd5222e4d3e03124a56afb13fb6e25a59edb637a` |

镜像均在本机 `/home/aurora/evocollab-sandbox/images/`，最终镜像 root 所有、0444，只复制角色运行源码，不包含私有判分配置。历史 v1 与最初 paired-v2 镜像、账本和[前轮报告](../role_b_v2/README.md)保留。原始 Linux 报告根目录为 `/home/aurora/evocollab-sandbox/reports/role-b-v2/repair-20261114/`，本目录是可交接证据副本，不含凭据。

后续入口默认 `contract-v3`；复现本轮原冻结规则必须显式 `--checker-revision contract-v2`。离线审计使用 `scripts/local/rescore_role_b_v2.py --checker-revision contract-v3`，指定本轮原始目录及新的输出目录；完整参数见该脚本的 `--help`。真实重跑仍消耗同一持久账本，不重置额度；具体入口见[交接](../../modules/ROLE_B_V2_HANDOFF.md)、[预定协议及后续说明](../../modules/ROLE_B_V2_REPAIR_PROTOCOL.md)。

## 费用

本轮共 **142 次 / 652,033 token**，v1 66 次、v2 76 次，均低于每版本 100 次上限；HKUST 132 次、官网 10 次。所有目标验证、失败输出、修复与对照都包含在内，账本与逐步报告完全对账，无未知 usage 或进行中预留。付费调用已经停止，剩余额度不自动用满。

按列明的较高参考价格及预算换算假设，学校约 **HKD 12.71**，官网约 **HKD 0.58 等值**，合计约 **HKD 13.29 等值**。这不是实际扣费，没有查询余额或账单。详细单价、公式、平台差别、旧账本一致性见[费用审计](COSTS.md)与[最终账本快照](budget-snapshot.json)。

## 交接边界

本轮完成了指定的两个阻塞修复与同题对照。公共 `TaskInput/AgentContext/AgentReply` 保持兼容，默认 registry 未替换，v2 由可信入口显式选择。当前真实闭环是单文件 Markdown/TXT；与队友 C 的多文件归档回执及完整四角色生产调度仍应另行集成。下一阶段质量实验应引入独立新题及人工盲评，而不是继续反复优化这 7 道已知开发题。
