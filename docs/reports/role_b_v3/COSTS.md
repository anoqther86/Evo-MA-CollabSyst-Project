# Role B v3 用量与费用审计

本轮 experiment-v3 共 **107 次 HTTP、621,167 token**，全部来自官方 DeepSeek；HKUST 为 0 次。包含所有早期失败批次、修复、后续成功回归及四次学习反思。按已核验的官方未命中高峰参考价估算为 **USD 0.96184308，约 USD 0.96**。这是参考估算，没有查询账户账单或余额。

详细记录见 [usage-audit.json](usage-audit.json)，活动账本的完整无密钥字节副本见 [budget-ledger-final.json](budget-ledger-final.json)。历史 v1/v2 批次的费用不重复加入本轮。

## 版本与平台

| 版本 | HTTP 次数 | 输入 token | 输出 token | 总 token | 参考 USD |
| --- | ---: | ---: | ---: | ---: | ---: |
| v2 | 21 | 95,192 | 11,780 | 106,972 | 0.17230224 |
| v3 | 86 | 472,224 | 41,971 | 514,195 | 0.78954084 |
| 合计 | 107 | 567,416 | 53,751 | 621,167 | 0.96184308 |

两版本均使用官方 deepseek-v4-pro；107 条记录的 reported_model 都是该别名。接口文档当时将它映射到 Pro-0813；仅凭返回别名不能额外证明底层构建完全相同。所有记录的持久化生成设置为非流式 JSON、temperature 0、thinking disabled、max_tokens 4096。

## 每个批次均计入

| 批次 | HTTP 次数 | 输入 token | 输出 token | 总 token | 参考 USD |
| --- | ---: | ---: | ---: | ---: | ---: |
| direct-pilot | 10 | 45,821 | 5,170 | 50,991 | 0.08095692 |
| direct-feedback | 3 | 15,087 | 1,792 | 16,879 | 0.02701116 |
| direct-feedback-final | 4 | 21,394 | 2,387 | 23,781 | 0.03769260 |
| direct-feedback-revision2 | 5 | 27,002 | 2,914 | 29,916 | 0.04718208 |
| direct-paired-final | 41 | 192,714 | 22,516 | 215,230 | 0.34354584 |
| direct-discovery | 4 | 39,783 | 863 | 40,646 | 0.05593104 |
| direct-memory | 10 | 45,458 | 4,124 | 49,582 | 0.07633560 |
| discovery-quoterepair | 5 | 56,628 | 1,125 | 57,753 | 0.07920396 |
| direct-regression-final | 10 | 49,700 | 5,638 | 55,338 | 0.08793048 |
| feedback-quoterepair | 5 | 27,496 | 3,082 | 30,578 | 0.04849944 |
| memory-quoterepair | 10 | 46,333 | 4,140 | 50,473 | 0.07755396 |
| prepare | 0 | 0 | 0 | 0 | 0.00000000 |

记忆批次包含反思费用：direct-memory 的 10 次由 8 次任务调用与 2 次反思组成，反思 3,701 token；memory-quoterepair 同为 8+2 次，反思 3,696 token。四次反思共 7,397 token，已经包含在表内。只读 prepare 为零调用。

## 核账方法与预算余量

从原始报告读取 **104 个唯一 worker 结果**：100 个普通步骤、4 个反思。用 launcher 的 input_directory 去重，没有重复或缺失输出；普通步骤共 103 次 HTTP，因此全体共 107 次。三个普通步骤各有第二次模型尝试：旧 discovery 引用匹配失败、旧 feedback 的 stale hash，以及正式 paired 中 v2 的报告声明匹配修复。诊断事件不额外计费，实际 HTTP 尝试已在账本中各计一次。

每个叶级步骤的 usage 与对应 outcome 汇总一致；反思叶级 usage 与 reflections 汇总一致。所有唯一结果的输入、输出、总 token 和次数，按版本及平台汇总后与持久账本完全一致。聚合的 case_results、feedback、summary 不再次累加。worker 输出未包含预算 request_id，因此这里提供的是唯一结果与账本的分组汇总一致性，而不是逐个 request_id 的映射。

