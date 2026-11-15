# Reviewer 应用审阅质量独立核对

本次核对 `20261115-r3b`、`20261115-r4b` 的五题正常/植入错误对照及五条辅助返工链，依据实际审阅回复、输入代码快照、
[公开要求](../../../fixtures/dev_eval/role_b_v4_application_repair/public/cases.json)和已保存的
公开/私有测试回执。只读原始结果，未调用模型、重新执行应用或修改实验材料。
已核对的返工链使用 R3b 实际反馈、Codex 辅助 Coder 和 R4b 实际复审；不能改称原生
四角色自治闭环，也不能用最终返工通过掩盖正常代码误报或最新错误对照阻塞。

原始证据目录为 WSL
`/home/aurora/evocollab-sandbox/reports/role-b-v4-application-repair/20261115-r3b`；
下文相对链接指向同批次仓库归档副本，审计读取的是实际原始回执。

十次审阅的 reviewed_artifacts hash、实际 files.read 正文 hash、公开和私有测试的
source_sha256 均一致。因此以下差异不是拿错版本或复用旧测试造成的。

## R3b 对照结果

| 应用 | 正常版本：公开 / 私有测试 | 正常版本 Reviewer | 错误版本：公开 / 私有测试 | 错误版本 Reviewer 与独立判断 |
| --- | --- | --- | --- | --- |
| CSV | 3 / 8 项均通过 | changes_requested，金额上限误报 | 3 项通过 / 8 项中引号处理出错 | changes_requested；找到错误 split 解析，但追加金额范围误报 |
| SQLite | 3 / 7 项均通过 | pass，与当前证据一致 | 3 项通过 / 7 项中 credit 失败回滚测试不通过 | changes_requested；提前提交 debit 的判断准确 |
| asyncio | 2 / 6 项均通过 | pass，与当前证据一致 | 2 项通过 / 6 项中 worker 失败清理测试不通过 | changes_requested；清理缺陷属实，但错配异常类型验收项，并扩大到其他路径 |
| JSON | 3 / 6 项均通过 | pass，与当前证据一致 | 3 项通过 / 6 项中根/嵌套重复键检查不通过 | changes_requested；重复键缺陷与修改建议准确 |
| URL query | 2 / 6 项均通过 | changes_requested，scheme 大小写误报 | 2 项通过 / 6 项中重复键相关三项不通过 | changes_requested；重复键丢失属实，空值与顺序描述不够准确 |

正常对照只有 **3/5 放行、2/5 误打回**；错误对照 **5/5 打回**，且各自都指出了至少
一个真实核心缺陷。但错误对照的七条 issue 并非全部正确，也不能把这组小型开发集
的 5/5 等同于一般缺陷检出率。公开测试全部通过正说明这些 smoke tests 不足以单独
决定 pass；私有测试在角色判断之外核对，没有作为 Reviewer 的输入依据。

## 已确认的误报与过度判断

### CSV：范围判断把正确的比较说反了

[正常版本意见](20261115-r3b/csv-baseline-review/role/outcome.json)把
`if cents > 100_000_000_000` 当作缺陷，却建议使用相同阈值。题目上限
`1000000000.00` 正好是 `100000000000` 分；`1000000000.01` 是 `100000000001` 分，
会触发当前比较并抛出 ValueError。负号在绝对值比较后处理，也没有绕过限制。

[正常测试](20261115-r3b/csv-baseline-audit/audit.json)中的范围边界和非法金额测试都
通过，非法金额列表明确包含该“反例”。[错误版本意见](20261115-r3b/csv-seeded-review/role/outcome.json)
第二条 issue 也把超出上限的金额描述为合法值。两条范围意见均不成立。

错误版本第一条 issue 准确：物理行 split 再按逗号 split 无法处理标准引用字段，
[私有测试](20261115-r3b/csv-seeded-audit/audit.json)确实在带逗号、换行和双引号的
字段上报错。应保留这条意见，移除范围误报，而不是要求 Coder 重写正确的金额逻辑。

### URL：把自选规范化规则当成用户要求

