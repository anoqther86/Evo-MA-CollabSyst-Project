# Role B 修复验证：repair-v2 预算与可信入口

本轮修复 Researcher 完整闭环与 Reviewer 阻塞后，使用同题 v1/v2 对照。`repair-v2` 是新的本地验证批次，保留 `legacy`、`paired-v2` 的旧镜像、账本和历史结果，不重置旧额度，不上传 GitHub。

## 固定启动配置

沿用公开单步 worker 接口，可信 launcher 新增 `--budget-profile repair-v2`：

```python
result = run_role_b.execute(
    case_path, real=True, provider="hkust-deepseek",
    agent_version="v2", budget_profile="repair-v2",
)
```

`provider` 仍只允许 `deepseek`、`hkust-deepseek`，`agent_version` 仍只允许 `v1`、`v2`。参数来自可信控制层；任务 JSON 无权选择模型、端点、预算、镜像或凭据。profile 自动传入固定 worker，不需要修改公共契约。

| 项目 | repair-v2 固定值 |
| --- | --- |
| 镜像 | `/home/aurora/evocollab-sandbox/images/role-b-v2-repair-python311.sif` |
| 供应商单次超时 | 60 秒 |
| worker 整步超时 | 180 秒 |
| 序列化输入上限 | 128 KiB，包含系统 schema 和消息 |
| 单次最大输出 | 4,096 token |
| 采样/格式 | temperature 0、JSON object、非流式 |
| 其他隔离限制 | 1 CPU、512 MiB、64 进程、1 MiB 捕获输出 |

新镜像缺失时停止，不回退到旧镜像。正式运行应由可信构建过程生成并冻结新 SIF；本轮代码不会覆盖或改写原 SIF。mock 禁网且不加载 key；真实模式只把来源匹配的 key 注入固定角色 worker。

## 一个批次、跨平台计数

用户授权的上限由同一个持久账本检查：

| 维度 | HTTP 请求上限 |
| --- | --- |
| v1，HKUST 与官方合计 | 100 |
| v2，HKUST 与官方合计 | 100 |
| 所有版本、所有平台合计 | 200 |
| 官方 DeepSeek，所有版本合计 | 20，包含在上述额度内 |

HKUST 是主要运行平台。官方 20 次是额外的较小平台上限，不是再增加 20 次总额度。切换平台、版本、题目、报告目录或重启进程均不能重新获得额度。预算允许充分诊断，但控制层不应为了用满额度而重复调用。

两平台、两版本都挂载同一个无密钥控制目录：

```text
宿主目录：/home/aurora/evocollab-sandbox/role-b-v2-repair-control
宿主账本：/home/aurora/evocollab-sandbox/role-b-v2-repair-control/repair-v2-pro-0813.json
worker：  /control/repair-v2-pro-0813.json
```

工作目录按版本、平台、角色及 scope 分开，账本目录不按平台拆分。`--budget-ledger` 自定义路径只保留给历史 legacy 入口；repair-v2 拒绝这个覆盖项，没有重置或新批次命名参数。

每次 HTTP 请求前，`reserve` 在同一文件锁内核验绑定、汇总所有历史尝试、检查版本额度/平台额度/总额度并写入预留。请求失败、超时、进程崩溃和后续格式修复都不能返还已计数次数；模型需要修复格式时，每个实际 HTTP 尝试独立计数。并发抢不到锁会停止该次请求，不绕过计数或偷偷重发。

账本绑定修订号 1、两个允许的 route、各自固定 endpoint/模型、允许的版本与配额、实际生成参数和输入输出限制。每条请求记录 `agent_version`、`provider_route`、模型与生成参数；缺失、错配或篡改成未知计数身份时停止。既有账本绑定与启动配置不一致时拒绝打开，不覆盖历史。该机制控制可信本机启动过程，不声称能阻止拥有本机文件权限的人主动编辑账本。

## token 预留与费用边界

单次预留使用“输入 UTF-8 字节数 + 4,096 输出 token + 512”。全局预留上界按 200 次合法最大输入计算：

```text
200 × (131072 + 4096 + 512) = 27,136,000
```

该值是保守的字节预留上界，为足够多的有界诊断保留空间，**不是计划生成 2,713.6 万 token，也不是人民币或港币预算**。真实成功请求且 usage 一致时按实际 token 结算；供应商失败或 usage 未知时保留预留。成功 HTTP 返回后被角色校验拒绝的调用仍计一次，已知实际 usage 也保留。所有已知使用量、实际返回模型和请求时间继续写入账本。

不因为较小的旧 token 配额提前中断合法修复，也不自动放宽 100/100/200/20 次限制。若供应商报告的实际 token 超过保守预留，应保留实际记录，后续请求仍必须通过剩余额度检查。本地机制不是精确货币硬上限；实际费用和余额由两平台分别结算。

## 模型与凭据

HKUST 固定 `https://hkust.azure-api.net/hkust-genai/v1`、`api-key` header、`deepseek/deepseek-v4-pro-0813`；官方固定 `https://api.deepseek.com`、Bearer header、`deepseek-v4-pro`。API 版本核验沿用本日已完成的资料及兼容探针：官方模型说明将 Pro 别名对应到 0813，学校探针返回带日期 ID；官方仍可能只返回别名，必须保留实际 `reported_model`，不能仅凭别名证明底层完全一致。[DeepSeek 模型说明](https://api-docs.deepseek.com/quick_start/pricing/)、[HKUST 模型目录](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/hkust-genai-api-service/supported-models)、[之前的兼容探针](ROLE_B_V2_API.md#已完成的兼容探针)

生成设置沿用已验证的两种接口：官方 `thinking={"type":"disabled"}`，学校 `reasoning={"enabled":false}`。请求参数、返回模型、可用的 reasoning token 数继续留档；缺失 reasoning 字段不被解释为 0。本轮提高输出限制后仍需将真实运行结果与之前的 2,048 输出探针区分。

Windows helper 继续按 `-Provider` 读取对应 DPAPI 记录，并绑定 `EVO_LLM_CREDENTIAL_PROVIDER`。launcher 和 worker 都核对来源与所选 provider。共享预算文件不包含 key，不意味着两个平台共用凭据；错误平台的 key 在发请求之前即被来源检查拒绝。

## 离线验证范围

`tests/providers/test_repair_campaign.py` 覆盖跨平台版本额度、跨版本官方额度、失败次数保留、两种并发边界、计数身份/模型/参数错配、旧配置保持，以及 200 次最大预留仍可完成的边界。launcher 测试验证四种条件共用控制目录、独立工作目录、180 秒超时、新固定镜像且缺失不回退。本次 `tests/providers` 的 99 项测试在 WSL + Apptainer 禁网、只读源码绑定条件下全部通过；只使用合成 key、模拟 HTTP 或临时测试账本，不调用真实 API、不改动现有运行账本。真实修复结果由主控制层的同题评测报告给出。
