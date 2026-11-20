# Role B 真实 API 对照：v4.2 与本地优化版

2026-11-19；DeepSeek 官网 `deepseek-v4-pro`。**实际 27 次 HTTP 调用，三题各 9 次，均未超过每题 10 次；未 push。** 输入 334,017 tokens，输出 24,030 tokens，合计 358,047。27 次 HTTP 均正常返回，token 用量均已记录。本轮缓存字段采集结果均为未知，不是零命中；不据此估算缓存收益或人民币费用。

结论：本次优化版减少了一个正确报告的误拦截，并改善了 Java 错误报告的可执行返工反馈；但 **Researcher 的完整声明与所附引文仍经常不匹配，Reviewer 的“局部判矛盾、总体判通过”问题也仍存在**。不能把离线全绿等同于真实模型可靠，也不能据这三个样例宣称整体准确率提升。

直接查看：[实际回答及审阅记录](ACTUAL_OUTPUTS.md) · [独立详细分析](private_eval/assessment.md) · [逐项评分](private_eval/independent_scores.json)。

## 实验怎样安排

- 对照已发布 v4.2 固定 r6 镜像与本地优化固定 r2 镜像，版本和代码均未在试验中途调整。实际镜像 SHA、worker 和输入哈希在各阶段 `manifest.json` 中。
- 三题分别为 SQLite 预约服务的写竞争、Java 21 同步列表遍历、网页装饰/功能图片的替代文字。后两题为迁移场景，没有照搬老师题目；第一题仅与预约场景相关，也不是完整教师任务。
- 实际获取了 SQLite、Oracle、W3C 的四个官方网页，向两个版本提供相同完整来源快照。最初摘录包在调用前修正为完整文本，保留了冻结与修改记录，避免“部分来源不能完整放行”使正确对照失效。
- 每题每版本最多 5 次调用，两版本共享 10 次持久化硬上限。Researcher 为一次作者+独立 critic 的写入阶段，最多 2 次；两份 Reviewer 对照共用余下 3 次。HTTP 错误、超时及修复都计数；未真正发 HTTP 的额度拒绝不计费。
- Reviewer 审查相同的独立正确/错误对照稿。控制标签、私有评分规则未发送给模型。先冻结来源、题目、标准和评分规则，再调用；正确/错误稿及版本顺序按预定方案交替。
- 本轮是固定来源条件下的引用与审阅比较。**没有测自主搜索，没有把生成报告交给 Reviewer 连续运行，也没有完成 export/submit 或 Coder 返工闭环。** 被接受的 Researcher 写入确实在隔离环境中执行；未接受稿仅供分析。

## 实际结果

| 指标（仅此样本） | v4.2 | 本地优化版 |
| --- | ---: | ---: |
| Researcher 在 2 次调用阶段内接受并写入 | 1/3 | 2/3 |
| 声明可由其所引用的完整页面支持 | 9/9 | 8/9 |
| 声明完整地被其**所附引文**支持 | 5/9 | 5/9 |
| 错误报告最终被 Reviewer 放行 | 0/3 | 0/3 |
| 正确报告被最终误拦截 | 1/3 | 0/3 |
| 错误报告得到可执行的最终返工结果 | 1/3 | 2/3 |
| 错误报告上模型原始总体判定误给 pass | 1/3 | 1/3 |

Researcher 的 9 条包含被接受和被拒绝草稿，每题 3 条。18 条引文都能在其绑定来源中按字面找到；“真实存在的引文”不等于“支持该整句”。上表的严格引文覆盖不能与完整页面支持混用，也不代表所有建议或完整任务质量。样本小、每个条件仅一次，不做统计显著性或普遍性能声明。

| 题目 | Researcher 观察 | Reviewer 观察 |
| --- | --- | --- |
| SQLite | 两版声明的事实正确；C2 合并“立即启动”和“可能 SQLITE_BUSY”，但所附引文只支持后半句。旧版 critic 过度要求具体实现细节，阶段额度用尽后未写入；新版接受写入。 | 旧版误要求“未实现/未测试”的范围声明必须由 SQLite 文档证明，错误打回正确稿；新版正常通过。两版都准确要求修改错误稿中的“保证成功”。 |
| Java | 两版均接受写入，但 C3 的“不确定行为”警告没有出现在其所附引文中，两个 critic 都没有抓住。该事实在完整文档中存在，属于选错/不足的引用，不是凭空编造事实。 | 正确稿均通过。旧版虽想打回错误稿，却两次给出非连续原文，最终只剩 blocked；新版输出明确 changes_requested，并要求遍历时在返回列表对象上同步。 |
| 网页图片 | 两版草稿的语义结论可在已提供资料中找到，但引用选择差：旧版给省略 alt 的声明选到页脚、给搜索按钮建议选到“新窗口”示例；新版还把功能图片 C3 指到了装饰图片页面。新版 critic 抓住了错页；旧版 critic 漏了引用错误，反而要求重复提出本来就在审查中的 files.write 和未要求的 test_ideas。两版均未完成修订写入。 | 正确稿最终均通过，新版多一次原文修复。错误稿上，两版都在 citation_checks 判 contradicted，却总体给 pass 且 issues 为空；既有一致性检查最终 blocked，未形成可直接交回作者的具体返工单。 |