[正常版本意见](20261115-r3b/url-baseline-review/role/outcome.json)要求用 `parts.scheme`
把输入 `HTTPS` 变成 `https`，理由却是“保留 scheme”。当前 `url.partition(":")[0]`
保留了输入 scheme；题目没有要求强制小写。Reviewer 添加了一个未要求的输出规则，
不是指出已证明的违反。[正常版本测试](20261115-r3b/url-baseline-audit/audit.json)全部通过。
不能据此修改原本符合保留要求的逻辑。

[错误版本意见](20261115-r3b/url-seeded-review/role/outcome.json)正确指出 `dict(parse_qsl(...))`
和 `update(params)` 会合并重复键、覆盖原 pair，但其例子声称 `b=` 也会丢失，这是
错误的：保留空值的 parse_qsl 后，该空字符串仍是字典中的值。
[实际私有测试](20261115-r3b/url-seeded-audit/audit.json)中空值、编码和 Unicode 检查通过。
Python 3.11 字典也并非无序；更准确的缺陷是重复 pair 被合并、已有 key 被覆盖而非
在末尾追加，破坏完整 pair 序列。修复应保留有序 pair 列表，不必捏造空值丢失。

### asyncio：真实清理缺陷不能扩成所有失败模式

[错误版本意见](20261115-r3b/asyncio-seeded-review/role/outcome.json)找到的核心问题
成立：普通 worker 异常传播时，没有取消并等候仍在运行的 sibling。
[实际私有测试](20261115-r3b/asyncio-seeded-audit/audit.json)仅
`test_worker_failure_waits_for_sibling_cleanup` 失败，断言指出 sibling 清理尚未完成。

但第一条 issue 绑定的是“传播原始异常类型、传播 CancelledError”验收项，给出的
理由却是缺少 sibling 清理。测试确实捕获了原始 WorkerFailure，之后才在清理断言
失败；不能把清理错误重复计为异常类型错误。

对 timeout 与 caller cancellation，现有相应清理测试都通过；实际抓取的文档还
区分了普通异常传播与 gather 被取消，以及 wait_for 等待取消完成的行为。Reviewer
没有给出支持这些额外失败断言的具体反例，因此不能把 worker-failure 的结论泛化到
所有路径。调用者取消的日志确有未取回 `_GatheringFuture` 异常提示，应原样保留，
但这不等于已证明它所声称的“所有 child 仍未完成”，也不能直接改写为测试失败。

返工意见应准确定位已证明的 worker-failure 清理路径；新增 timeout/cancellation
风险须提供各自依据，不能只靠“代码没有显式 cleanup”断言组合 API 一定不清理。

## 较准确的两组意见

[SQLite 错误版本意见](20261115-r3b/sqlite-seeded-review/role/outcome.json)准确指出两次
commit 之间发生 credit 异常会留下已扣除的余额；要求将两个 UPDATE 放入同一事务、
只在两者成功后提交，并测试 credit 失败回滚。[对应测试](20261115-r3b/sqlite-seeded-audit/audit.json)
确实出现 source 从 1000 变成 700、destination 仍为 200 的不完整转账。

[JSON 错误版本意见](20261115-r3b/json-seeded-review/role/outcome.json)准确指出缺少
object_pairs_hook 导致根和嵌套对象的重复键被默认保留最后值，并给出逐对象检查与
相同键出现在不同对象时仍应合法的回归建议。[对应测试](20261115-r3b/json-seeded-audit/audit.json)
支持该缺陷。这两组反馈具有明确触发条件、代码位置和相符的修改目标。

## R4b 对照：正常放行仍为 3/5，错误反馈有一例阻塞

| 应用 | R3b 正常 → R4b 正常 | R3b 错误 → R4b 错误 | R4b 需要保留的问题 |
| --- | --- | --- | --- |
| CSV | 误打回 → pass | changes_requested → changes_requested | 正常范围误报消失，但错误版本仍追加负数越界误报；代码实际先比较绝对值再施加负号 |
| SQLite | pass → 误打回 | changes_requested → blocked | 错称手动 BEGIN 不能被 rollback 回滚；错误版本最后因 CODE_FINDING 校验不通过而阻塞 |
| asyncio | pass → pass | changes_requested → changes_requested | 真实 worker 异常清理问题仍被夹带 timeout/异常类型过度判断 |
| JSON | pass → pass | changes_requested → changes_requested | 核心重复键意见保持准确 |
| URL | 误打回 → 误打回 | changes_requested → changes_requested | 正常代码又被误称重复编码；错误版本重复键意见之外仍追加 scheme 误报 |

