# repair-v2 最终用量与费用审计

本轮付费调用已结束。审计时点：**2026-11-14 14:43:43 UTC**。本页仅覆盖 `repair-v2` 的五组运行，包含目标诊断、官网交叉验证、两轮三次重复实验、修复期间的失败输出及格式/引用修复请求。原 v1、原 paired-v2 的费用不计入本轮。

结论：**142 次 HTTP 请求、652,033 token**；v1 使用 66 次，v2 使用 76 次。共享账本、五组顶层逐题结果以及每个 worker 步骤的使用量完全对账，无未归属调用。[机器可读审计](usage-audit.json)

## 使用量

| 平台 | HTTP 次数 | 输入 token | 输出 token | 总 token |
| --- | ---: | ---: | ---: | ---: |
| HKUST DeepSeek | 132 | 541,068 | 64,723 | 605,791 |
| DeepSeek 官网 | 10 | 41,904 | 4,338 | 46,242 |
| 合计 | 142 | 582,972 | 69,061 | 652,033 |

| 条件 | HKUST 次数 / token | 官网次数 / token | 合计次数 / token |
| --- | ---: | ---: | ---: |
| v1 | 61 / 247,291 | 5 / 20,281 | 66 / 267,572 |
| v2 | 71 / 358,500 | 5 / 25,961 | 76 / 384,461 |

| 运行组 | HTTP 次数 | 总 token | 原始 summary 成功数 |
| --- | ---: | ---: | --- |
| `hkust-targeted` | 4 | 20,296 | v2：2/2 |
| `direct-crosscheck` | 10 | 46,242 | v1：2/2；v2：2/2 |
| `hkust-three-repeats` | 65 | 296,447 | v1：21/21；v2：20/21 |
| `hkust-event-fix-targeted` | 1 | 5,008 | v2：1/1 |
| `hkust-final-three-repeats` | 62 | 284,040 | v1：20/21；v2：21/21 |

上表保留各组原始评分，不用后续修复或评分解释覆盖旧结果。HTTP 全部为 `ok` 且 usage 一致，表示请求和 JSON 返回正常，**不表示全部角色任务通过独立评测**。失败角色输出仍计入全部调用量和费用。三轮父级 `case_results.jsonl` 与子轮文件包含重复记录，审计只累计每组父级文件一次，再用唯一 worker 步骤和账本连续区段核对。

## 预算及账本完整性

共享账本：`/home/aurora/evocollab-sandbox/role-b-v2-repair-control/repair-v2-pro-0813.json`。最终 SHA-256：

```text
e017a064f149f6e85919f8d3d685c8266d08b836eff19db57bcef9b065ef7836
```

- 每版本上限仍为 100 次：v1 剩余 34 次，v2 剩余 24 次；总 200 次上限剩余 58 次。
- 官网额外上限仍为 20 次，剩余 10 次，包含在总额度中。HKUST route 自身剩余 68 次，但仍受总剩余 58 次及各版本余额约束。
- 全部 142 条记录的 route、agent_version、模型及生成参数与固定 binding 一致；没有未知使用量、未结束的 `reserved` 请求或失败/未知计费预留。
- 原始预留量累计为 3,093,731 个保守预留单位；成功后结算为实际 652,033 token。27,136,000 上限剩余 26,483,967，保留未结算预留为 0。预留单位不是供应商账单 token。
- 两个旧 paired-v2 账本与历史归档逐字节一致；legacy 账本 SHA-256 与本轮开始时的只读审计一致。旧账本未重置或挪用，具体 hash 见 JSON。

这些剩余额度只是审计结果，不意味着继续调用或自动用满额度。

## 引用修复事件

从各唯一 `step-*-result.json` 的 stderr 解析到 **7 次 `QUOTE_NOT_EXACT`、7 次 `REPAIR_STARTED`、7 次 `REPAIR_SUCCEEDED`，0 次 `reviewer_repair_exhausted`**，涉及 7 个 v2 Reviewer 步骤。分布为官网交叉验证 1 次、第一组三轮 HKUST 3 次、最终三轮 HKUST 3 次。

这 7 次有明确“引用片段不精确 → 有界修复 → 机械校验成功”事件链，修复 HTTP 请求已经包括在 142 次中，不另加一遍。事件成功不等于独立语义评测成功，也不能据此宣称统计性提升。逐条事件及证据文件路径见 [审计 JSON](usage-audit.json)。

## 模型与参数

132 次 HKUST 请求均返回 `deepseek/deepseek-v4-pro-0813`，reasoning token 明细均为 0；10 次官网请求均返回 `deepseek-v4-pro` 别名，未提供 reasoning token 明细，缺失未记作 0。

本轮均使用 4,096 最大输出、temperature 0、JSON object 与非流式；学校发送 `reasoning.enabled=false`，官网发送 `thinking.type=disabled`。这些记录证明本轮接口行为，不证明两平台底层实现完全一致。

## 参考费用，非实账

按之前核对的较高参考价估计，忽略缓存、促销与时段优惠：

```text
估算 USD = (输入 token × 输入单价 + 输出 token × 输出单价) / 1,000,000
```

| 平台 | 输入 / 输出 USD 每百万 token | 参考 USD | 按预算假设 1 USD = 8 HKD 换算 |
| --- | --- | ---: | ---: |
| HKUST / OpenRouter | 1.98 / 8.00 | 1.589099 | HKD 12.71 |
| DeepSeek 官网 | 1.32 / 3.96 | 0.072492 | HKD 0.58 等值 |
| 合计参考等值 | — | 1.661590 | HKD 13.29 |

HKUST 两项参考价取自核对日不同上游路由的较高列示价格，不一定对应学校实际所选路由。若仅为预留资金再加 20% 计划余量，学校参考为 HKD 15.26、官网为 HKD 0.70 等值；这不是已发生扣费。[HKUST 计价说明](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/genai/pricing)、[OpenRouter Pro-0813 价格](https://openrouter.ai/deepseek/deepseek-v4-pro-0813)、[DeepSeek 官方价格](https://api-docs.deepseek.com/quick_start/pricing/)

**没有查询平台余额或实际扣款。** 两平台各自结算；官网上述港币数只是统一展示的等值，学校路由/加价、缓存命中和官网周末折扣可能改变实账。换算 8 HKD/USD 是预算假设，不是实时汇率；这些参考估算也不是严格货币上限。机器记录的实际费用保持 `null / not_queried`。
