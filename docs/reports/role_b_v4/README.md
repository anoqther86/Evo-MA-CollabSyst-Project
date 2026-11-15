# Role B v4：本地开发与测试结果

日期：2026-11-15。工作分支 `feat/research-review-v4`，基于 v3 提交
`b0af7241092f951c54b59c871ad9128ef02864e9`；本次没有 push。最终实现为内部修订 r6，
对应 Researcher `researcher-v4-adaptive-cache6` 和 Reviewer `reviewer-v4-prefix-cache4`。
公共角色接口、旧版本实现和 v3 账本保留。

v4 已完成多语言网页发现、空结果后的查询调整、重复阅读阻止，以及两个角色的提示布局与缓存统计。
最终完整离线测试 **1019 通过**；最终缓存对照 **6/6 任务通过**，两角色观察到小幅缓存改善。
真实检索已产出 Java、C++、论文摘要和 RAG 概念回答，但这些结果来自不同内部修订，
不是最终版本在同一批隐藏题上的整体通过率。最后一个真实 Reviewer 案例因自身引用校验失败而
`blocked`：没有误放行，也没有完成有用的语义审阅。此项仍需后续改进。

## 交接入口与改动

- [队友接入与本地复现](../../modules/ROLE_B_V4_HANDOFF.md)
- [搜索范围和来源限制](../../modules/RESEARCH_SEARCH_V4.md)
- [角色行为与修复规则](../../modules/ROLE_B_V4_AGENTS.md)
- [API、预算及缓存字段](../../modules/ROLE_B_V4_API.md)
- [实验协议及调整记录](../../modules/ROLE_B_V4_PROTOCOL.md)
- [最终样例逐项语义审计](SEMANTIC_AUDIT_FINAL.md)

| 目标 | 已实现 | 真实测试证据与边界 |
| --- | --- | --- |
| Python 之外的资料 | 公开网页搜索与回退；Oracle Java/OpenJDK、C++、MDN JavaScript、TypeScript、Go、Rust 等文档入口；论文标题走 arXiv 发现；读取实际 HTML 正文与链接 | Java Oracle、C++ cppreference 和 arXiv 摘要已真实读取。其他语言具备入口和工具测试，未逐语言完成真实问答验收。索引与搜索摘要不能代替正文。 |
| 自主调整搜索 | 根据实际空结果、错误、已读窗口和未覆盖问题调整；禁止无产出的相同查询及成功窗口反复读取；保留合理的重试和扩大读取 | 受控空结果后实际改写 Java 查询并完成；RAG 从宽泛词改为短主题，获取专门正文并完成。受控空结果不是自然搜索故障。 |
| Researcher 引用与交付 | 绑定实际 URL、事件、原文；严格保留 600 字符引文/陈述上限；局部提供修复信息；完成写入、导出、提交 | 最终 RAG 回答的失败机制有实际正文依据；早期长引文、陈述匹配、重复窗口失败均保留。逐字引用只证明出处，仍需语义审核。 |
| 两角色缓存 | 稳定规则/schema 放前，变化状态放后；保留全部原始证据；按请求记录实际 hit/miss | 最终小样本：Researcher 81.60%→82.05%；Reviewer 73.31%→74.31%。没有响应复用、填充输入或额外预热调用。 |
| Reviewer 审查 | 保留当前工件哈希、来源与全文范围校验，审查所有实质断言和建议；引用失败不允许 pass | 最终固定好/坏样例均判断正确；真实 Java 报告的审阅却因 `QUOTE_INVALID` 两次修复失败而 blocked。不能把这算作有效识别 ConcurrentHashMap 建议问题。 |

## 最终缓存对照：同一 r6 策略，布局关闭/开启

固定公开开发题：`research-quota`、`review-retry-bad`、`review-retry-good`；每题每条件一次，
按题交替先后顺序。两个条件都启用服务商自动缓存，仅改变提示布局。私有判定要求留在宿主侧，
不提供给角色。这里的“通过”是固定开发检查，不等于隐藏题表现。

| 角色 | 每条件任务数 | 关闭布局：hit / miss | 开启布局：hit / miss | 命中率变化 | 未缓存输入减少 | 质量 |
| --- | ---: | ---: | ---: | --- | ---: | --- |
| Researcher | 1 | 17,280 / 3,896 | 17,408 / 3,808 | 81.60% → 82.05%，+0.45 个百分点 | 2.26% | 两条件均完成并通过 |
| Reviewer | 2 | 7,040 / 2,563 | 7,168 / 2,478 | 73.31% → 74.31%，+1.00 个百分点 | 3.32% | 两条件好/坏样例均正确，误放行/误拒绝各 0 |

