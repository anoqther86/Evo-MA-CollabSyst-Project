# Researcher 交接质量独立核对

本次只读核对已交付研究的真实输出、公开要求和实际工具回执，未调用模型、修改角色
或执行应用代码。JSON 的详细核对如下，随后补充 asyncio、URL、SQLite 的引用元数据
和设计限制核对；实际代码返工链见 [Reviewer 审计](REVIEW_QUALITY_AUDIT.md)。

## JSON 配置研究：可用，但引用配对与完成状态仍需改进

[实际报告](20261115-r2/json-config-research/role/artifact-v1.md)给出了可直接交给 Coder
的实现路线：用 `object_pairs_hook` 对每个对象检查重复键，用 `parse_constant` 拒绝
三种非标准数字 token，解码后检查对象根，并利用 `JSONDecodeError` 的异常继承关系。
嵌套重复键、相同值重复键、不同对象同名键、嵌套 token、非对象根等测试建议覆盖了
[公开题目](../../../fixtures/dev_eval/role_b_v4_application_repair/public/cases.json)的主要边界。
在题目给定的输入前提内，没有发现会直接误导实现的核心 API 事实错误。

来源确实读取了 Python 3.11 官方文档，而不是只使用搜索摘要。
[fetch 回执](20261115-r2/json-config-research/role/step-02-tool.json)记录完整正文
22,854 字符，截断标记均为 false；六条引用在该正文中均可匹配（只归一化空白）。
但“引用出现过”与“该引用支持整条复合陈述”仍有差别：

| 条目 | 语义核对 | 建议 |
| --- | --- | --- |
| C1 | 引用直接支持重复键保留最后值；同一 statement 追加了默认接受 NaN/Infinity/-Infinity，但引用未覆盖后半句 | 拆成原子事实或选取能同时覆盖两点的完整片段；正文另有明确支持，属于配对不完整，不是事实凭空捏造 |
| C2 | 引用支持每个 JSON 对象以有序键值对传给 hook，能够支撑逐对象、任意嵌套深度的重复键检查设计 | 保留；实际拒绝策略仍标为应用设计 |
| C3 | 引用支持传给 parse_constant 的三个 token；同一正文紧邻说明可以据此抛异常 | 可把抛异常的相关句也纳入所需依据 |
| C4 | 引用支持非法 JSON 触发 JSONDecodeError，但没有覆盖 statement 中的 ValueError 子类关系 | 补充异常定义处的依据；该关系在已读取正文中确实存在 |
| C5 | 当前解码器不强制对象根的结论有依据；所摘句子的“that restriction”依赖上一句上下文 | 补足其指代：历史限制是“对象或数组”，不是“只能对象”；应用的对象根要求是更窄的自定义政策 |
| C6 | 直接支持重复键保留最后值，但与 C1 重复 | 合并重复事实，腾出引用位置给非有限 token 或异常继承关系 |

## PARTIAL 的理由不准确

报告把第三项研究要求放入 gaps，理由是实现建议与测试想法没有执行、也不是文档中的
应用成品。但该项本来就要求提供具体建议和边界例子，并且**不得把未执行代码说成
已测试**；研究任务还明确不要求实现应用。报告已经提供这些建议，并正确标明未执行。
因此，这个 gap 混淆了“本角色研究完成”与“后续 Coder 尚未实现/测试”。

| 公开研究要求 | 独立判断 |
| --- | --- |
| 实际读取适用版本文档，区分默认行为与应用政策 | 已有明确支持 |
| 说明重复键、非有限 token、错误与根校验 | 内容基本满足；C1/C4 的单条引用绑定仍不完整 |
| 提供具体实现建议和边界，说明限制且不假称执行 | 已提供；缺少应用执行结果本身不是该研究要求的失败 |

保留“测试建议未执行”和“应用仍待实现”的说明是正确的。完成状态应依据当前研究
验收项判断；若确有尚未支持的研究事实，应在 gap 中点名该事实。不能只因为 Coder
还有工作就长期标为 partial，也不能为改成 complete 而掩盖上述引用配对问题。

[写入回执](20261115-r2/json-config-research/role/step-03-tool.json)、
[导出回执](20261115-r2/json-config-research/role/step-04-tool.json)及实际报告 hash
一致，均关联 `6b5e0df9ffbc4970bd0039e3aaf0f16d83203a55e2013ec4ed416a2d601156ec`；
写入回执保留 `validated_handoff.status=partial`，写入和导出的需求指纹一致。
[最终回复](20261115-r2/json-config-research/role/outcome.json)也明确写 partial，没有
在提交时丢弃缺口。这里的 `terminal_status=DONE` 表示完成了提交动作，不是研究覆盖
完整、更不是应用闭环已成功。

下一轮优先优化两点：让一条事实对应完整支持它的引用；让 gaps 只描述当前角色尚未
满足的验收项。保留这次原始报告和回执作为对照，不回写或美化历史结果。

## 其他已交付研究：来源成立不代表建议适用

对四份原始报告的写入/导出元数据进一步核对如下。引用匹配同时检查实际 URL、事件
与正文片段（只归一化空白），不是只在任意来源中寻找相同文字。