账本 107 条均为 HTTP ok 且 usage 一致；未知 usage、尚未完成的预留均为 0。HTTP 成功不等于角色任务成功，前期被角色校验或工具拒绝的失败批次仍完整保留。原始预留累计 2,880,984，已按成功 usage 结算为 621,167 token；全局剩余 token 预留容量为 16,203,153。

次数上限保持 v3 100、v2 24、总 124；剩余 v3 **14**、v2 **3**、合计 **17**。HKUST 的备用平台上限仍是 10，且包含在版本与总额度内。本轮没有重置或扩额，也没有后续付费计划。v2 的旧 repair 使用 76 次，加本轮 21 次，累计 97/100；旧批次保持结束状态。

## 冻结范围

本轮经历五个代码/镜像版本；冻结约束按批次生效，不能将全部结果称为同一个源码版本。所有付费批次的 manifest 都记录 verified_unchanged，每份包含 49 个文件指纹。逐文件清单与清单摘要在各批 manifest/审计 JSON 中保留。

| 镜像 SHA-256 | 对应批次 |
| --- | --- |
| 202e43926846c70f41126c5635b9a851c435b0f70ecb6211dcc74c60198503df | direct-discovery, direct-feedback-revision2, direct-memory, direct-paired-final |
| ff874071ee990af7154092c4b1d21990a6849c69ce2b5ed32f5765674af5d1e8 | direct-feedback |
| 85736b2022d96cdb16b0cf4f67e26d1daf59a7d9c82200678017dbf76b9bbeac | direct-feedback-final |
| 55fa2454a9a5c207ffb3c8f20294a466c64fdb6d07082bb7e2292340ca149c31 | direct-pilot, prepare |
| 2aa114bfce3730b23a64b9cf4c8a4413153408819dcc90c540b86bb5fa67a3eb | direct-regression-final, discovery-quoterepair, feedback-quoterepair, memory-quoterepair |

五个历史 SIF 均仍存在，独立读取计算出的字节 SHA-256 与 manifest 一致，权限均为 0444。正式两轮 v2/v3 对照使用 202e4392…；最终引用修复后的四批使用 2aa114bf…。后者的 30 次调用与旧批次分开记录，不能替换历史两轮对照。

## 旧账本与最终快照

| 历史账本 | HTTP 次数 | SHA-256 | 与原记录比较 |
| --- | ---: | --- | --- |
| repair-v2 | 142 | e017a064f149f6e85919f8d3d685c8266d08b836eff19db57bcef9b065ef7836 | 字节未变 |
| paired-v2-hkust | 23 | db0263c33db9f7d7e7908ee3231fa503dbc84b8e9c40ae4e41ff081ae6f00a38 | 字节未变 |
| paired-v2-direct | 2 | 8ee2ec67ae4f5f1afca50afde1276a556511a52f7e7de80f6718161f62cb50f8 | 字节未变 |
| legacy | 5 | ab3f96cbab57e283cf7015d0f3ee098c0bd03b79d9ab9e76b591d5b14147aa0d | 字节未变 |

新账本最终 SHA-256：7537ccf39e95f3ec7f405b4d76ffd215d471202668f2ef87001dfad7aa09e3be。budget-ledger-final.json 与活动账本逐字节一致；复制前后再次核对活动账本未改变。该副本仅含调用计数、usage、时间及非密钥配置，没有凭据或 prompt。

## 价格与实际账单边界

参考价核验日期为 2026-11-14：官方未命中输入高峰 USD 1.32/百万 token，输出高峰 USD 3.96/百万 token。本报告统一使用高峰未命中价，不套用非高峰或缓存优惠。计算式为 (567416 × 1.32 + 53751 × 3.96) / 1,000,000 = USD 0.96184308。[官方模型与价格](https://api-docs.deepseek.com/quick_start/pricing/)

持久化 usage 只保留 prompt/completion/total，没有 cache 命中或未命中字段，也没有原始 HTTP 响应可供重建；实际缓存优惠未知。107 条记录都没有 reasoning token 细分，缺失不能解释成 0；请求参数明确关闭 thinking。实际付款金额可能受缓存、调用时段及平台结算影响，以上金额不是实账、账户余额或货币硬上限，也未换算人民币或港币。
