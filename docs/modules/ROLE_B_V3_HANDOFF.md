# Role B v3 交接与接入

本次交付面向既有分支 **`feat/research-review`**，提交说明为 `researcher & reviewer - v3, with test results`。v3 开发阶段使用过本地分支 `feat/research-review-v3`；旧报告中的“不 commit/push”描述的是当时状态，不能理解为当前发布禁令。v1/v2 实现和历史实验保留，v3 是当前交接入口；通过可信启动参数显式启用，默认系统 registry 不替换。公共 `TaskInput/AgentContext/AgentReply` 契约不变。交付范围见 [发布摘要](ROLE_B_V3_RELEASE.md)，实际提交与远端状态以 Git 记录为准。

完整结果与复现证据见 [v3 实验报告](../reports/role_b_v3/README.md)，单一主题四份实际回答及后续补测见 [showcase](../reports/role_b_v3_showcase/README.md)，正式对照样例见 [SAMPLES](../reports/role_b_v3/SAMPLES.md)。原阶段全部失败、修复及反思费用见 [COSTS](../reports/role_b_v3/COSTS.md)。最终全套离线测试 **792 passed**；最终提示词为 `researcher-v3-compact-revision3`、`reviewer-v3-check-repair1`。正式两轮同题对照使用更早的 revision2，最后修复的回归另存，不能混成同一批；样本规模不足以证明 v3 普遍优于 v2。

原阶段 107 次 HTTP / 621,167 token，加后续同题展示 3 次 / 15,549 token，累计 **110 次 / 636,716 token**，全部官方 DeepSeek，HKUST 0。v3 使用 87/100 次；v2 本批使用 23 次，加旧 repair 的 76 次为 99/100。记录是截至本次交付的用量，不是新机器可以重新领取的额度；不要重置账本或把历史快照当成空白活动账本。

| 角色 | 入口 | v3 变化 |
| --- | --- | --- |
| Researcher | `evo_ma.agents.researcher:ResearcherAgentV3` | 紧凑证据附录及公开语言要求；真实回执执行状态、陈旧 hash 拒绝、URL/事件/摘录细分修复；保留 v2 的原文/事件/写入/导出/hash 绑定 |
| Reviewer | `evo_ma.agents.reviewer:ReviewerAgentV3` | 简短总结及可执行问题，验收检查记录的安全修复；保留完整来源、当前版本和一次有界修复；只合并完全重复的问题 |

默认 `SearchTools()` 的关键词搜索仍覆盖英文 Wikipedia；`OfficialSearchTools()` 则使用 Python 3.14 json/pathlib/asyncio-task 三页的冻结官方索引。控制层选择一个后端，当前没有自动联合查询或 Wiki/官方索引回退；索引也不是整个 Python 官网。查询不代表正文已获取，必须实际 fetch。已实测从没有 URL、没有预载正文的输入自行 query→fetch→交付，但题目明确要求在该索引内搜索，不能推出任意论文、概念或算法问题都能可靠完成。[Researcher v3 及索引](RESEARCHER_V3.md)

Reviewer 的反馈可交给 Researcher，在合法 scope 内读取旧文件，以真实旧 hash 更新并导出新版本；重新审阅必须绑定新版本。当前本地链只处理 Markdown/TXT，未接 C 的代码执行或多文件归档。[Reviewer v3](REVIEWER_V3.md)

## 队友接入顺序

角色入口与单步契约可直接复用，但单独注册类不等于四角色真实运行已经接通：

```python
from evo_ma.agents.researcher import ResearcherAgentV3
from evo_ma.agents.reviewer import ReviewerAgentV3
from evo_ma.runtime.registry import default_registry

registry = default_registry()
registry.register("researcher", ResearcherAgentV3(), replace=True)
registry.register("reviewer", ReviewerAgentV3(), replace=True)
```

FENG 的控制层仍需注入真实 `ModelClient`、获准工具、过滤后的消息/记忆/产物，并执行每步返回的动作后反馈实际回执。当前主 Dispatcher 仍有 mock 模式限制，需要与 FENG 明确真实模式语义；不能只换 registry 就把 mock 事件记为真实成功。C 需要对接文件、导入导出及 `code.test` 的实际回执。共用的产物字段、scope 和版本要求见 [Role B 接口交接](ROLE_B_V1_HANDOFF.md)，其历史完成状态不替代本页的 v3 状态。

建议下一次整组验收使用“只给需求、不给 URL”的任务：Coordinator/Coder 提研究子任务 → Researcher 搜索并导出研究说明 → Coder 通过授权产物导入资料并实现 → 实际测试 → Reviewer 读取对应版本和测试回执。当前只验证了 B 内部文本返工，尚未验证这一整条链。