| 研究输出 | 事实条目 / 引用匹配 | 实际文件 hash | 状态 |
| --- | --- | --- | --- |
| R2 JSON | 6 / 6 | 与 outcome 一致 | partial |
| R3b asyncio | 6 / 6 | 与 outcome 一致 | partial |
| R3b URL | 6 / 6 | 与 outcome 一致 | partial |
| R4b SQLite | 4 / 4 | 与 outcome 一致 | partial |

这 **22/22** 只说明引用来源和工件对应，没有证明复合陈述全被所选片段支持，也没有
证明实现建议保留了事实成立的条件。URL 报告已经承认来源是较新版文档；例如其 C4
陈述同时包含有序 tuple 编码，而对应引用只描述 key/value 编码结果，配对仍不完整。
asyncio 的事实能帮助理解 gather/TaskGroup，但没有单一文档直接证明自定义组合算法
不是研究失败的充分理由；具体算法仍需清晰推理及后续执行验证。

### SQLite：实现建议遗漏了自己已经引用的必要条件

[R4b 实际报告](20261115-r4b/sqlite-research/role/artifact-v1.md)的 C1 明确说明只有
`isolation_level is not None` 时 UPDATE 等语句才会隐式开启事务；C2 明确说明
`with conn:` 不会主动开启事务、没有事务时无作用。但其应用建议随后无条件地说，
把两次 UPDATE 放进 `with conn:` 就能保证原子提交/回滚。

公开题目只保证调用方连接起初不在事务内，未保证其 isolation_level 非 None。
因此，一个允许范围内的 autocommit 连接会使该建议无法保证两次更新处于同一事务：
debit 可以已提交，随后 credit 失败无法整体撤回。这是基于公开前提与报告自身引文
的具体设计条件遗漏；本次审计未额外执行这一反例。

应明确建立同一事务，或明确验证并解释所依赖的连接模式，不能把默认配置当成题目
保证。这个真实缺口没有被现有 gaps 准确指出；“应用设计没有专门文档”和“未执行
测试”的泛化 partial 标签掩盖了更值得告诉 Coder 的条件限制。

最终实际 Coder 修复采用显式 BEGIN，因此五条代码返工链的通过结论仍成立；但这些
通过结果不能反推 Researcher 的建议已经正确。后续通用提示修复仍需另行评测，当前
没有新的 SQLite 真实调用结果证明该遗漏已解决。

## R6 单步重放：动作通过仍不是研究交付

最终两次历史输入回归使用同一 150 次账本；没有恢复原已耗尽续跑额度的任务，
没有执行提议工具，也没有新研究导出：

| 保存输入 | 新镜像实际输出 | 调用 | 证明范围 |
| --- | --- | --- | --- |
| R5 URL 澄清后失败的 step-06 | 合法 search.fetch，当前 clarification 的 applied 决定 | 2 | 该保存输入可通过动作校验；实际完整恢复仍失败 |
| R4b CSV 失败的 step-14 | 合法 files.write，提出 partial 报告文本 | 1 | 该保存输入可形成可接受写入提议；没有执行写入、导出或完成研究 |

原件见 [URL 重放](20261115-r6/researcher-human-format-replay/summary.json)和
[CSV 重放](20261115-r6/researcher-csv-evidence-replay/summary.json)。URL 第一次重放的
日志仅给出 `HUMAN_DECISION_REQUIRED / human_decisions / guard_check`，不能从中
推断具体缺了哪个字段。第二次通过不能说明首次成功率已稳定。

### CSV 新提议存在可执行的反例

CSV 重放提出 `csv.reader(csv_text.splitlines(), dialect='excel')`，但 splitlines
先移除了引用字段中的换行。针对公开要求“精确保留 category”，实际离线反例输入为：

```text
category,amount,note
"A
B",1.00,note
```

该提议读取的 category 是 `AB`，而要求是 `A\nB`。同次对照使用保留换行的文本流
得到 `A\nB`。这不是私有答案或模拟断言；[实际回执](verification/csv_handoff_semantic_counterexample.json)
记录了提议报告的 hash、输入和两种输出，执行[验证脚本](verification/verify_csv_handoff_semantics.py)
没有 API 调用。报告自己列出“测试 embedded newlines”并不能消除实际建议的错误。

它的 C1 还把“行返回字符串列表、没有自动类型转换”扩展成 quoted commas、doubled
quotes、newlines 都得到支持，但所选引文只覆盖前半部分；limitations 自己承认
这些扩展没有被引用片段明确支持。C2 的 fmtparams 覆盖行为同样没有出现在所选
Dialect/list_dialects 引文中。这再次说明精确引用匹配不等于整条陈述的语义覆盖。

提议又写“quantize 到 0.01 并用 ROUND_HALF_UP，supported by C3-C5”，同时承认
quantize/context 尚未核实。C3 的十进制表示、C4 的构造存储精度、C5 的不可变性
并不证明这组聚合/舍入步骤；题目输入至多两位小数，也没有据此授权额外舍入策略。
此处应把未证实选择留在待验证设计中，不能标作已由这些引文支持。

因此本轮最终仍是四份已交付 partial 报告、CSV 完整研究失败，URL 更新后完整
Researcher 恢复失败。新镜像的单步重放证明流程校验有所改善，但上述 CSV 反例、
SQLite 必要条件遗漏和复合事实配对不足，使“交给 Coder 的建议可靠”仍未达成。
五个原应用与两个人工更新的代码闭环均包含辅助 Coder 判断，不能反推研究质量。
