# Role B API、版本与本地凭据

核对日期：2026-11-14。本轮先使用用户自己的 DeepSeek 官方账号。离线测试使用 mock，不需要 key，也不产生模型费用。真实运行必须显式选择 real、配置 key、通过端点及模型白名单，并成功预留本地预算。课程运行只使用 DeepSeek 或已确认的 HKGAI 模型。

本轮 DeepSeek key 已验证可用，真实研究/审阅闭环使用 5 次请求、20,987 token；加密保存与复用成功。完整证据与费用估算见 [本地验证记录](../reports/role_b_local_validation_20261114.md)。首轮共享账本只剩 1 次请求，未自动重置；不要直接循环执行完整演示。

后续更新：用户确认上述实际费用为 CNY 0.07。HKUST key 也已独立加密保存，并实际通过 GET /models 验证 Pro-0813 可用，尚未发送 HKUST 生成请求。当前 worker 仍固定连接官网，不能直接给它换学校 key；后续接入和实验顺序见 [ROLE_B_EXPERIMENT_PLAN.md](ROLE_B_EXPERIMENT_PLAN.md)。

## DeepSeek 与 HKUST 的版本对齐

| 运行位置 | 基础地址 | 请求模型 ID | 鉴权 |
| --- | --- | --- | --- |
| 本地 DeepSeek 官方 | `https://api.deepseek.com` | `deepseek-v4-pro` | `Authorization: Bearer …` |
| 后续 HKUST DeepSeek | `https://hkust.azure-api.net/hkust-genai/v1` | `deepseek/deepseek-v4-pro-0813` | `api-key: …` |

