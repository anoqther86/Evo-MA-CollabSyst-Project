# Role B v4 应用闭环修复：实验结果

本轮目标**部分达成**：已完成五个应用的**辅助返工与实际复审链**，以及两个新增
人工要求的 Reviewer/Coder 辅助闭环。真实 Reviewer 指出核心问题后，
由 Codex 辅助 Coder 修复并补充公开回归测试，随后重新执行测试及真实 Reviewer
复审。五个最终版本均获 pass，独立私有测试也通过。

这不等于两个角色已经可靠完成全部工作。最新 R4b 正常代码对照仍只有 **3/5 放行**；
错误代码对照有 **4/5 形成返工反馈、1/5 blocked**。Researcher 四题交付的是 partial，
CSV 完整研究仍失败。R6 已完成 JSON 新要求打回→修改→复审，以及 URL 询问冲突→
澄清→打回→修改→复审；Researcher 在 URL 澄清后的完整恢复仍失败。两个历史输入
单步重放通过，只验证动作格式，没有执行新工具或完成研究交接。
本轮全部工作留在本地，未 push GitHub。

## 结果入口

| 材料 | 用途 |
| --- | --- |
| [Reviewer 独立质量审计](REVIEW_QUALITY_AUDIT.md) | 对照误报、过度判断、完整返工证据和版本匹配 |
| [Researcher 独立质量审计](RESEARCH_QUALITY_AUDIT.md) | JSON 交接可用性、引用配对和 partial 状态判断 |
| [人工更新独立审计](HUMAN_UPDATE_AUDIT.md) | 实际追加要求、澄清顺序、新测试及恢复失败 |
| [队友接入交接](../../modules/ROLE_B_V4_APPLICATION_REPAIR_HANDOFF.md) | 代码审阅、工具回执、用户更新与部分交接的控制层接法 |
| [本轮 API 配置](../../modules/ROLE_B_APPLICATION_REPAIR_V4_API.md) | 固定供应商、镜像、凭据入口和独立 150 次额度 |
| [独立评测材料](../../../fixtures/dev_eval/role_b_v4_application_repair/README.md) | 原三题、新两题、公开/私有测试及模拟用户更新 |

## 实际完成的五条返工链

返工输入来自 **R3b seeded-review 的实际反馈**，最终复审来自 **R4b**。已核对
复审上下文中的 previous-review 与原反馈 payload 完全一致；代码文件、复审引用、
实际读取、公开测试和私有测试的 source hash 均匹配。不能将其改称 R4b 同批次
五个错误对照都顺利返工，因为 R4b SQLite 对照实际 blocked。

| 应用 | 真正发现并修复的问题 | 最终版本 | 复审可见测试 | 独立私有测试 | 真实复审 |
| --- | --- | --- | --- | --- | --- |
| CSV | 按物理行和逗号拆分，无法正确处理引用字段 | v3 | 10/10 | 8/8 | [pass](20261115-r4b/csv-repaired-review/role/outcome.json) |
| SQLite | debit 后提前 commit，credit 失败无法整体回滚 | v3 | 7/7 | 7/7 | [pass](20261115-r4b/sqlite-repaired-review/role/outcome.json) |
| asyncio | worker 普通异常后 sibling 未清理；后续补充 aggregate 异常与重复取消处理 | v4 | 8/8 | 6/6 | [pass](20261115-r4b/asyncio-repaired-review/role/outcome.json) |
| JSON | 未设置逐对象 hook，根和嵌套重复键被默认覆盖 | v3 | 10/10 | 6/6 | [pass](20261115-r4b/json-repaired-review/role/outcome.json) |
| URL query | 转为 dict 后合并重复键，破坏追加完整 pair 序列的要求 | v3 | 9/9 | 6/6 | [pass](20261115-r4b/url-repaired-review/role/outcome.json) |

“复审可见测试”合计 **44 项**，由原公开 smoke tests 和辅助 Coder 新写的公开回归
测试组成；它们不是隐藏独立基准。独立私有测试合计 **33 项**，在角色之外执行。
实际测试结果与完整 hash 见[独立审计](REVIEW_QUALITY_AUDIT.md)。

Coder 没有照单全收错误反馈：CSV 正确的金额上限被保留，asyncio 的异常类型与
清理问题被分开处理。asyncio 初次修复虽通过行为断言，日志仍出现未取回的 aggregate
future 异常；该版本及结果保留，最终 v4 再处理这一问题并增加公开回归测试。
这个额外诊断包含辅助控制者参与，不能全部归功于 Reviewer 自动发现。

## 正常与错误对照仍暴露的问题

| 批次 | 正常版本正确放行 | 错误版本可返工结论 | 主要限制 |
| --- | --- | --- | --- |
| R3b | 3/5 | 5/5 changes_requested | CSV 范围、URL scheme 误报；错误版本的部分附加理由也有误 |
| R4b | 3/5 | 4/5 changes_requested，1/5 blocked | CSV 正常误报消失，但 SQLite 出现新误报；URL 仍误报；SQLite 错误对照被证据校验阻塞 |