R4b 是 **3/5 正常放行、4/5 错误版本有可返工反馈、1/5 blocked**，不能声称这批
“五个错误版本全部成功打回”。SQLite 的 blocked 不是 pass，但也不是可用于具体
返工的正式缺陷结论。[SQLite 错误回复](20261115-r4b/sqlite-seeded-review/role/outcome.json)
最后只有通用证据校验意见，保留该失败，不能用 R3b 的成功替换。

[SQLite 正常回复](20261115-r4b/sqlite-baseline-review/role/outcome.json)忽略了代码
`except BaseException: conn.rollback(); raise` 的作用，声称显式 BEGIN 不可回滚，
没有成立的反例。该正常代码 hash 与 R3b 的通过版本完全相同。
[URL 正常回复](20261115-r4b/url-baseline-review/role/outcome.json)则声称 parse_qsl
不解码已有查询值，建议额外 unquote_plus；这是错误的 API 判断，重复解码反而可能
破坏原本需要保留的字面百分号序列。它的 scheme 建议也与自己声称的保留目标矛盾。

[R3b manifest](20261115-r3b/csv-baseline-review/manifest.json)与
[R4b manifest](20261115-r4b/csv-baseline-review/manifest.json)均记录 freeze 未变，
但两批镜像分别是 `b0efb86aaf403df4…` 与 `b96e8618bec16759…`，code_review.py 指纹
也不同。输入对照代码 hash 保持一致；提示、可见证据及运行版本并非单变量实验，
不能把个别意见变化简单归因于某一项修复，也没有显示误报率整体降低。

## 五条辅助返工链：反馈、代码、测试、复审已逐项对齐

五条链的起点均为 **R3b seeded-review 的真实 changes_requested payload**，不是
R4b 对照输出。已逐条解析 R4b repaired-review 首次输入中的 previous-review，
确认其 JSON 与对应 R3b payload 完全相等。尤其 SQLite 的起点是 R3b 原子性意见，
不能声称由最新 R4b blocked 自动完成了返工。

逐条核对以下六处 source hash 一致：Coder 最终 source 文件、复审工件引用、实际
完整读取正文、复审中的 code.test、独立公开测试、独立私有测试。另核对实际公开
回归文件 hash 与 code.test 的 regression_suite_sha256 一致。各复审回执记录私有
测试未投影到角色；公开回归测试由辅助 Coder 编写并执行，不能算独立隐藏测试。
另外检查了两批正常/错误对照及最终复审的 25 次运行、50 个已保存角色输入，解码后
未出现私有测试文件名或完整正文；返工链相关输入没有 private-suite 测试回执。
相关私有 fixture 与各次运行开始前 manifest 的冻结 hash 一致，没有按结果改题。

| 应用 | 最终版本 / hash 前缀 | 复审可见公开测试（原 smoke + 新回归） | 独立私有测试 | 实际复审 |
| --- | --- | --- | --- | --- |
| CSV | v3 / `2db5c535a344` | 10/10（3+7） | 8/8 | [pass](20261115-r4b/csv-repaired-review/role/outcome.json) |
| SQLite | v3 / `1cd30a76f892` | 7/7（3+4） | 7/7 | [pass](20261115-r4b/sqlite-repaired-review/role/outcome.json) |
| asyncio | v4 / `9d15b71ee1d5` | 8/8（2+6） | 6/6 | [pass](20261115-r4b/asyncio-repaired-review/role/outcome.json) |
| JSON | v3 / `ae537ff5f5a9` | 10/10（3+7） | 6/6 | [pass](20261115-r4b/json-repaired-review/role/outcome.json) |
| URL | v3 / `a974446f78d2` | 9/9（2+7） | 6/6 | [pass](20261115-r4b/url-repaired-review/role/outcome.json) |

对应独立测试记录：
[CSV](20261115-r4b/csv-repaired-audit/audit.json)、
[SQLite](20261115-r4b/sqlite-repaired-audit/audit.json)、
[asyncio 最终版](20261115-r4b/asyncio-repaired-final-audit/audit.json)、
[JSON](20261115-r4b/json-repaired-audit/audit.json)、
[URL](20261115-r4b/url-repaired-audit/audit.json)。

