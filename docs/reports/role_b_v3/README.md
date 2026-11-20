# Role B v3：本地开发与 P1 实验记录

发布说明（2026-11-15）：本报告保留开发与测试时点的分支、HEAD 和用量记录；其中“未提交/未推送”描述的是当时状态。本次 v3 整理更新至 `feat/research-review`，当前交接入口见 [v3 发布说明](../../modules/ROLE_B_V3_RELEASE.md)。原始日志、评分及账本快照不改写。

本批次于 2026-11-14 开始，跨至 11-15（北京时间）。本地分支为 `feat/research-review-v3`，保留 v1/v2；没有 commit 或 push。任务是继续优化 Researcher 的引用和完整交付、Reviewer 的证据审查与反馈，并推进官方资料发现、真实返工和冻结记忆实验。API 全部使用用户可监控的 DeepSeek 官网，HKUST 没有调用。

后续 2026-11-15 的 [同一配额主题四份回答](../role_b_v3_showcase/README.md) 另增 3 次官网调用；本页原阶段统计与账本快照保留，不混入后续补测。

入口：[本地交接](../../modules/ROLE_B_V3_HANDOFF.md)、[预定协议及修订记录](../../modules/ROLE_B_V3_PROTOCOL.md)、[四份实际回答与人工解读](SAMPLES.md)、[用量审计](COSTS.md)。公共 `TaskInput / AgentContext / AgentReply` 契约保持兼容，v3 由可信启动参数显式启用，不替换框架默认 mock。

最终实现 **792 项离线测试通过、六题真实回归 6/6**，资料发现与反馈闭环均完成；记忆对照跑通但未观察到成绩收益。全部开发失败、修复和反思计入本批 **107 次 HTTP / 621,167 token**：v3 为 **86/100 次**，v2 对照另计 21 次。按官方高峰未命中参考价估算约 **USD 0.962**，不是账户实扣金额；缓存及分时优惠未据此计入。正式双条件实验与最终回归的版本、局限和原始记录分别列在下文。

## 本轮实现

| 对象 | 实现 | 适用边界 |
| --- | --- | --- |
| Researcher | 用正文行号、短引文和共享出处组成紧凑证据附录；按公开要求选择呈现语言 | 机械引用验证证明文本来源，不证明结论的语义必然正确 |
| Researcher | 从实际成功回执提取已写入路径、hash 和后续导出状态；拒绝重复使用陈旧 hash | 不替模型执行操作、不替换 expected hash；最终并发检查仍由文件工具执行 |
| Researcher | 将来源网址、事件和摘录错误分别提示，最多一次修复；提醒保留公开要求的项目符号 | 匹配标准不放宽；候选原文仅是同一回执的数据提示，不是自动引用或评分答案 |
| Reviewer | 补充验收检查记录的安全诊断与有界修复，要求具体位置和可执行修改建议 | 缺来源、截断、版本不符仍阻塞；不自动编造检查或改成通过 |
| Reviewer | 简化总结，只合并完全重复的问题 | 不合并语义相近但证据不同的问题，也不保证每条建议都必要 |
| P1 资料发现 | Python 3.14 官方主题索引，真实 query → fetch → 报告 → 导出 | 仅覆盖 json、pathlib、asyncio-task 三页，不是通用网络搜索 |
| P1 反馈返工 | Reviewer → Researcher 更新已有文件 → 导出更高版本 → Reviewer 审新 hash | 当前验证 Markdown 文本链；尚未接 C 的真实 code.test 和多文件代码产物 |
| P1 冻结记忆 | 真反思、按角色及 scope 隔离、训练家族与评测家族分开、冻结后不再学习 | 模型声明用了记忆不等于能证明因果收益；两道开发题不足以证明泛化 |

## 正式 v2/v3 同题对照

`direct-paired-final` 是最后引用修复之前的冻结双条件实验：Researcher 为 `researcher-v3-compact-revision2`，Reviewer 为 `reviewer-v3-check-repair1`。两版使用同一只读镜像、同一官网模型及生成参数、同一公开任务和来源快照，题间及轮间交替执行顺序。最后的引用修复另做回归，不覆盖本表。

| 指标 | v2 | v3 |
| --- | ---: | ---: |
| 不同开发题 / 重复次数 | 6 / 2 | 6 / 2 |
| 冻结规则通过 | 12/12 | 12/12 |
| Researcher 通过 | 4/4 | 4/4 |
| 坏报告误放行 | 0/4 | 0/4 |
| 好报告误拦截 | 0/4 | 0/4 |
| HTTP 调用（含修复） | 21 | 20 |
| 总 token | 106,972 | 108,258 |
| Researcher token | 66,608 | 69,581 |
| Reviewer token | 40,364 | 38,677 |
| 导出研究报告平均字节数 | 1,471 | 959 |
| 任务执行时间合计 | 160.47 秒 | 147.84 秒 |
| 人工发现遗漏要求的项目符号 | 0/4 份研究报告 | 1/4 份研究报告 |