请求路径均为 `/chat/completions`。当前 DeepSeek 官方将 `deepseek-v4-pro` 标注为 **DeepSeek-V4-Pro-0813**；HKUST 的目录也明确列出带 `0813` 后缀的 Pro。因此本轮选择 Pro。官方当前 `deepseek-flash` 标注为 V4.1-Flash-1017，HKUST 文档列出的 Flash 固定版本为 V4-Flash-0731，不能把这两个版本当作同一个实验模型。[DeepSeek 官方模型与价格](https://api-docs.deepseek.com/quick_start/pricing/)、[HKUST 支持模型及 GET /models](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/hkust-genai-api-service/supported-models)

DeepSeek 的上述 Pro 请求 ID 仍然是别名，可能日后改变映射。正式跨环境比较前，需要重新检查两个平台的模型目录和官方版本说明，并将日期、请求模型、响应模型一起留档。预算账本保存 `model` 和 `reported_model`；响应可能仍只返回别名，因此响应字段本身不能证明底层权重版本相同。两平台的生成设置、提示词、数据划分、输出限制也应一致。

HKUST 是学校提供的 API 网关，HKGAI 是另一项服务。HKUST 文档允许多家模型，本项目白名单只放行其中的 DeepSeek。HKUST 的 `api-key` header 与 DeepSeek 官方的 Bearer key 不可互换。[HKUST 集成说明](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/hkust-genai-api-service/integration-ai-tools)

HKUST 通用服务页面公布的是与网页服务共享的每月 HKD 8 额度，按月重置。用户提到的约 HKD 100 可能属于课程配额，尚未核实，也未查询账号余额。需要以课程通知、获发 key 的说明或开发者门户为准。[HKUST 服务说明](https://itso.hkust.edu.hk/services/it-infrastructure/hkust-genai-api-service)、[开发者门户](https://hkust.developer.azure-api.net)

## 一次输入，之后复用

在 Windows PowerShell、仓库根目录执行：

```powershell
& .\scripts\local\Set-RoleBKey.ps1 -Provider deepseek
```

在弹出的隐藏输入提示处粘贴 key 并回车。不要把 key 发到聊天、写进代码、`.env`、命令行参数或测试样例。脚本用当前 Windows 用户的 DPAPI 加密，将密文保存在 `%LOCALAPPDATA%\EvoCollab\credentials\deepseek.json`。此目录限制为当前用户访问，位于仓库外。以后在同一台机器、同一 Windows 账户运行时可以解密复用；更换账户或机器通常需要重新输入。再次运行此命令会替换该供应商保存的 key。

可信启动器使用 `Invoke-RoleBWithKey.ps1 -Provider deepseek -WslArguments <参数数组>`。这个 helper 在内存解密，通过 `WSLENV` 的 `EVO_LLM_API_KEY/u` 将 key 传给该次 WSL 子进程，结束后恢复环境并清零临时 BSTR。没有明文 key 文件，也没有携带 key 的命令行参数。`WslArguments` 只能由开发者或可信控制层设置。

WSL 启动器必须只把 key 注入需要调用模型的 Role B worker，不得转交给被执行的模型生成代码、工具子进程或公开 `RoleExecutionRequest`。不要把整个凭据目录挂载到容器。环境变量在运行时仍是明文，能访问当前账户进程的程序可能读取它；DPAPI 保护的是存储状态。[Microsoft WSLENV 说明](https://learn.microsoft.com/en-us/windows/wsl/filesystems#share-environment-variables-between-windows-and-wsl-with-wslenv)

## 首轮预算与调用行为

推荐由可信启动配置固定为 `max_output_tokens=1024`、超时 30 秒，并共享同一份持久预算账本：

| 控制 | 默认值与行为 |
| --- | --- |
| HTTP 模型请求 | 最多 6 次，Researcher 与 Reviewer 共用账本 |
| token 账本 | 上限 40,000；每次按序列化输入 UTF-8 字节数 + 最大输出 token + 512 预留，成功且 usage 一致时结算为实际 token |
| 单次输入 | 最多 24,000 字节，包含 JSON schema 与消息 |
| 输出 | 本轮设置 1,024 token；adapter 拒绝超过 4,096 的配置 |
| 重试 | 不自动重试、不切换供应商、不跟随 HTTP 重定向 |
| 失败、超时或崩溃 | 保留已预留次数与 token，避免未知计费后自动重发 |

次数上限与“已结算 token + 未结算预留量”的上限由本地账本强制执行。预留 token 是保守估计，不是供应商 tokenizer 的计数，也不是人民币或港币硬上限。仅在请求成功、usage 为非负整数且总量等于输入与输出之和时结算为实际 token，并释放未使用的预留量；原始预留仍留档。失败或 usage 缺失、不一致时保留全部预留，不推测未发生费用。不要删除账本来绕过限制，后续批次应在确认已用额度后显式采用新的预算文件。并发请求抢不到锁会直接失败；进程崩溃留下的 `.lock` 需先确认原进程已停止再由开发者处理。

核对日 DeepSeek Pro 公布的峰时价格为每百万未缓存输入 token USD 1.32、输出 token USD 3.96；折扣和价格可能变化。HKUST 的转发计价与通用配额规则另列，不能从 DeepSeek 余额推断 HKUST 余额。本实现没有自动读取余额、充值或扩大额度。[DeepSeek 当前价格](https://api-docs.deepseek.com/quick_start/pricing/)、[HKUST 计价说明](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/genai/pricing)

adapter 为 `evo_ma.providers.budgeted.BudgetedModelClient(settings, ledger_path)`，保持公共 `ModelClient.generate_json` 接口。启动 `Settings` 必须使用表中的地址及模型 ID，`provider="deepseek"`，并从可信环境读取 key。默认禁止环境代理，错误消息不回显请求 header、key 或供应商响应正文。DeepSeek 直连显式关闭 thinking，以便初期控制输出费用。HKUST thinking 参数支持需在后续接入时核实，正式实验必须记录两端实际设置。

预算文件必须位于仓库外、由可信启动器固定并跨两种角色复用。它只记录请求标识、模型、预留额度、状态与 usage，不记录提示词、返回内容或凭据。该机制用于控制本地开发开销，不能防止当前账户主动修改或删除账本。

## HKGAI 后续接入

已确认 HKGAI Studio ModelHub 文档给出的生产调用地址为 `https://studio-api.hkchat.app/models/v1/chat/completions`，使用 Bearer key。模型 ID 来自账户获准的 ModelHub 目录，不能假设学校给出的 key 可在这个服务使用。[HKGAI ModelHub 文档](https://hkgai-studio.prod.hkchat.app/en/docs/modelhub)、[HKGAI 凭据文档](https://hkgai-studio.prod.hkchat.app/en/docs/credentials)

adapter 默认没有获准的 HKGAI 模型 ID，因此会拒绝 HKGAI 启动。只有在课程确认 endpoint、凭据类型及实际 HKGAI deployment ID 后，才由可信启动配置传入 `approved_hkgai_models`。不得因为 Studio 也列出其他厂商模型就允许它们进入课程实验。

## 本机固定入口

`scripts/local/run_role_b.py` 由 WSL 的 Python 3 启动，不要求在主机安装项目依赖。它只运行固定镜像 `/home/aurora/evocollab-sandbox/images/role-b-python311.sif` 中的 `python -I -m evo_ma.role_b`，不接受任意镜像或命令。以下 PowerShell 示例使用本机当前仓库位置：

```powershell
$roleBRepo = '/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
wsl.exe -d Ubuntu-24.04 --exec python3 "$roleBRepo/scripts/local/run_role_b.py" --case "$roleBRepo/fixtures/dev/researcher/official_source.json" --mock
```

需要真实调用时，明确使用加密凭据 helper 和 `--real`：

```powershell
$roleBArgs = @('-d', 'Ubuntu-24.04', '--exec', 'python3', "$roleBRepo/scripts/local/run_role_b.py", '--case', "$roleBRepo/fixtures/dev/researcher/official_source.json", '--real')
& .\scripts\local\Invoke-RoleBWithKey.ps1 -Provider deepseek -WslArguments $roleBArgs
```

真实模式会忽略案例中的 mock 回复，并消耗共享预算。每次只执行一个公开接口 step，输出 JSON 包含角色、scope、进程状态和 `stdout`；`stdout` 是 `RoleExecutionResult`，其中 `usage` 为本次 worker 的使用量。需要搜索或写文件时，角色返回工具请求，由控制层执行并将观察结果送入下一步，此入口不会自动完成整个任务。

输入会复制成单独的只读快照；递归检查并拒绝显式凭据字段，核对角色和 context scope。工作目录按角色与 scope 分开。mock 模式禁网且不继承 key；real 模式注入角色专用 key，并只读挂载 DNS 配置。真实 worker 共享 `/home/aurora/evocollab-sandbox/role-b-control/deepseek-budget.json`，该目录不提供给代码工具。固定限制为 1 CPU、512 MiB 内存、64 个进程、90 秒及 1 MiB 输出，cgroup 挂载只读。此入口是本机开发执行器，不能代替课程控制层的批准、事件、授权与发布流程。

## 验证范围

`tests/providers/test_budgeted.py` 使用 `httpx.MockTransport`，覆盖端点与鉴权、响应解析、预算持久化及并发、失败不重试、重定向拒绝、大小限制和错误不泄漏 key；不连接真实 API。Windows 凭据脚本已通过语法检查和合成数据 DPAPI 往返检查。真实 DeepSeek key 的有效性与付费调用另由文首链接的五步真实运行记录确认，不能从离线测试推断。HKUST key 已完成加密保存和实际模型目录查询；尚未验证学校端生成接口或课程额度，也没有查询账号余额。
