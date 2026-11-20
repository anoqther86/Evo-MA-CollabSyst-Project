# Role B v2：可信供应商选择与配对实验预算

核对日期：2026-11-14。此文定义本机 v2 配对实验启动配置。只使用 DeepSeek 官方或 HKUST 的 DeepSeek 部署；不上传仓库，不自动重试、切换平台、扩大额度或清空账本。

## 入口和版本

固定 Linux 启动器为 `scripts/local/run_role_b.py`，新增可信参数：

```text
--case PATH --mock|--real
--provider deepseek|hkust-deepseek       默认 deepseek
--agent-version v1|v2                   默认 v1
--budget-profile legacy|paired-v2       默认 legacy
```

`legacy` 保留旧固定镜像 `role-b-python311.sif`、v1 agent、原来的 6 次/40,000 token 账本及 1,024 输出限制；仅允许 `deepseek + v1`。原来的 mock 命令不变。真实旧命令现在也要求凭据来源标记，因此应通过已更新的 Windows helper 启动。

`paired-v2` 固定使用 `/home/aurora/evocollab-sandbox/images/role-b-v2-python311.sif`。在同一镜像、供应商和生成参数下，可以选择 `ResearcherAgent`/`ReviewerAgent`（v1）或 `ResearcherAgentV2`/`ReviewerAgentV2`（v2）。Agent 版本由可信 CLI 决定，案例中的 `provider`、模型名、地址和版本字段不能覆盖它。新 profile 不允许 `--budget-ledger` 改名来重开预算。

Python 控制层调用：

```python
result = run_role_b.execute(
    case_path, real=True, provider="hkust-deepseek",
    agent_version="v2", budget_profile="paired-v2",
)
```

返回值继续是启动 envelope，`stdout` 内是公共 `RoleExecutionResult`。envelope 另记 `provider`、`agent_version`、`budget_profile`。v1/v2 的工作目录分开，两个版本共享该供应商的批次预算。worker 保持原有公共单步接口，不能替代任务控制层和工具执行器。

## 供应商和凭据绑定

| 可信 provider | 固定基础地址 | 固定请求模型 | header |
| --- | --- | --- | --- |
| `deepseek` | `https://api.deepseek.com` | `deepseek-v4-pro` | `Authorization: Bearer …` |
| `hkust-deepseek` | `https://hkust.azure-api.net/hkust-genai/v1` | `deepseek/deepseek-v4-pro-0813` | `api-key: …` |

调用路径固定为 `/chat/completions`。HKUST 官方列明基础地址与自定义 `api-key` 鉴权；其模型目录列出上述 0813 部署。[HKUST 集成文档](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/hkust-genai-api-service/integration-ai-tools)、[HKUST 模型目录](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/hkust-genai-api-service/supported-models)

