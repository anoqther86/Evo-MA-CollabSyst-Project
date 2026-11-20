# Role B 本地开发验证记录

日期：2026-11-14。框架基线：`18093a86ae3ed8b5b049fa7db90919d51ecaef04`。
分支：`feat/research-review`。对应版本为包含本报告的 v1 提交；消息为 `build researcher & reviewer-v1, with test result`。可分享的结果与日志见 [v1 证据包](role_b_v1/README.md)。

## 环境与代码

- Windows → WSL2 Ubuntu 24.04 → Apptainer 1.5.5；运行用户 aurora，Python 3.11.18。
- 固定镜像：`/home/aurora/evocollab-sandbox/images/role-b-python311.sif`。
- 镜像 SHA-256：`4afc893616d899e99cb640676681714f8ffd27da1daf49e70c4b520955241a12`。
- 从原框架镜像本地构建，继承已锁定依赖，无新增第三方运行依赖。运行时使用镜像安装包，不挂载开发源码覆盖安装包。
- 正式类：`evo_ma.agents.researcher:ResearcherAgent`、`evo_ma.agents.reviewer:ReviewerAgent`。
- API 适配、显式加密凭据启动、私有记忆和免费搜索为本轮 supporting modules；共享契约未修改。

## 离线验证

最终安装镜像中，全量既有及新增测试 **276 passed in 9.30s**。之后新增本地演示控制器测试，单独补跑 **9 passed in 0.42s**。共 **285 项通过**，全部断网、没有调用付费 API。它们验证行为、协议、隔离启动参数、预算、错误处理与工具证据约束，不是课程评测集成绩。

v1 提交前重新运行完整测试，在同一固定安装镜像中得到 **285 passed in 9.94s，0 failure / 0 error / 0 skipped**；网络关闭，未注入 key。日志与 JUnit 结果已纳入证据包，XML 仅移除了主机 hostname。本次发布未追加真实模型生成请求。

另通过实际本机启动器，以固定模型回复完成 Researcher 写文件、导出、提交、Reviewer 读取、审查五步。每步是单独的 Apptainer 角色进程，文件导出与 hash 校验真实执行。这项 mock 模型测试不计入真实模型质量。

此前 WSL/Apptainer 基础环境已通过 14 项操作系统检查，包括工作区隐藏、只读输入、清洁环境、代码禁网、资源限制、超时后子进程清理等。新入口沿用相同隔离选项；其自身 mock 与真实流程也已运行。未配置工作区总磁盘配额，正式 C SandboxBackend 尚需集成。

## 免费联网验证

- Wikipedia 默认后端真实查询返回 2 条结果。默认只搜索 Wikipedia，不是任意网页搜索。
- `https://www.iana.org/help/example-domains` 获取成功，正文 1,279 字符，未截断。
- 原始 ToolResult：`/home/aurora/evocollab-sandbox/reports/roleb-source.json`。
- 修复联网镜像 DNS 配置：联网入口显式只读挂载 `/etc/resolv.conf`；禁网执行入口不变。
- SearchTools 拒绝非公网目的地、带凭据 URL 与非文本格式；重定向目标重新检查。获取回执保留原 URL 和最终 URL。DNS/慢响应头仍应由外层进程总超时兜底。

## 首次真实模型闭环

执行 ID：`live-b-7a5227fcfa4e`。开始于 2026-11-14 12:32 UTC（本地 20:32）。

初始输入是上一节实际获取的 IANA 正文回执；没有要求模型重新搜索。此处验证从可信来源证据到研究报告及审阅的工作流，不宣称端到端自主发现来源。

| 步骤 | 实际模型选择的动作 | 实际工具结果 |
| --- | --- | --- |
| 1 Researcher | files.write | 生成 Markdown 报告，附来源获取记录 |
| 2 Researcher | artifacts.export | 冻结真实文件、计算 SHA-256、返回版本引用 |
| 3 Researcher | submit | 提交导出引用及来源证据事件 |
| 4 Reviewer | files.read | 重新核验精确提交版本的 hash 并读取完整正文 |
| 5 Reviewer | submit | 对照公开验收标准与 IANA 正文，给出 pass |

- 请求及服务返回模型：`deepseek-v4-pro`。
- 真实模型请求 5 次，无格式修复、无自动重试。
- 输入 19,821 token，输出 1,166 token，总计 20,987 token。
- 从本地控制器启动到收到最终审查约 18.36 秒，不包含之前来源获取及环境构建时间。
- 报告 SHA-256：`c1748c2471bf9cd32b2fb6d073a41443c618b0a58638800d65a5f7b77cc3af8a`。
- 实际记录目录：`/home/aurora/evocollab-sandbox/reports/live-role-b/20261114T123223Z-4f4ccf9c/`。
- 公开报告、脱敏摘要和测试日志另复制至 Windows 工作区的 `local-sandbox/role-b-results/`，在 Git 仓库外。

用户在 2026-11-14 确认本轮实际消费为 **CNY 0.07**，对应上述 5 次请求、20,987 token 和 `deepseek-v4-pro`。这是用户提供的实际费用记录，未由程序读取账单。

此前按核对时官网峰时、未缓存输入及输出单价估算：`19821 × 1.32 / 1000000 + 1166 × 3.96 / 1000000 = USD 0.03078108`。该值仅为历史保守估算，不能替代已确认的实际消费，也不用于外推 HKUST 价格。[DeepSeek 价格](https://api-docs.deepseek.com/quick_start/pricing/)

两角色共用持久账本，保留 6 次请求/40,000 token 的首轮上限，已用 5 次；没有删除或重置账本。剩余 1 次不足以再次完整跑五步演示，不能无提示循环重跑。

## 版本与凭据

官网当前将 `deepseek-v4-pro` 映射到 DeepSeek-V4-Pro-0813，HKUST 目录列出 `deepseek/deepseek-v4-pro-0813`。本轮避免使用两平台版本不同的 Flash。官方返回的是别名，不能仅凭响应字段证明未来版本不漂移。后续学校 key 到位后还要核验账户实际模型目录、鉴权及生成设置。[DeepSeek 模型说明](https://api-docs.deepseek.com/quick_start/pricing/)、[HKUST 模型目录](https://itso.hkust.edu.hk/services/general-it-services/generative-ai-tools/hkust-genai-api-service/supported-models)

用户 key 已由当前 Windows 用户的 DPAPI 加密保存在仓库外；真实调用验证可用。可信启动器在内存解密，传给角色模型进程，不写入 task/case、源码、报告或命令参数。后续同机器同用户可复用，不需每次重新输入。HKUST/HKGAI 的真实 key 尚未验证。

同日后续更新：HKUST key 已独立加密保存并通过实际 GET /models 验证，确认 Pro-0813 可用；没有发送 HKUST 生成请求。上段未验证状态是首次官网 smoke 完成时的记录。后续计划见 [优化与实验安排](../modules/ROLE_B_EXPERIMENT_PLAN.md)。

## 尚未完成的整组项目工作

本轮交付的是两个 B 角色的可用本地版本及支持模块。仍需与 FENG/C 的正式调度器、完整文件/代码/Git 工具、SandboxBackend 集成；完善独立 evaluator、训练/验证/冻结测试划分以及记忆演化实验。本地演示没有执行代码测试或 Git 发布，也没有证明隐藏测试完成率、复杂研究质量或记忆带来的统计提升。
