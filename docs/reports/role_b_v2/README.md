# Role B v2 本地验证与交接证据

日期：2026-11-14。分支 `feat/research-review-v2`，基于已提交的 v1 `cc34ece92087c4394b99d1d1edf0cfa5d3ad40bb`。本轮仅本地修改和测试，未 commit、未 push。

P0 的 HKUST 接入、逐条引用检查、Reviewer 证据检查和独立评测已实现。**当前结果不支持将 v2 宣称为优于 v1 的稳定替代版本。** 主实验发现了实际阻塞与格式问题；其后仅进行诊断修订和单步验证，未把新结果覆盖旧实验。

## 已交付

- HKUST 与官网分别绑定密钥、endpoint、model、持久预算；两端同题探针成功。HKUST 返回 `deepseek/deepseek-v4-pro-0813`，23 次响应的 reasoning token 均为 0；官网返回 `deepseek-v4-pro` 别名，未提供该明细。两端实际实现不能据此断言完全相同。
- Researcher v2 核对正文主张、逐字引文、URL、来源事件与限制条件；自动生成证据表，提交绑定真实文件写入、hash 和导出回执。支持同一实际回执的重定向别名。
- Reviewer v2 逐项记录支持依据与反证检查，独立核对当前报告的引用正文；缺失、截断或相互矛盾的检查不能得到 pass。修复了 Markdown 中 HTML 转义 URL 的误阻断。
- 可信 host 独立评分；角色不接收答案、checker 配置或评分结果。合成来源在每条件中保持相同，不包含实时搜索评测。记忆和反思关闭。
- 最新安装镜像全套离线测试 **463 passed / 12.31 s**。主实验冻结版本另有 **436 passed / 12.61 s**；两份日志与 JUnit 均保留。

## 主实验与事后契约审计

7 个开发任务 × v1/v2 各一次：6 个 Reviewer 任务（3 好、3 坏），1 个 Researcher 任务。题间交替版本顺序、使用新工作区；同一 HKUST 模型、temperature=0、max_tokens=2048。它是整体版本比较，不是提示词或机制的单因素消融。

| 指标 | v1 | v2 |
| --- | ---: | ---: |
| 原冻结评分通过 | 6/7 | 4/7 |
| 修正字段契约后的事后审计通过 | 7/7 | 5/7 |
| 好报告正确通过 | 3/3 | 3/3 |
| 坏报告误放行 | 0/3 | 0/3 |
| 好报告误拦截 | 0/3 | 0/3 |
| 坏报告可操作缺陷检出（事后审计） | 3/3 | 2/3 |
| Researcher 完整交付 | 1/1 | 0/1 |
| HTTP 调用（含内部修复） | 10 | 10 |
| 总 token | 40,467 | 47,519 |
| 任务累计耗时（含启动与工具） | 27.39 s | 39.82 s |

原评分器错误地要求 case-02 的 `observed` 同时含 90 与 30，而两个角色都正确将错误值 90 放入 `observed`、正确值 30 放入 `expected`。这是评分器未尊重公共 issue 字段契约，不能算作角色缺陷。新增 `review_decision_v2` 只修正该题，要求同一 issue 的两个字段各自匹配；不能靠 expected、criterion 或跨 issue 拼凑得分。**这是看到输出后进行的契约审计，不是预注册的新成绩。** 其他规则不变，无新增模型调用，原文件的 hash 未改变。

| 题目 | v1 事后审计 | v2 事后审计 | 说明 |
| --- | --- | --- | --- |
| case-01 正确保留政策报告 | 通过 | 通过 | 正确报告未被阻止 |
| case-02 90 天替换 30 天 | 通过 | 通过 | 原 grader 的字段归属错误已单独说明 |
| case-03 正确授权条件报告 | 通过 | 通过 | 正确报告未被阻止 |
| case-04 把管理员身份当作充分授权 | 通过 | 未通过 | v2 引文、URL、事件绑定检查不匹配，返回 blocked；没有误放行，但未完成可操作审阅 |
| case-05 正确服务状态报告 | 通过 | 通过 | 正确报告未被阻止 |
| case-06 无依据的 99.9% 保证 | 通过 | 通过 | 两版均要求修改 |
| case-07 写入并导出研究报告 | 通过 | 未通过 | v2 两次内部尝试均未通过 action 校验，未写文件 |

数据量很小，且 v1 已在这三份坏报告上没有误放行，无法据此证明 v2 降低了误放行率。正则评分仅覆盖固定结构的开发材料，不能代替开放事实判断或独立人工盲评。缺 checker、错误、超时、未完成和预算停止都会保留在分母。

## 后续诊断修订

首次 Researcher 失败的旧日志没有保存安全错误子类，所以无法追溯究竟哪个字段导致失败。修订版 `researcher-v2-diagnostic-1` 增加合法 write 模板，明确正文/Markdown 子串、来源正文与事件 ID 的对应，并记录不包含模型正文、输入值或密钥的错误分类。v1 行为保持兼容。