R4b SQLite 正常版本被错误地断言“手动 BEGIN 无法 rollback”；URL 正常版本被错误
地断言 parse_qsl 没有解码，另附 scheme 误报。asyncio 的真实 worker-failure 清理
缺陷仍被扩大为未证明的 timeout 和异常类型问题。最终修复获 pass 不会消除这些
历史误报，也不能证明模型看到相同正确代码时会稳定给出相同结论。

两批对照输入代码相同，但镜像、角色代码和部分可见上下文发生变化，不是严格单变量
对照。当前结果没有证明误报率整体降低；下一步应同时衡量误报、漏报、阻塞率和逐条
反馈准确性，不能只看“错误代码被打回了多少”。

## Researcher 实际交付

| 题目 | 已有研究输出 | 尚存问题 |
| --- | --- | --- |
| JSON | R2 DONE，handoff=partial | 实现建议有用；C1/C4 的复合陈述超过对应引用范围，未执行应用被错误当作研究缺口 |
| asyncio | R3b DONE，handoff=partial | 有文档与清理建议，但组合实现行为保留缺口；初次 Coder 修复未由该报告指导 |
| URL query | R3b DONE，handoff=partial | 使用较新版本文档，Python 3.11 适用性仍有缺口；未执行设计也被列成 gap |
| SQLite | R4b DONE，handoff=partial | 引用写出了事务模式条件，但无条件建议 with conn 保证原子性；对题目允许的 autocommit 连接不成立 |
| CSV | 最新 R4b FAILED | 没有成功最终研究交接，不能按已有代码通过来替代 Researcher 成功 |

因此当前是 **4/5 交付部分研究、1/5 未完成**，不是 4/5 完整研究成功。
DONE 仅表示提交动作结束；complete/partial、引用语义覆盖与后续应用正确性必须
分别判断。研究引用确实来自实际抓取正文，也仍需检查“一条引用是否支持整条判断”。
四份交付报告共 22 条引用均匹配实际来源/事件，但这不是语义正确率。SQLite 的设计
遗漏尤其说明：正确引用可以被用成不适用的建议。实际 Coder 采用显式 BEGIN，不能
用其通过结果反推研究建议正确；尚无新的 SQLite 真实回测证明该研究遗漏已修复。

## 人工追加要求：R4b 已观察结果

这些消息来自预先编写的**模拟用户测试**，不是实际聊天用户逐条给出的答案。
控制层记录需求指纹和实际注入步骤，旧完成证据失效，但机制存在不代表角色已经
正确处理内容。

| 角色 / 场景 | R4b 实际结果 | 判断 |
| --- | --- | --- |
| Researcher / JSON 允许对象列表根 | 新建议改为 dict 或 list[dict]，包含空列表及成员检查；提交 partial | 对追加内容有响应，但仍误把未执行设计当作研究 gap |
| Researcher / URL 保留、替换、重复键冲突 | 未实际澄清，继续提出原追加逻辑并提交 partial | 不能算冲突处理成功 |
| Reviewer / JSON 更新 | 最终 blocked，CODE_EVENTS | 没有形成合格的追加要求审阅意见 |
| Reviewer / URL 冲突 | 最终 blocked，CODE_EVENTS | 没有完成澄清与随后审阅闭环 |

原始记录位于 `20261115-r4b/human-*/role/outcome.json`；最终状态需结合归档映射读取。
上述失败保留，不会被之后的 R5 结果覆盖。

R5 对 JSON 的新要求给出正确 changes_requested：旧公开测试虽 3/3 通过，新测试
实际显示空列表与对象列表被拒绝；反馈指出根检查位置并给出具体改法。辅助修改版
通过新公开测试 3/3、私有测试 5/5。Researcher 对 URL 冲突
实际 ask_human 后才收到模拟澄清，但恢复经过三次允许的续跑仍因 HUMAN_DECISION
验证失败，未执行新抓取或交付。R5 的 URL Reviewer 同样 blocked。

R6 最终真实结果如下；这里增加的是两种需求变化场景，不是两个额外应用题目：

| 更新场景 | 已完成的辅助流程 | 真实复审 | 修改版公开测试 | 独立私有测试 |
| --- | --- | --- | --- | --- |
| JSON 新增对象列表根 | R5 打回 → Coder 修改 → R6 复审 | pass | 11/11（3+8） | 5/5 |
| URL 从追加改为替换同键旧项 | R6 实际询问 → 模拟澄清 → 打回 → Coder 修改 → 复审 | pass | 10/10（2+8） | 4/4 |