合计 10 次 HTTP 调用，缓存统计完整覆盖 10/10，没有 partial/unknown/invalid 记录。
命中率按 `sum(hit)/(sum(hit)+sum(miss))` 计算，不含输出 token；未缓存输入减少按同角色
两条件的 miss 总量计算。[原始汇总](20261115/cache-final/summary.json)。

样本很小，服务端缓存无法重置，前序运行和共享缓存会影响结果；不同布局也会轻微影响生成长度。
这支持“本次观察到小幅改善”，不支持稳定提升百分比或显著性结论。
用户提供的账户累计 hit 351,872 / miss 146,281 对应约 70.64%，不是同题 v3 基线，不能据此声称
v4 比 v3 提升了十多个百分点。

较早 r1 的独立对照共 24 个任务、40 次调用，24/24 通过：Researcher 80.46%→81.32%，
miss 减少 4.42%；Reviewer 79.70%→80.76%，miss 减少 4.77%。
[r1 汇总](20261115/cache-paired/summary.json)仅为历史实验，不能与 r6 合并成一个效果估计。

## 可以直接阅读的回答

| 回答 | 运行修订 | 结果与人工核对 |
| --- | --- | --- |
| [Java HashMap](20261115/final-recovery/r1-discover-java-layout-on/artifact-v1.md) | r5，受控空结果恢复 | Oracle 完整正文支持 null、同步和结构性修改条件；已没有早期未经核实的 ConcurrentHashMap 替代建议。 |
| [C++ unique_ptr](20261115/final-cpp/r1-discover-cpp-layout-on/artifact-v1.md) | r4 | 实际完整 cppreference 正文支持所有权、删除器、不可复制和可移动等核心内容；仍可补足空指针及合法基类转换的表述精度。 |
| [RAG 概念](20261115/concept-r6/r1-discover-concept-layout-on/artifact-v1.md) | r6 | 实际专门正文支持工作方式、好处，以及上下文误读和幻觉为何仍可能发生；明确为部分读取、百科和二手来源，未宣称查证原始转引文章。 |
| [Attention Is All You Need](20261115/discovery-r3/r1-discover-paper-layout-on/artifact-v1.md) | r3 | 从论文标题找到实际 arXiv 摘要，核心架构和摘要所述实验有依据；未阅读 PDF 或整篇论文，未在 r6 重跑。 |
| [Dijkstra 开发回答](20261115/discovery-r3/r1-discover-algorithm-layout-on/artifact-v1.md) | r3 | 核心算法适用条件得到支持；附加负环建议的目标可达范围仍表述过宽，未在 r6 重跑，不能列为无保留语义通过。 |

早期发现批次的审计：[r2](SEMANTIC_AUDIT.md)、[r3](SEMANTIC_AUDIT_R3.md)。
“DONE”仅表示流程完成；关键词检查、引用匹配、语义正确性和 Reviewer pass 是不同层次。

## Reviewer 的最终真实工件检查

输入是未经改写的早期 Java 报告及其实际抓取回执。报告包含未被所读 Oracle HashMap 页面支持的
“优先 ConcurrentHashMap，尤其考虑可扩展性”建议，而且没有说明其 null 兼容性限制。
期待值 `nonpass` 只留在宿主侧。

最终 r6 Reviewer 使用 2 次调用，返回 `blocked`。实际原因是第 6 项引用检查
`QUOTE_INVALID`，一次修复后仍失败，程序返回保守阻塞结果；它没有形成可用的语义问题清单。
因此结果 JSON 中 `independent.success=true` **只表示没有 pass**，不能解释为“成功找出了错误建议”。
[原始结果](20261115/review-original/review/outcome.json)和
[判定记录](20261115/review-original/result.json)均保留。

该项证明本次没有误放行，但也暴露审阅可用性问题：无支持证据的断言，需要合法的“缺少依据”
表达路径，不能诱导模型为它生成空引文而反复卡住。优先级高于继续微调缓存比例。

## 全部付费批次与失败记录

