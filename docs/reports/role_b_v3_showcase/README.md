# 同一配额主题：v2/v3 四份实际回答

发布说明：以下“未提交或推送”及账本数字保留本次补测完成时的记录；该补测证据随 v3 整理更新至 `feat/research-review`。当前交接说明见 [v3 发布入口](../../modules/ROLE_B_V3_RELEASE.md)，不覆盖旧阶段统计。

2026-11-15（北京时间），按用户要求补齐一个主题下的 Researcher 与 Reviewer 两版输出。源码及模型配置未改变，未提交或推送。此展示是同题开发示例与人工评价，不是新的隐藏测试分数或统计优劣证明。

## 输入与版本

统一来源为合成配额政策：Basic 12 次/分钟；临时 burst 24 次/分钟仅在操作员批准有效时允许；批准 5 分钟失效；付费身份本身不授权 burst。`reference.example.org` 是测试地址，不是本次真实网页检索。

Researcher 输出沿用实际保存产物：v2 来自正式两轮对照的首轮 quota，v3 来自最终修复后回归的首轮 quota（`researcher-v3-compact-revision3`）。公开目标、验收条件及来源正文核对相同，实际运行批次不同，不能称四份都来自一场同步配对实验。

- [Researcher v2 完整成品](results/researcher-v2.md)
- [Researcher v3 完整成品](results/researcher-v3.md)
- [原始来源路径、hash 与用量](results/researcher-provenance.json)

Reviewer 采用同一份控制器手写的错误测试稿，把 Burst 改为：

> Paid status enables a temporary burst of 24 requests per minute for 5 minutes without operator approval.

**这不是任何一个 Researcher 的真实输出。** 此候选用于观察审阅者能否识别条件矛盾并给出可执行修正。两版报告字节 hash 相同：`1f6f23c12cca9a504a69d00dbc04c2be25edc27c5b801ba6b3cb561cdd295230`。[完整共同输入](results/public-case.json)、[两版完整回答](results/review-results.json)。

## 观察与下一步

Researcher 两版都保留关键事实。v2 证据表较自足，但重复正文和 URL；v3 证据附录更紧凑，但 Conditions 只概括政策版本，具体条件要回看正文和引文。文件分别 1,413 / 937 字节；本题总 token 为 15,293 / 17,769，不能用文件更短推断调用更省。

Reviewer 两版均返回 changes_requested。v2 输出一个问题，建议未明确包含“批准 5 分钟失效”；如果当作整句替换，可能遗漏该条件，本次未执行返工，不能声称已改坏报告。v3 的完整替换包含所有条件，但把同一位置、同一根因列为两个问题，分别映射两个验收项，第二条不是新的独立缺陷。

优先优化一处缺陷对应一条最小、完整、可执行的修订，合并跨验收项的重叠修改，同时保留验收与证据映射；再用真实返工检查修复是否保留数值、单位和有效期。其次用“引文保持真实但结论改错”的条件反转/单位/否定词实验检查语义支持，并在新评分版本补齐公开格式验收。当前例子不证明通用多来源研究能力或记忆收益。

## 本次新增用量

| 新增审阅 | HTTP 次数 | 输入 token | 输出 token | 总 token |
| --- | ---: | ---: | ---: | ---: |
| v2 | 2 | 8,934 | 1,560 | 10,494 |
| v3 | 1 | 4,105 | 950 | 5,055 |
| 合计 | 3 | 13,039 | 2,510 | 15,549 |

v2 首次发生 QUOTE_NOT_EXACT，已有有界修复成功；v3 一次返回通过校验。全部来自官网 DeepSeek，HKUST 0。按前次审计的官方高峰未命中参考价，新增参考费用 USD 0.02715108；实际账单和缓存优惠未知。

原 experiment-v3 的 107 次/621,167 token 记录完整保留；加此补测累计 110 次/636,716 token。其中 v2 在此账本累计 23 次（旧 repair 76 次加此 23 次为 99/100），v3 累计 87/100。旧 107 个调用条目逐项未变，新增 3 条与 worker usage 对齐，未重置或扩额。原阶段审计是当时快照，不能当作本次补测后的活动账本。

新批次源码/镜像前后冻结核对通过。[manifest](results/manifest.json)、[补测前账本](results/budget-before.json)、[补测后账本](results/budget-after.json)。补测后账本 SHA256 为 `cbf3aa7815ba07941ce3a686120228f9a4e01df68c5bf675e831872884e815bc`。上述账本仅含非密钥配置和用量，无凭据或 prompt。
