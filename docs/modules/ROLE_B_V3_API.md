# Role B v3：固定模型、预算与反思入口

本轮使用 `experiment-v3`，主要调用官方 DeepSeek。正式两轮 v2/v3 对照使用同一镜像、模型参数和持久账本；之后的引用修复另建镜像，单独回归。历史 `legacy`、`paired-v2`、`repair-v2` 的配置、镜像和账本保留。本次 v3 交付面向 `feat/research-review`；开发阶段仅本地保存的要求已由用户的新发布指令更新。源码、交接说明和经过检查的结果纳入本次交付，凭据与大型运行镜像仍留在仓库外。[交付范围](ROLE_B_V3_RELEASE.md)

## 可信启动参数

```python
result = run_role_b.execute(
    case_path, real=True, provider="deepseek",
    agent_version="v3", budget_profile="experiment-v3",
)
```

`agent_version` 在本批次只允许 `v2` 或 `v3`。旧 profile 不允许 v3；现有默认值仍是 `legacy` + `deepseek` + `v1`。任务 JSON 无权选择 provider、模型、镜像、额度或反思模式。case 中的额外顶层启动字段不会复制到 worker 输入。

| 项目 | 固定值 |
| --- | --- |
| 当前镜像 | `/home/aurora/evocollab-sandbox/images/role-b-v3-quoterepair-python311.sif` |
| 当前构建输入目录 | `/home/aurora/evocollab-sandbox/build/role-b-v3-quoterepair`，只复制 `src` 和 `pyproject.toml` |
| 控制目录 | `/home/aurora/evocollab-sandbox/role-b-v3-control` |
| 共享账本 | `experiment-v3-pro-0813.json`，worker 中为 `/control/experiment-v3-pro-0813.json` |
| 序列化输入/单次输出 | 128 KiB（含 schema）/ 4,096 token |
| 供应商/worker 超时 | 60 / 180 秒 |
| CPU/内存/进程/捕获输出 | 1 / 512 MiB / 64 / 1 MiB |
| 生成参数 | temperature 0、JSON object、非流式；官方 `thinking={"type":"disabled"}` |

新镜像从既有不可变 v1 镜像构建，不包括宿主私有评分器、密钥或报告；构建与冻结由控制层完成。缺少新镜像时直接停止，不回退。mock 禁网；真实模式只将来源匹配的凭据注入固定角色 worker，输入快照只读，工作目录按版本、平台、角色、scope 隔离。

原 Windows 用户继续使用 `Set-RoleBKey.ps1` 保存的当前用户 DPAPI 记录和 `Invoke-RoleBWithKey.ps1 -Provider deepseek`，同机同用户可复用已保存 key。换机器或用户必须配置自己的凭据，不能复制个人 DPAPI 记录。helper 经 WSL 环境传递 `EVO_LLM_API_KEY` 与 `EVO_LLM_CREDENTIAL_PROVIDER`，launcher 和 worker 均核对来源；key 不进入命令参数、任务 JSON、账本或报告。上表为本机固定路径，跨机器运行须按 [迁移说明](ROLE_B_V3_HANDOFF.md) 适配，克隆仓库不等于已取得执行环境或调用授权。

## 次数分配与旧额度来源

| 限制 | 上限，包含失败、修复与反思 |
| --- | --- |
| v3，所有平台合计 | 100 次 HTTP |
| v2，本批次所有平台合计 | 24 次 HTTP |
| 两版本、所有平台合计 | 124 次 HTTP |
| 官方平台 | 124 次，包含在总额度内 |
| HKUST 平台 | 10 次，只有可信启动显式选择才可调用；没有自动回退 |

v2 的 24 次来自已结束 `repair-v2` 中授权 100 次减去实际使用 76 次。新 binding 保存来源批次、76 次历史计数、100 次原授权及旧账本 SHA-256：`e017a064f149f6e85919f8d3d685c8266d08b836eff19db57bcef9b065ef7836`。新账本不复制历史请求，不重新给 v2 100 次额度，也不改写旧账本。旧 repair 活动必须保持结束状态；可信控制层不得再从旧入口花费同一剩余额度。这里的累计额度是冻结旧批次后分配剩余次数，并非对两个仍在运行的账本做跨文件锁定。

每次请求前在共享文件锁内检查版本、平台、总次数与 token 预留，并落盘计数。失败、超时、崩溃、格式修复、学习反思都不退次数；仅有一致成功 usage 时把 token 预留替换为实际 token。未知 usage 保留完整预留。更换题目、scope、报告目录、版本、平台或重启进程均不重置额度；本批次不接受自定义账本路径。