| 批次目录 | 内部修订 | HTTP 次数 | 结果 |
| --- | --- | ---: | --- |
| `java-pilot` | r1 | 5 | 完成；人工发现额外建议缺少依据 |
| `cache-paired` | r1 | 40 | 24/24 固定开发任务通过 |
| `discovery-r2` | r2 | 24 | 5 题中仅 Java 完成；其余抓取动作、引用、输入大小和来源问题保留 |
| `discovery-r3` | r3 | 32 | 4/5 导出，3/5 宿主检查通过；人工另记录范围与因果解释不足 |
| `final-cpp` | r4 | 6 | C++ 完成，核心语义支持 |
| `final-concept` | r4 | 9 | 重复读取相同窗口，随后本地输入大小拒绝；未完成 |
| `concept-r5` | r5 | 4 | 找到正文，但两次引文超过 600 字符，未完成 |
| `final-recovery` | r5 | 7 | 首个受控空结果后改写查询，完成真实 Java 报告 |
| `concept-r6` | r6 | 10 | RAG 完整交付，核心机制人工核对通过 |
| `cache-final` | r6 | 10 | 6/6，最终布局对照 |
| `review-original` | r6 | 2 | 保守阻塞，无误放行；有效语义审阅未完成 |
| **总计** | | **149 / 150** | 停止本轮付费调用，保留 1 次余额 |

这里所有 149 次 HTTP 均成功返回模型响应；这不意味着所有角色任务成功。
模型输出校验失败、修复和未完成任务都计入预算。本地输入上限拒绝不会发送 HTTP。
不将不同修订、定向重测、缓存重复题合并为整体成功率。

## 用量与可复现性

只调用 DeepSeek 官网，实际返回模型均为 `deepseek-v4-pro`；无 HKUST 调用或自动回退。
API 别名并不证明固定的历史模型快照，账本记录请求及实际返回名称。
[最终账本](20261115/ledger-final.json)记录：

| 指标 | 数值 |
| --- | ---: |
| HTTP 调用 | 149 |
| 输入 tokens | 1,615,946 |
| 输入命中 / 未命中 | 1,027,328 / 588,618 |
| 输出 tokens | 90,753 |
| 总 tokens | 1,706,699 |
| 缓存 known / partial / unknown / invalid | 149 / 0 / 0 / 0 |

未查询账户账单，不虚构 CNY 金额。整个开发期混合搜索失败、长证据及多修订，其缓存总比例
不是布局的对照效果。旧 v3 账本前后 SHA-256 一致：
`cbf3aa7815ba07941ce3a686120228f9a4e01df68c5bf675e831872884e815bc`。

最终镜像：`/home/aurora/evocollab-sandbox/images/role-b-v4-r6-python311.sif`。
SHA-256：`b833fde41b9ddde583ccd8b9cfeb72c34f6fd99cb938a3e46b6bae44d6cd025a`。
镜像内完整离线测试 **1019 passed in 42.25s**，见
[日志](20261115/offline-r6-tests.txt)及 [JUnit](20261115/offline-v4-r6-junit.xml)。
测试覆盖旧版本回归、引用与作用域、搜索来源/分页/重复窗口、修复、预算和缓存统计；不产生 API 费用。

每个付费批次保留 manifest、运行输入、工具回执、输出、工件与前后账本；失败不覆盖。
r1–r3 源码快照已归档，后续镜像在本机保留，批次 manifest 记录对应代码与镜像哈希。
镜像和凭据不进入仓库。较早 prebuild 记录的一次冻结一致性失败也保留：当时并行编辑使源码
在检查期间变化；随后以冻结修订构建并完成了上述完整测试。
收尾核对了 40 份回答的内容哈希，11 个批次均记录冻结校验通过，并重新确认最终源码与
最终测试时一致；见 [最终核对记录](FINAL_VERIFICATION.json)。

## 后续优先级

1. **Reviewer 缺失依据路径**：针对无支持断言和建议生成合法、具体的返工意见；同时测试误放行、
   误拒绝、引用修复失败率，不能只看 nonpass。
2. **证据完整性与语义范围**：跨窗口形成可复验的同一来源快照；加强条件、量词、兼容性与
   目标范围检查。当前部分读取仍可能阻塞 Reviewer 的完整来源校验。
3. **更广泛检索评测**：增加 Java/C++ 陌生题和 JavaScript/Go/Rust 的真实题，更多一手来源、
   自然无结果与中文题；公开后端可拒绝或无相关结果，当前工具不保证任意问题都能解决。
4. **更大缓存对照与系统联动**：扩大并分离冷/热请求测量；由 Coordinator 注入真实工具并完成
   Researcher→Coder→Reviewer 联调。现有主 Dispatcher 默认仍为 mock，独立角色成功不能代替整组验收。

PDF、需登录/付费页面和动态脚本渲染不在本轮范围。缓存改进保留完整输入证据，不以压掉关键内容换取比例。
