# Role B v2 本地交接

2026-11-14：本地分支 `feat/research-review-v2`，未 commit、未 push，v1 对照基线 `cc34ece`。Researcher 已完成真实写入、导出、提交；Reviewer 已修复引用与事件 ID 阻塞。最终 HKUST 同题三轮 v2 为 21/21，按公共字段契约事后审计后 v1 同样 21/21，不宣称 v2 整体胜出。[本轮完整报告与证据](../reports/role_b_v2_repair/README.md)、[前轮历史结果](../reports/role_b_v2/README.md)

## 角色接口

| 条件 | Researcher | Reviewer |
| --- | --- | --- |
| v1 对照 | `evo_ma.agents.researcher:ResearcherAgent` | `evo_ma.agents.reviewer:ReviewerAgent` |
| v2 | `evo_ma.agents.researcher:ResearcherAgentV2` | `evo_ma.agents.reviewer:ReviewerAgentV2` |

均无参数构造，保持 `step(task, context, services) -> AgentReply` 和公共 `TaskInput/AgentContext/AgentReply`。默认 registry 未替换，v2 由可信入口显式选择。当前提示词版本为 `researcher-v2-diagnostic-1`、`reviewer-v2-citation-repair2`。[Researcher v2 协议](RESEARCHER_V2.md)、[Reviewer v2 协议](REVIEWER_V2.md)、[原公共接入约定](ROLE_B_V1_HANDOFF.md)

Researcher 要求正文主张、精确引文、来源事件及限制条件对应，并绑定真实写入、导出和文件 hash。Reviewer 独立读取当前产物与来源；精确引文/事件错误可在同一步有界修复，JSON 修复共用最多两次模型调用。实际缺失、截断、陈旧或未授权材料仍被拒绝。程序证明出处与协议完整性，不证明语义蕴含。

当前闭环覆盖单文件 Markdown/TXT，`ArtifactRef.sha256` 须等于该文件字节 hash。C 若导出多文件归档，仍需对齐包内文件证据，不能把归档 hash 当文件 hash。完整四角色调度与 C 的生产工具网关须单独集成。

## 本机执行与凭据

单步入口 `scripts/local/run_role_b.py` 支持 `--case PATH --mock|--real --provider deepseek|hkust-deepseek --agent-version v1|v2 --budget-profile legacy|paired-v2|repair-v2`。本轮两版本均使用 `repair-v2` 固定镜像：

```text
/home/aurora/evocollab-sandbox/images/role-b-v2-repair-python311.sif
SHA-256: 35ba32d80974f1c6df51b016fd5222e4d3e03124a56afb13fb6e25a59edb637a
```

镜像 root 所有、0444，不热加载角色源码。构建文件 `scripts/local/images/role-b-v2-repair-python311.def`；改角色代码后要重新构建并另存实验批次。第一版修复镜像已另存为 `role-b-v2-repair1-python311.sif`，legacy、paired-v2 镜像与历史记录保持原状。

每步 1 CPU、512 MiB、64 进程、180 秒 worker 上限、1 MiB 捕获输出；模型单次 60 秒、128 KiB 输入、4,096 最大输出，temperature 0。Researcher 最多 8 个动作、Reviewer 最多 3 个动作，每任务 600 秒。mock 禁网；真实 key 通过 `Invoke-RoleBWithKey.ps1` 读取仓库外 Windows DPAPI 凭据，仅经环境进入来源匹配的固定 worker，不写任务、参数、报告或工具子进程。[本轮 API/预算说明](ROLE_B_V2_REPAIR_API.md)、[两平台接口与历史探针](ROLE_B_V2_API.md)

HKUST 使用 `deepseek/deepseek-v4-pro-0813`，官网使用对应的 `deepseek-v4-pro` 别名。实际返回模型和 usage 均记录；接口兼容不证明两平台底层完全一致。

## 独立评测与复现

主机评测器独立评分，私有规则不进入 worker；开发者可见这些规则，故它们不是独立保密留出集。公开数据为 6 个审阅任务（好/坏各 3）和 1 个写作任务，来源是明确标记的合成快照。[评分说明](ROLE_B_V2_EVALUATION.md)、[本轮协议](ROLE_B_V2_REPAIR_PROTOCOL.md)

不使用 key 的准备检查：

```text
python3 scripts/local/evaluate_role_b_campaign.py --prepare-only --repetitions 3 --output NEW_DIRECTORY
```

真实调用必须使用仓库外的新报告目录；以下命令仅作复现示例，会消耗现有账本余额。`contract-v2` 复现本轮原冻结评分，后续新实验默认 `contract-v3`：

```powershell
$roleBRepo = '/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
& .\scripts\local\Invoke-RoleBWithKey.ps1 -Provider hkust-deepseek -WslArguments @(
  '-d', 'Ubuntu-24.04', '--exec', 'python3', "$roleBRepo/scripts/local/evaluate_role_b_campaign.py",
  '--real', '--provider', 'hkust-deepseek', '--repetitions', '3',
  '--checker-revision', 'contract-v2',
  '--output', '/home/aurora/evocollab-sandbox/reports/role-b-v2/new-repeat-run')
```

每轮新工作区、关闭记忆/反思、同来源缓存、交替版本先后；源文件、镜像、数据与规则在每轮前后校验 hash。失败和未运行任务保留在分母。单题入口 `evaluate_role_b_v2.py --budget-profile repair-v2 --versions v2 --cases case-04,case-07` 可用于针对性验证。原始报告根目录 `/home/aurora/evocollab-sandbox/reports/role-b-v2/repair-20261114/`，交接副本在 `docs/reports/role_b_v2_repair/`。

## 当前验证与余额

- 最终角色镜像全套离线测试 **523 passed / 29.17 秒**；后续主机评分配置/入口回归 **98 passed / 16.60 秒**，含新增 24 项评分契约测试，二者有重叠。
- 最终 HKUST 三轮：Researcher 3/3；Reviewer 好报告通过 9/9、坏报告检出 9/9，误放行与误拦截均 0/9。官网此前同题交叉验证两版均 2/2，单独报告。
- 第一组三轮 v2 的 20/21 失败批次完整保留。最终原冻结成绩 v1 20/21、v2 21/21；v1 一题是 observed/expected 字段规则误扣。调用结束后仅修正 case-06 评分配置并离线审计，两版为 21/21，未增加模型调用。
- 本轮 **142 次、652,033 token**：v1 66 次、v2 76 次；HKUST 132 次、官网 10 次。付费测试已结束。共享账本总上限 200、每版本 100、官网额外 20，剩余 v1 34、v2 24、官网 10；切换平台、目录或重启不会重置。
- 费用参考估算合计约 HKD 13.29 等值，未查询实账；旧 paired-v2 与 legacy 账本未变。[用量、价格假设及审计](../reports/role_b_v2_repair/COSTS.md)

这是 7 道开发题各重复 3 次，不能外推课程隐藏成绩。v2 本批 token 与耗时高于 v1；下一阶段应使用独立新题、联网任务和人工盲评衡量引用语义与审阅质量，再决定优化方向。