DeepSeek 官方目前把 `deepseek-v4-pro` 映射到 DeepSeek-V4-Pro-0813。官方 ID 仍是可能变更的别名，学校是带日期后缀的部署 ID；因此应保存核对日期、请求 ID、返回模型 ID，不能仅凭别名声称底层数值行为相同。[DeepSeek 模型说明](https://api-docs.deepseek.com/quick_start/pricing/)

`Invoke-RoleBWithKey.ps1 -Provider hkust-deepseek` 只读取该供应商的 DPAPI 记录，在内存中解密，并同时向 WSL 传递 `EVO_LLM_API_KEY` 和 `EVO_LLM_CREDENTIAL_PROVIDER=hkust-deepseek`。两者经 WSLENV 传递，完成后恢复原环境。launcher 与新 worker 都会拒绝来源缺失或与 `--provider` 不符的真实启动；不会猜测 key 属于哪个平台。旧 SIF 保留历史 worker，由更新的 launcher 在其入口检查来源。

来源标记绑定的是本机保存记录，不能证明供应商实际接受这个 key；有效性由真正请求的鉴权结果确认。不得在任务、JSON、命令参数、源码或日志中放 key；模型 key 不传给代码/工具子进程。

在 Windows PowerShell、仓库根目录启动学校 v2 真实步骤的示例：

```powershell
$roleBRepo = '/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
$roleBCase = "$roleBRepo/fixtures/dev/researcher/official_source.json"
$roleBArgs = @('--exec', 'python3', "$roleBRepo/scripts/local/run_role_b.py", '--case', $roleBCase,
               '--real', '--provider', 'hkust-deepseek', '--agent-version', 'v2', '--budget-profile', 'paired-v2')
& .\scripts\local\Invoke-RoleBWithKey.ps1 -Provider hkust-deepseek -WslArguments $roleBArgs
```

此命令会使用真实额度。只验证入口时改为 `--mock` 并直接用 `wsl.exe`，无需加载 key。配对评测应使用独立评测案例；以上开发 fixture 仅用于展示入口格式。

## 单批次账本

| profile / provider | HTTP 请求总上限 | 已结算 token + 未结算预留上限 | 单次输出 |
| --- | --- | --- | --- |
| legacy / deepseek | 原 6 次 | 原 40,000 | 1,024 |
| paired-v2 / hkust-deepseek | 24 次，v1/v2 合计 | 160,000 | 2,048 |
| paired-v2 / deepseek | 2 次，v1/v2 合计 | 40,000 | 2,048 |

新账本固定在：

```text
/home/aurora/evocollab-sandbox/role-b-v2-control/hkust-deepseek/paired-v2-hkust-deepseek-pro-0813.json
/home/aurora/evocollab-sandbox/role-b-v2-control/deepseek/paired-v2-direct-deepseek-pro-0813.json
```

只有当前供应商的控制目录挂入 worker 的 `/control`。原 `role-b-control/deepseek-budget.json` 不清空、不改名，也不合并到新批次。新账本绑定 profile 修订号、供应商、endpoint、模型、允许的 agent 版本和生成限制；已存在账本与启动配置不一致时停止，不覆盖。每个请求保存实际 agent 版本、非敏感生成参数、响应模型、usage、可用时的 reasoning token 数以及时间戳，不保存 prompt、响应正文或 key。

请求前按输入 UTF-8 字节数 + 最大输出 + 512 做保守 token 预留。仅在成功且 usage 数值一致时按实际总 token 结算。失败、超时、JSON 格式错误或未知 usage 保留全部预留；次数永不退回。达到上限就停止，同一批次重新运行也不会获得新额度。实际 token 超出估算时账本记录实际值并阻止继续调用；本地预留不能代替供应商账单。

## 实际生成参数与待验证边界

两端 paired-v2 都发送 `temperature=0`、`max_tokens=2048`、`stream=false`、`response_format={"type":"json_object"}`，schema 放入系统消息。官方端另外发送 `thinking={"type":"disabled"}`；学校端发送 OpenRouter 的 `reasoning={"enabled":false}`。[DeepSeek Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/)、[OpenRouter 参数](https://openrouter.ai/docs/api_reference/parameters)

OpenRouter 的该 0813 模型端点目录明确列出 reasoning、temperature、max_tokens 等参数支持，其推理文档说明关闭推理的统一参数。`exclude=true` 只隐藏推理文本，不能节省推理费用，因此本实现不把它当作关闭推理。[OpenRouter 0813 端点目录](https://openrouter.ai/api/v1/models/deepseek/deepseek-v4-pro-0813/endpoints)、[OpenRouter reasoning 文档](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens)

HKUST 公开文档确认 OpenAI-compatible，但没有逐项保证上述 OpenRouter 扩展参数如何转发。2026-11-14 的下述真实探针已确认学校接受当前请求，并在两个响应中报告 reasoning token 为 0；这支持当前配置可用，但不能据此证明所有参数在所有上游路由中的内部执行方式。adapter 记录发送参数及返回的 reasoning token 计数；字段缺失不能证明推理关闭，返回非零计数则需要说明差异。参数被拒绝时直接失败，不移除参数重试。供应商路由、量化和默认采样细节也可能不同，不能把跨平台探针等同于完全相同推理环境。

## 已完成的兼容探针

以下为截至 **2026-11-14 13:39:07 UTC** 的探针快照，依据两个持久账本、对应 `run_manifest.json` 与 `summary.json` 只读核对。两端使用同一冻结公开 `case-01`（一份正确报告的 Reviewer 案例），各运行 v1/v2 一次；来源是明确标记的合成 fixture 快照，记忆关闭。

| 平台 / 条件 | 请求数 | prompt / completion / total token | 账本 reported_model | reasoning token | 结果 |
| --- | --- | --- | --- | --- | --- |
| HKUST / v1 | 1 | 3,728 / 317 / 4,045 | `deepseek/deepseek-v4-pro-0813` | 0 | 接口成功、独立 checker 通过 |
| HKUST / v2 | 1 | 4,160 / 736 / 4,896 | `deepseek/deepseek-v4-pro-0813` | 0 | 接口成功、独立 checker 通过 |
| 官方 / v1 | 1 | 3,742 / 345 / 4,087 | `deepseek-v4-pro` | 未提供 | 接口成功、独立 checker 通过 |
| 官方 / v2 | 1 | 4,180 / 626 / 4,806 | `deepseek-v4-pro` | 未提供 | 接口成功、独立 checker 通过 |

HKUST 探针合计 **2 次、8,941 token**，发送的是 `reasoning.enabled=false`；官方合计 **2 次、8,893 token**，发送的是 `thinking.type=disabled`。两端账本都核对到 `temperature=0`、`max_tokens=2048`、JSON object 格式和非流式参数。官方本批次的 2 次调用额度已经用尽，不再进行官方生成请求；学校探针占用其原 24 次总额度，后续实验沿用该账本，未重置。

本机详细记录：[HKUST 探针报告](/home/aurora/evocollab-sandbox/reports/role-b-v2/hkust-pilot-20261114/report.md)、[官方兼容报告](/home/aurora/evocollab-sandbox/reports/role-b-v2/direct-compat-20261114/report.md)。这些是仓库外的本机文件。报告记录的实际货币费用仍为 `not_queried`。

四次成功仅证明这个案例的接口和输出可处理。官方仍返回模型别名，学校返回带日期的 ID；相同公开案例的 token 数和输出也不同。此次没有覆盖坏报告识别、完整 Researcher 流程、重复运行稳定性或隐藏测试集，不能据此宣称平台完全等价或 v2 质量提升。完整小评测的结论由后续独立报告记录，入口见 [v2 交接](ROLE_B_V2_HANDOFF.md)。

## 费用估算

HKUST 官方说明非 OpenAI/Gemini 模型经 OpenRouter，实际价格可能随上游或折扣变化。核对日 0813 模型目录显示的各路由最高列示输入价为 USD 1.98/百万 token，最高输出价为 USD 8/百万 token；这两项未必来自同一路由，这里有意组合做偏保守计划。[HKUST 计价](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/genai/pricing)、[OpenRouter 0813 价格](https://openrouter.ai/deepseek/deepseek-v4-pro-0813)

按 24 次 × 2,048 输出、总 token 160,000、上面的较高价格计算：

```text
学校计划估算 = ((160000 - 49152) × 1.98 + 49152 × 8) / 1000000
             ≈ USD 0.613
```

用每 USD 记作 HKD 8 的保守预算换算假设，约 HKD 4.90；加 20% 计划余量约 HKD 5.88。此换算是预算假设，不是实时汇率。官方两次探针按 40,000 总 token、每次 2,048 输出、官方峰时输入 USD 1.32/百万和输出 USD 3.96/百万估计约 USD 0.064，即按同一假设约 HKD 0.51 等值；它从用户官方账号余额单独扣除。[DeepSeek 当前价格](https://api-docs.deepseek.com/quick_start/pricing/)

这些是当前资料和 token 约束下的计划估计，**不是实账金额硬上限**。学校实际路由/加价、定价变更、推理实现和预留估算误差可能影响账单。本实现没有查询用户余额、自动充值或承诺一定低于某个港币金额。真实评测只由已获授权的控制层启动；完成后应核对学校与官方各自账单。

## 离线验证

`tests/providers` 检查旧账本兼容、新账本不可错配或重置、跨版本共享请求上限、凭据来源检查、实际 header/payload、失败保留、launcher 路径/镜像/环境隔离及输出限制。83 项专项测试在 WSL + Apptainer 禁网环境通过，HTTP 使用模拟传输，不消耗额度。PowerShell helper 语法检查通过；真实 HKUST 行为以以上探针及后续评测记录为准。