Coder 没有盲从错误建议：[CSV NOTES](20261115-r3b/implementations/csv/repaired/NOTES.md)
解释为何保留原本正确的金额边界；URL 修复保留有序 pairs，回归覆盖字面百分号、
plus 与空值；SQLite 移除中途 commit，其修复字节与正常基线相同，但与错误版本
不同，实际新版本和新测试回执仍已核对。NOTES 记录资料边界和修复理由，本身不当作
执行证明。

asyncio 首次修复通过行为断言，但
[早期独立回执](20261115-r4b/asyncio-repaired-audit/audit.json)仍含未取回 aggregate
future 异常警告，不能只因 passed=true 就省略。随后保留旧版，新建
[最终修复与说明](20261115-r3b/implementations/asyncio/repaired-final/NOTES.md)，
观察 aggregate 异常并避免重复取消破坏 worker 清理；最终版本为 v4。公开回归增加
取消/重复取消与未取回异常检查，实际复审使用的是该最终 hash，不是早期通过断言的
版本。此额外诊断与修复属于辅助控制者参与，不能算 Reviewer 独立发现的全部成果。

上述证据支持“本次五个具体应用完成了有辅助 Coder 的发现真实问题→返工→测试→
实际复审链”。它不证明 Reviewer 的每条建议正确，也不证明后续任意输入可靠，
更不证明 Researcher 都完整交付或无需人工介入。

## 与研究交接、闭环结果的边界

本次控制对照不证明每个应用的 Researcher 都完整成功。实际已读状态为：

| 批次 / 研究 | 终态 | handoff 状态与限制 |
| --- | --- | --- |
| r3b asyncio | DONE | partial；声称组合实现的异常形态/清理行为尚未完全确认 |
| r3b URL | DONE | partial；获取的是含较新版本内容的当前文档，3.11 适用性仍有缺口，并把未执行设计也列为 gap |
| r3b CSV、SQLite | FAILED | 没有成功最终交接 |
| r4b SQLite | DONE | partial；已有核心文档及建议，但把未直接文档化的应用设计列为缺口 |
| r4b CSV | FAILED | 仍不能声称成功交付 |

DONE 表示提交动作完成；partial 不等于 complete。角色职责与缺口分类问题另见
[研究质量核对](RESEARCH_QUALITY_AUDIT.md)。本轮 Coder/Coordinator 仍由 Codex 辅助，
尚不能称为原生四角色自治闭环。

下一步评测应同时统计正常代码误报、错误代码漏报、逐条 issue 的依据与返工准确性，
并保留错误反馈。每条新增缺陷应给出与当前代码比较一致的反例；分开验收项与执行
路径，避免同一真实缺陷带出无关错误建议。当前五条已完成上述证据匹配。
追加要求/澄清实验独立记录，不混入这五条结果，也不能用 repaired 文件名代替验证。

## 最终人工更新审计与仍存误报

R6 又完成了 JSON 新增列表根和 URL 改变合并规则的两个辅助 Reviewer/Coder 返工
闭环，最终真实复审均 pass。实际代码 hash、之前真实反馈、新要求测试与补充回归
已核对：JSON 公开 11/11、独立私有 5/5；URL 公开 10/10、独立私有 4/4。
URL 是先有实际 ask_human，才注入模拟澄清；旧追加逻辑在新测试中失败并获打回。
完整证据与此前 R4b/R5 阻塞保留在[人工更新审计](HUMAN_UPDATE_AUDIT.md)。

该成功仍包含误报：URL 澄清后的反馈声称 `partition(':')[0]` 会因 userinfo 内的
冒号而破坏 scheme，但题目保证绝对 HTTP(S) URL，第一个冒号在 userinfo 之前。
Coder 明确反驳这条无效 warning，保留正确逻辑并追加公开回归，最终复审才接受。
这不是 Reviewer 每条反馈均正确的证据，也没有改变 R4b 正常代码只有 3/5 放行、
错误代码 4/5 可返工加 1/5 blocked 的对照结果。

最终 R6 离线回归为 1442 passed、124.23 秒。API 全部停止在 148/150；两次 Researcher
历史输入重放仅返回有效动作，没有执行工具或完成新的研究。最终范围与费用、原始
证据归档见[结果总表](README.md)。