冻结记忆辅助模块验证训练来源、角色/scope、证据和 snapshot hash，训练与评测家族分离。只给角色投影后的自身记忆，不挂载完整学习库或评分规则；无记忆条件清空上下文记忆。检索、模型声明使用、独立完成分别统计，verified 只表示归属/证据记录有效。[记忆实验接口](MEMORY_EXPERIMENT.md)

## 换电脑先做离线验证

使用 Linux/WSL 和 Python 3.11。首次安装需包源或预先准备的 wheel 缓存；安装后以下测试与 mock 命令不需要 API key，不产生付费模型调用：

```bash
python3.11 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install --no-deps --no-build-isolation -e .
python -m evo_ma doctor --offline
python -m pytest -q
python -m evo_ma.role_b --case fixtures/dev/researcher/official_source.json --mock --agent-version v3 --budget-profile experiment-v3
```

最后一条是显式 v3 的单步 mock 示例：读取固定模拟模型回复，返回一个 `search.fetch` 请求，不实际联网或交付整篇报告。全套测试覆盖两个 v3 角色和边界；mock 请求成功不等于真实检索成功。记忆存储使用 POSIX 文件能力，不将 Windows 原生 Python 当作全量测试环境。

真实 WSL/Apptainer 运行器是 Aurora 本机配置，**克隆仓库后不能直接在任意电脑开箱运行**。迁移时需要由可信控制层明确配置：

| 配置项 | 现状与迁移要求 |
| --- | --- |
| 仓库、镜像及工作目录 | `scripts/local/run_role_b.py`、评测器和构建脚本包含 `/home/aurora/evocollab-sandbox` 与 `/mnt/e/...` 路径；迁移需一致适配并重新验证权限与隔离 |
| 基础镜像与构建输入 | v3 定义依赖本机 v1 Python 3.11 基础 SIF 及独立源码快照；SIF 未入库，须准备匹配依赖的基础环境再构建新只读镜像，不覆盖旧实验快照 |
| 资源与网络 | 对接 C 的正式运行后端，验证 CPU/内存/进程/超时和输入只读约束；主机搜索与角色模型访问分别配置，不能把工具名存在当作网络已接通 |
| 凭据与预算 | 使用本机自己的凭据配置和明确授权的活动预算；Windows DPAPI 凭据只适用于原用户/机器，不复制给队友，不加入任务或仓库 |
| 实验记录 | 保留历史源码/数据/镜像 hash；新机器或参数改变时新建批次，不能把旧成绩当作迁移后的验证 |

## 本机启动

角色运行在固定只读镜像 `/home/aurora/evocollab-sandbox/images/role-b-v3-quoterepair-python311.sif`，构建源为 `scripts/local/images/role-b-v3-python311.def`；构建脚本 `scripts/local/build_role_b_v3.sh` 拒绝覆盖已存在镜像。只复制运行源码与项目元数据，不包含私有评分配置。正式两轮对照的旧镜像及失败批次均保留，最后的修复回归另记。

主机评测器新增需要 Pydantic，独立环境 `/home/aurora/evocollab-sandbox/host-v3/bin/python` 为 Python 3.11，安装仓库已锁定的 `pydantic==2.14.3`；不改系统 Python。API、预算和反思 worker 说明见 [ROLE_B_V3_API.md](ROLE_B_V3_API.md)。

免费准备（新目录）：

```text
/home/aurora/evocollab-sandbox/host-v3/bin/python scripts/local/evaluate_role_b_v3.py --prepare-only --stage paired --output /home/aurora/evocollab-sandbox/reports/role-b-v3/new-prepare
```

真实运行经已保存凭据 helper；默认优先官网，无自动学校回退。以下是会计费的调用格式，不表示发布操作需要再跑实验。当前 v2 只剩 1 次、v3 剩 13 次 HTTP 额度，无法直接按这个示例重做完整两轮对照；真正重跑前必须先明确新的实验授权与独立批次，不能清空旧账本：

```powershell
$roleBRepo = '/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
& .\scripts\local\Invoke-RoleBWithKey.ps1 -Provider deepseek -WslArguments @(
  '-d', 'Ubuntu-24.04', '--exec', '/home/aurora/evocollab-sandbox/host-v3/bin/python',
  "$roleBRepo/scripts/local/evaluate_role_b_v3.py", '--real', '--stage', 'paired',
  '--provider', 'deepseek', '--repetitions', '2',
  '--output', '/home/aurora/evocollab-sandbox/reports/role-b-v3/new-paired')
```

`--stage feedback` 执行真实审阅/返工/复审；`discovery` 执行查询/实际抓取/写作；`memory --training-run PATH` 从已完成反馈训练批次反思并冻结，然后运行无记忆/冻结记忆对照。每阶段输出新目录，保留原产物与逐步记录；不以换目录重置预算。原英文输出、语义与证据边界仍适用。[预定实验协议](ROLE_B_V3_PROTOCOL.md)