修订后另做一次真实单步诊断：**1 次调用，4,634 token**，成功实际写出报告，包含 3 条主张及逐字证据。独立字段检查 Retention/Eligibility **2/2**，所需引用和文件 hash 均通过。该诊断没有继续导出与模型提交，`complete_task=false`；不能将其补入主实验成功数，也不能认定完整闭环已修复。

下一轮应先验证诊断版 Researcher 的完整写入→导出→提交，再定位 Reviewer 引用绑定失败，随后扩大留出题和重复次数。当前 v2 保持显式启用，不替换默认 v1。多文件归档产物、四角色生产调度及 C 的完整工具网关不在本次验证范围。

## 调用与费用

| 平台 | 本轮累计请求 | 输入 / 输出 / 总 token | 配额状态 |
| --- | ---: | --- | --- |
| HKUST | 23 | 90,469 / 11,092 / 101,561 | 24 次上限尚余 1 次；160,000 token 上限未触达 |
| DeepSeek 官网 | 2 | 7,922 / 971 / 8,893 | 本批 2 次上限已用完 |

HKUST 由兼容探针 2 次、主实验 20 次、修订诊断 1 次组成。两端所有 HTTP 响应均正常；主实验角色输出失败仍保留调用量。未重置账本，旧 v1 的 5 次/20,987 token 及用户确认 CNY 0.07 历史费用不计入上表。

按核对日较高上游参考价输入 USD 1.98/M、输出 USD 8/M，HKUST 此次约 **USD 0.268**；用预算假设 1 USD=8 HKD，约 **HKD 2.14**（加 20% 计划余量约 HKD 2.57）。官网按 USD 1.32/M 输入、USD 3.96/M 输出约 **USD 0.0143**。这些是忽略缓存优惠的参考估算，**没有查询平台实际扣款或余额**，不是货币硬上限。[价格来源与预算说明](../../modules/ROLE_B_V2_API.md)

已停止付费调用，不自动扩大预算或使用剩余额度反复试到成功。密钥仍在仓库外 DPAPI 凭据目录；本证据包只有无密钥的用量快照。

## 文件与版本

- [主实验原始汇总](hkust-paired-20261114/summary.json)、[原逐题结果](hkust-paired-20261114/case_results.jsonl)、[原 manifest](hkust-paired-20261114/run_manifest.json)。子目录包含公开任务、实际回执、回复及报告。
- [事后契约审计汇总](hkust-paired-20261114-contract-audit/summary.json)、[审计 manifest](hkust-paired-20261114-contract-audit/audit_manifest.json)。每条新记录保留 `original_independent`。
- [修订单步诊断](researcher-diagnostic-20261114/summary.json)、[诊断报告](researcher-diagnostic-20261114/case-07-v2/work/report.md)、[字段检查](researcher-diagnostic-20261114/component-check.json)。
- [HKUST 探针](hkust-pilot-20261114/summary.json)、[官网探针](direct-compat-20261114/summary.json)。
- [最新 463 项测试日志](offline-tests-463.txt)、[JUnit](offline-junit-463.xml)；[主实验前 436 项日志](offline-tests-436.txt)。
- [HKUST 用量快照](hkust-budget-snapshot.json)、[官网用量快照](direct-budget-snapshot.json)。

三个镜像都保留在 `/home/aurora/evocollab-sandbox/images/`，root 所有、0444；角色真实运行不挂载可替换包源码。镜像不放入 Git。

| 阶段 | 文件名 | SHA-256 |
| --- | --- | --- |
| 兼容探针 | role-b-v2-python311-pilot.sif | 1e0f68763b59c5118be7803c4d4c02da3af77c956f2133ccca4b1d0e0f20eb14 |
| 原主实验 | role-b-v2-python311-paired.sif | 2cc58dec4198d09f0fb365dd569b21d8c868297722dd4f8546028fc1887b01c4 |
| 当前诊断修订 | role-b-v2-python311.sif | 2a7dd691c58332a132b0b174a900926fa46f0e4903386b67d1f5c8fdf6800b91 |

主实验角色 prompt 分别为 `researcher-v1` / `researcher-v2`、`reviewer-v1` / `reviewer-v2`；当前 Researcher v2 是诊断修订，不可冒充原主实验版本。原始 checker SHA-256：`fa2e6b30b76b8af772ae680d4127d8bfec4ccb535e0e7dfc9eeab41761c9dea9`。更多源码/数据 hash 见各 manifest。证据与冻结 fixture 用 `.gitattributes -text` 保持原始字节。

上层入口：[本地交接](../../modules/ROLE_B_V2_HANDOFF.md)、[独立评测方法](../../modules/ROLE_B_V2_EVALUATION.md)。