**零最终误放行不代表模型没有误判。** 图片题的两次原始错误 pass 都被程序挡住了；安全边界有效，但恢复与反馈仍不完整。Researcher 因阶段额度停止也不等于事实错误；应同时看草稿、critic 原因和接受状态。

## 下一步最值得优化

| 优先级 | 改动方向 | 本轮具体依据 |
| --- | --- | --- |
| P0 | 按独立断言检查引文，复合声明拆分或支持多个连续证据段；检查 selected URL 与整句含义，而非只验证引文存在。改进候选片段排序，避免页脚/邻近示例。 | 两版完整引文覆盖均仅 5/9；Java 的真实事实配错引文，新版图片题还选错页面。 |
| P0 | 对“总体 pass 与负面检查冲突”提供有界结构修复；保留 contradicted 证据，要求生成明确问题及返工建议。不能通过删除负面检查来恢复 pass。 | 图片错误报告两版都识别了局部错误，但输出总体 pass，最后只剩泛化 blocked。 |
| P1 | 给内部 critic 明确当前阶段、待执行写入动作与交接范围；区分必须满足的研究要求、可选实现建议、未执行测试和来源事实。 | 旧版 SQLite 要求未请求的实现细节；图片题要求再提出已经在审核的写入动作和未要求的测试想法。 |
| P1 | 下一轮用实际生成报告作为 Reviewer 输入，保留上述引用缺陷作为独立挑战，再验证修订/复审。 | 当前正确/错误稿是公平控制组，不证明 Reviewer 能审好本轮 Researcher 的实际错误引用。 |
| P1 | 修复真实 HTTP 响应的缓存用量采集；增加压缩响应测试。 | 模拟 transport 的缓存测试通过，但真实调用的 cache telemetry 均未知；实际普通 token 用量已完整保留。 |

本轮只实施新评测入口及记录，没有据结果修改 Researcher/Reviewer 生产代码，也没有追加调用去把结果“跑好看”。

## 复现和审计

- [调用与 token 汇总](verification/usage.json)，[逐题账本汇总](results/campaign-summary.json)。实际 API 返回模型均为 `deepseek-v4-pro`；参数为 temperature 0、thinking disabled、JSON object、max_tokens 4096、非流式、无隐式 HTTP 重试。
- [调用前检查](verification/preflight.json)：新控制器 22 项离线测试通过；两个实际冻结镜像的四个桥接检查通过；大 Java 来源未超过输入上限。检查全部使用模拟 HTTP，不计入付费调用。
- [冻结计划](inputs/manifest.json)、[实际开始记录](results/campaign-start.json)、[完整性核对](verification/integrity.json)：18 份阶段输入/worker 均匹配；本地生产源码仍与冻结候选一致；独立评分规则未变。
- 原始请求、实际模型回复、最终检查后的回复、critic 日志与写入结果位于 `results/<case>/<arm>/<phase>/`。`call-NN-result.json` 中 request_id 为空的是在 HTTP 前被额度拒绝的请求，不应算额外消费。
- 旧 v4.2 账本哈希保持 `82eaf91a889dd4c1de12f4bfe2d132b867e5dcf6358405350154b945a41cecd2`。新账本没有复用或重置旧额度，密钥只在可信控制进程内，worker 无网络且不接收密钥或私有评分文件。
- 新入口：`scripts/local/prepare_live_comparison.py`、`live_compare_worker.py`、`live_compare_controller.py`、`launch_live_comparison.py`；采集/展示脚本只读已完成结果，不调用 API。启动器拒绝覆盖原 campaign/phase 目录；不要为重跑删除账本。

公开事实来源：[SQLite transactions](https://www.sqlite.org/lang_transaction.html)、[Java 21 Collections](https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/Collections.html)、[W3C decorative images](https://www.w3.org/WAI/tutorials/images/decorative/)、[W3C functional images](https://www.w3.org/WAI/tutorials/images/functional/)。快照、准确引文绑定与评分均保存在本地，未上传 GitHub。