URL 返工反馈仍有误报：声称 `partition(':')[0]` 会因 userinfo 中的冒号出错。
Coder 反驳该建议，保留正确的 scheme 逻辑并补回归；最终复审通过。因此闭环完成
依赖辅助 Coder 的判断，不能等同于所有 Reviewer 反馈准确。两条新链的源码 hash、
新要求测试、真实反馈及澄清顺序见[人工审计](HUMAN_UPDATE_AUDIT.md)。

R6 另外对两个 Researcher 历史失败输入做了单步重放：URL 提议合法 search.fetch
（2 次 API），CSV 提议合法 files.write（1 次 API）。两个工具均未执行，没有新
导出或完整交付。CSV 提议仍存在实际语义缺陷：splitlines 使引用字段中的换行丢失；
引用格式通过并未证明给 Coder 的方案正确。详见[研究审计](RESEARCH_QUALITY_AUDIT.md)。

## 测试与适用范围

最终 R6 冻结代码的离线回归结果为 **1442 passed，124.23 秒**。对应镜像 SHA-256 为
`e4835ba7a8b453405d3df26b16702b6d1ebf8fb0cdd7c0dc493dd68626d01634`。
此前 R5 为 1429 passed、122.56 秒；更早一轮为 1381 passed、约 102 秒。
离线回归通过不代替真实模型行为和引用语义质量。
应用侧的 44 项公开/回归与 33 项私有检查见前表，它们与角色单元测试是不同层级。

原 CSV、SQLite、asyncio 三题保留为对照，同时增加 JSON、URL 两题，通用机制不按
这三题的名字或植入缺陷写分支。不过五题仍是固定开发集，真实执行均为 Python
3.11 标准库应用；不能宣称已经验证任意开放题、Java/C++ 应用或生产级工程。

本轮 Coordinator/Coder 由 Codex 临时辅助，原生 Dispatcher/Coder 尚未完成整套
接线。自动停止、权限撤销、真实用户消息认证、需求修订与在途旧回复拒绝仍必须由
控制层实现。完整接法见[交接说明](../../modules/ROLE_B_V4_APPLICATION_REPAIR_HANDOFF.md)。

## 原始证据与费用口径

R1、R2、R3、R3b、R4、R4b、R5、R6 原始报告、失败记录、账本前后快照、代码和回归文件均
按字节归档。`RAW_ARCHIVE_MANIFEST_*.json` 记录每个文件的 SHA-256；若已有文件与
源目录最终版不同，旧文件保持原状，新版放入 `_source_revisions/<时间>/...`，
以最新清单的 `source_path → archive_path` 为准。不会覆盖失败或早期状态来美化结果。

最终[归档清单](RAW_ARCHIVE_MANIFEST_20261115T104519Z.json)覆盖 **1011 个原始文件、
40,580,034 字节**；最后增加 85 个文件，其余 926 个一致，无覆盖、内容冲突或复制
期间变化。历史清单同样保留。

仅复制报告目录，未读取或复制凭据库。初始归档的路径/凭据模式检查没有发现候选；
原始账本保留的是调用与 token/cache 统计，不包含用于调用的密钥。

使用 `application-repair-v4`、官网 DeepSeek `deepseek-v4-pro`，本轮共享上限
150 次 HTTP attempts，失败与修复同样记账。全部调用停止后独立核对为 **148/150**，
剩余 2 次未使用；148 条供应商响应均完整上报下列统计，角色校验失败仍计入调用：

| 指标 | 本轮最终值 |
| --- | --- |
| 输入 token | 2,705,730 |
| 输入缓存命中 | 1,469,184 |
| 输入缓存未命中 | 1,236,546 |
| 输入命中率 | 54.30% |
| 输出 token | 151,244 |
| 总 token | 2,856,974 |

[最终账本与独立核对](final-accounting-20261115T104546Z/ledger-audit.json)同时确认五个
历史账本 SHA-256 全部与 R1 起点一致，没有清零或挪用旧额度。此命中率是本次混合
开发调用的描述统计，没有配对实验证明改动造成了提升。未查询实际货币扣费，不
推算或虚构 CNY 金额。

## 下一步优先项与本轮边界

- Researcher：先修复建议的语义正确性和必要前提，再复测 CSV 完整交付与 URL 澄清后
  的完整恢复；不能以单步格式通过替代。SQLite 事务条件遗漏也没有新的完整真实回测。
- Reviewer：用同一正确代码多次对照，降低误报和证据校验阻塞；逐条判断 issue 是否
  真的成立，保留反例与 Coder 对错误建议的反驳。
- 联动：接入原生 Dispatcher/Coder，并验证真实消息入口、权限变更和在途旧回复。
  当前五条代码链及两个人工更新链包含 Codex 辅助协调与 Coder，不是全自动系统。

本轮调用和归档已经收口；代码、测试和结果仅在本地，未 push。已验证的辅助闭环
保留为成果，完整 Researcher 交付、评审稳定性与条件化建议仍是未达成部分。