总 token 预留上界为 `124 × (131072 + 4096 + 512) = 16,824,320`，用于容纳所有允许次数的最大合法输入。它是保守字节预留值，不是计划 token 用量，也不是实账货币硬上限。预算记录保留版本、route、实际生成参数、返回模型和可用 usage；不包含 prompt 或密钥。

截至本次交付，原阶段的 **107 次 / 621,167 token** 加同题展示 **3 次 / 15,549 token**，此账本累计 **110 次 / 636,716 token**，全部官方，HKUST 0。v3 累计 87/100，剩 13 次；v2 本批累计 23/24，剩 1 次（加历史 repair 的 76 次后为 99/100）。原阶段 [费用审计](../reports/role_b_v3/COSTS.md) 保持当时快照；后续增量及最新快照见 [同题展示记录](../reports/role_b_v3_showcase/README.md)。发布代码本身不需要再次付费测试，不应为复现示例擅自重置额度。

## 独立的可信反思入口

学习阶段完成一次任务后，控制层可显式调用：

```python
result = run_role_b.execute(
    completed_case_path, real=True, provider="deepseek",
    agent_version="v3", budget_profile="experiment-v3", reflection=True,
)
```

launcher 仅在 `experiment-v3` + `v3` 时传入固定 worker 的 `--reflect`。worker 调用既有 `memory.reflection.reflect(..., learn_memory=True)`，复用同一个预算 client：最多一次模型请求；没有可见 evidence 或剩余任务预算时零调用返回。模型提出的经验须引用可见事件，未知引用失败且保留消耗。返回只允许 `ExperienceProposal` 的公开字段，不持久化记忆。

此入口的 worker stdout 是 `{execution_id, ok, reflection, error, usage, elapsed_ms, mode}`；其中 `reflection` 为经验对象或 `null`。启动/校验失败仅返回固定安全错误，输出额外屏蔽当前密钥字串。launcher 外层捕获结构不变。普通 step 仍返回原 `RoleExecutionResult`，不会附加反思字段。控制层负责一次/任务、防止评测样本写入记忆、验证后存储、学习结束冻结及实际记忆使用记录；worker 不自行决定学习阶段。

## 模型核验与费用估算

2026-11-14 再次核验官方文档：`deepseek-v4-pro` 对应 `DeepSeek-V4-Pro-0813`。官方 API 接收模型别名，响应也可能只返回别名，故保留 `reported_model`，不能声称底层版本永不漂移。若后续重新运行发现文档映射变化，应先重新确认对照条件。[官方模型与价格](https://api-docs.deepseek.com/quick_start/pricing/)

当前每百万 token 的官方美元参考价：未命中输入高峰 1.32、非高峰 0.66；输出高峰 3.96、非高峰 1.98；缓存命中输入高峰 0.044、非高峰 0.022。费用估算可先忽略缓存优惠，用 `prompt_tokens × 输入价 / 1e6 + completion_tokens × 输出价 / 1e6`。例如 80 次、平均每次 5,000 输入及 700 输出，按高峰参考价约 USD 0.75；这仅是情景估算，实际以平台账单、调用时间和缓存结算为准，不代表余额或金额上限。[官方计费说明](https://api-docs.deepseek.com/quick_start/pricing/)

官方请求明确关闭 thinking，设置 4,096 输出和 JSON 格式；该参数组合在公开接口支持范围内。JSON 模式仍可能返回截断或不可用内容，因此保留角色校验及有界修复，不能把格式模式当作内容正确性的保证。[官方 Chat Completions 参数](https://api-docs.deepseek.com/api/create-chat-completion/)

显式 HKUST 备用 route 沿用已验证 `https://hkust.azure-api.net/hkust-genai/v1` / `api-key` / `deepseek/deepseek-v4-pro-0813`，请求为 `reasoning={"enabled":false}`。两平台字段、托管链和费用不同，之前兼容探针不等同于完全一致；本轮没有计划使用该备用 route。历史平台验证见 [v2 API 记录](ROLE_B_V2_API.md)。

离线测试覆盖新旧配置隔离、100/24/124/10 计数边界、最大未知预留、并发最后一个名额、凭据错配、缺镜像不回退、可信反思选择、usage 保留与无证据零调用。测试使用合成 key、模拟 HTTP 和临时账本；真实 v3 实验结果由控制层报告单独给出。