v3 平均报告短约 34.8%，Reviewer token 少约 4.2%，但 Researcher token 多约 4.5%，整体 token 多约 1.2%。不能把正文压缩等同于 API 省钱，也不能用一次耗时差证明稳定加速。v3 的一次格式遗漏位于首轮 `research-cache`，第二轮该题没有遗漏。冻结规则检查事实字段、排除项、引用及文件绑定，没有检查完整的项目符号语法；因此 **12/12 不是全部公开要求都满足的证明**，原分数保留，人工发现单列。

两版均检出本集中的重试范围错误及无依据发布日期，且放行正确报告；题目数很小，重复两轮不是 12 个独立隐藏题。v3 的重试修改建议较具体，同时有一条总结要求澄清已经存在的 transient-failure 条件，说明冗余建议仍有优化空间。四份预先选定的原文见 [SAMPLES.md](SAMPLES.md)。统计与逐题原始结果见 [summary](direct-paired-final/summary.json)、[case results](direct-paired-final/case_results.jsonl)、[冻结清单](direct-paired-final/manifest.json)。

## 必须保留的开发失败

| 批次 | 观察结果 | 处理 |
| --- | --- | --- |
| `direct-pilot` | 6 题仅 3 题通过；Researcher 2/2，Reviewer 1/4；三题被验收记录校验阻塞 | 新增有界检查修复；旧分数不覆盖，原模型提案未存储，不能断言某个具体字段错误 |
| `direct-feedback` | 初审成功，Researcher 已写入正确内容，但随后重复用旧 hash 更新，未导出 | 失败仍计入费用，工作文件不冒充已交付产物 |
| `direct-feedback-final` | 加入陈旧 hash 拒绝后，模型仍两次重复旧动作 | 增加回执导出的执行状态和一次性返工指令；该目录名中的 final 不表示成功 |
| `direct-feedback-revision2` | 初审、实际修改并导出、复审三阶段全部独立通过 | 5 次调用，29,916 token；旧版本 1 → 新版本 2，复审绑定新 hash |
| `direct-discovery` | 查询及真实抓取各成功一次，写作两次摘录关联失败；没有报告交付 | 4 次调用，40,646 token；增强细分诊断，保持严格匹配；不从缺失的原提案猜测唯一根因 |

以上记录均为真实模型开发探针，不是未见任务成绩。正式双条件实验和后续最终回归分别冻结，全部失败也纳入 [总费用审计](COSTS.md)。

## 记忆实验的解释边界

首批 `direct-memory` 从成功反馈训练批次中分别取 Reviewer 初审及 Researcher 修订，做两次真实反思。训练选择要求主机侧 `feedback.success` 为真；这是明确的训练样本选择策略。传给反思模型的只有公开任务、可见观察和实际角色输出，不复制独立分数、答案或 checker。训练家族为 transport-retries；评测家族为 file-routing 和 document-parsing，均是开发者可见的开发题。

首次冻结快照包含每角色一条经验，SHA256 为 `b2690847ff8f5cd5b04a6edf6eff5b61869c5f74c0d8a17ed0d53d2770c2fc15`。无记忆/冻结记忆各 2/2 通过、各 4 次任务调用，分别 22,483 / 23,398 token；两次反思另计 3,701 token。两个角色都检索到且报告使用了自己的记忆，但没有成绩提升，记忆增加约 4.1% 评测 token。这仅证明流程运行，不证明记忆有益。最终实现的再次回归单独记录。

来源分类及训练证明依赖可信控制器；私有 canary 检查不能证明任意文本都绝不含私密信息。记忆仅作为过程建议，不能充当当前任务的新来源证据。

## 最终离线验证与执行快照

最终实现使用 `researcher-v3-compact-revision3` 与 `reviewer-v3-check-repair1`。全套测试在禁网、只读源码、限定资源的 Apptainer 环境中运行，**792 passed，43.15 秒**；含 Researcher v3 专项 93 项。不是把历史测试次数累计相加，也不是 792 次付费调用。[完整日志](offline-quoterepair-tests.txt)、[JUnit](offline-v3-quoterepair-junit.xml)。

| 只读镜像文件名 | SHA256 | 对应全套测试 |
| --- | --- | ---: |
| `role-b-v3-pilot-python311.sif` | `55fa2454a9a5c207ffb3c8f20294a466c64fdb6d07082bb7e2292340ca149c31` | 710 |
| `role-b-v3-checkrepair1-python311.sif` | `ff874071ee990af7154092c4b1d21990a6849c69ce2b5ed32f5765674af5d1e8` | 735 |
| `role-b-v3-revision1-python311.sif` | `85736b2022d96cdb16b0cf4f67e26d1daf59a7d9c82200678017dbf76b9bbeac` | 756 |
| `role-b-v3-python311.sif` | `202e43926846c70f41126c5635b9a851c435b0f70ecb6211dcc74c60198503df` | 777 |
| `role-b-v3-quoterepair-python311.sif`（最终） | `2aa114bfce3730b23a64b9cf4c8a4413153408819dcc90c540b86bb5fa67a3eb` | 792 |

镜像均位于本机 `/home/aurora/evocollab-sandbox/images/`，保留 root 拥有、只读权限。每批 manifest 记录实际源码/host runner/公开题/私有评分 hash 及镜像 hash；host 的反馈指令等也属于冻结范围，不仅是角色提示词。大型镜像不复制入 Git 仓库，交接保留构建定义及原始结果。最终 Researcher v3 源码 SHA256 为 `b76442e6d72eb979e53b043254b05b77552397b60891469cb9f40738fb12de46`。

## 最终实现的真实回归

以下四批均使用最后的 revision3 镜像、官网 `deepseek-v4-pro` 和既有 `experiment-v3` 账本，没有重新分配额度、改题或改评分。它们是修复回归，不是重做或覆盖早先两轮 v2/v3 对照。

| 最终批次 | 独立结果 | HTTP 调用 | token |
| --- | --- | ---: | ---: |
| [官方资料发现](discovery-quoterepair/discovery.json) | 1 次 query、1 次实际 fetch，写作/导出/提交全部完成 | 5 | 57,753 |
| [六题单轮回归](direct-regression-final/summary.json) | 6/6；坏报告误放行 0/2，好报告误拦截 0/2 | 10 | 55,338 |
| [真实返工闭环](feedback-quoterepair/feedback.json) | 初审 changes_requested → 实际修订并导出 version 2 → 新 hash 复审 pass，三阶段独立通过 | 5 | 30,578 |
| [冻结记忆对照](memory-quoterepair/summary.json) | 无记忆及冻结记忆各 2/2；含两次真实训练反思 | 10 | 50,473 |

实际资料发现保留 `public_web_fetch` 来源、完整正文及抓取时间，提交内容绑定 `event-2`。这次五个步骤各一次模型调用，没有触发修复；因此不能把一次新运行成功单独归因于某条修复提示。细分错误及实际修复消息的覆盖来自离线专项测试。

最后两份 Researcher 回归报告都包含要求的 `- Label:` 项目符号。连同旧遗漏的 [事后格式核查](manual-format-audit.json) 保留；它只检查标签对应的项目符号，不宣称覆盖所有格式和语义要求。

最终记忆快照 SHA256：`d9f0bbece077b14b2bf7cf2919b4ba5ae6770b74be56912bac60c0e4d57f2821`。无记忆评测 22,980 token，冻结记忆评测 23,797 token，两次反思另计 3,696 token。两个角色都检索到自己的经验，但只有 Researcher 明确报告使用了记忆；Reviewer 没有报告使用。这里分别记录“检索到”和“声明使用”，不将其视为已证明实际推理应用或效果改善。两条件成绩相同，有记忆条件评测 token 多约 3.6%，**目前没有证据表明记忆提高任务成绩**。

## 当前结论与后续实验

v3 已具备可本地复现的官方资料发现、真实文本返工和冻结记忆实验。引用/版本校验保持严格，执行状态修复解决了本次遇到的重复写入阻塞，Reviewer 的验收记录修复减少了开发探针中的机械阻塞。证据不足以说明 v3 在一般任务中优于 v2，也不能从本次 0 次误放行推导真实风险为零。

下一步适合扩充不同缺陷类型与更难的独立题集、事前完善格式评分，接 C 的真实代码测试，再用更大的家族分离题集判断记忆是否值得其额外成本。当前尚未完成通用搜索覆盖、代码级返工或记忆收益证明。所有真实费用及失败都见 [COSTS](COSTS.md) 和 [机器可核对审计](usage-audit.json)，不以成功任务用量代替总消费。

交接副本已逐字节核对，全部 11 个付费批次的冻结状态均为 `verified_unchanged`，最后源码及镜像仍匹配最终 manifest，两份记忆快照 hash 未变。104 份 worker 输入中未发现本次私有 canary 或评分字段，报告特征扫描未发现密钥；这些检查是支持性验证，不是任意信息泄露都不可能的证明。[完整性审计](integrity-audit.json)。Git HEAD 仍为 `cc34ece92087c4394b99d1d1edf0cfa5d3ad40bb`，所有 v3 工作留在本地，未提交或推送。
