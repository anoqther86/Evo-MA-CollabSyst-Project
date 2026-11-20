# Role B v4 交接说明

当前 v4 工作位于本地分支 `feat/research-review-v4`，尚未 push。它在已发布的
v3 基础上增加搜索来源、查询调整和可评测的提示词缓存布局。最终真实调用结果、
失败记录与镜像指纹以[实验结果入口](../reports/role_b_v4/README.md)为准；
本文件不把计划中的实验描述为已经通过。

后续 Reviewer 引用阻塞修复见 [专门交接说明](ROLE_B_V4_REVIEWER_REPAIR.md)。
本文件所述 `experiment-v4` 为历史 r6 实验；修复后的 Reviewer 需显式选择
`reviewer-repair-v4`，使用新镜像与独立追加额度。直接导入当前源码的
`ReviewerAgentV4` 则包含这项修复，公共角色接口没有改变。

## 版本入口与公共接口

| 功能 | 入口 |
| --- | --- |
| Researcher v4 | `from evo_ma.agents.researcher import ResearcherAgentV4` |
| Reviewer v4 | `from evo_ma.agents.reviewer import ReviewerAgentV4` |
| v4 搜索工具 | `from evo_ma.tools.research_search import ResearchSearchTools`，别名 `SearchToolsV4` |
| 单步 worker | `python -m evo_ma.role_b` |
| 本机隔离运行入口 | `scripts/local/run_role_b.py` 的 `execute(...)` 或 CLI |
| 评测入口 | `scripts/local/evaluate_role_b_v4.py` |
| 构建入口 | `scripts/local/build_role_b_v4_r6.sh` |

`TaskInput`、`AgentContext`、`AgentServices`、`AgentReply`、`BoundToolRequest`、
`ToolResult`、`ModelUsage` 和 `RoleExecutionResult` 的公共契约均未改变。
角色仍通过 `step(task, context, services)` 返回下一步动作，不直接访问文件、
网络或另一个角色的工作目录。v1-v3 类和既有实验 profile 保留。

两个新角色都接受可信构造参数：

```python
researcher = ResearcherAgentV4(cache_layout=True)
reviewer = ReviewerAgentV4(cache_layout=True)
```

默认 `True` 将稳定的规则与上下文前缀放在易复用的位置；`False` 是同一 v4
策略下的布局对照。两种布局都保留证据和校验规则。不要从任务文本、模型回复或
任务 JSON 读取这个参数。它不是 DeepSeek 服务端的缓存开关，不能保证命中率。

## Coordinator 如何接入搜索

`ResearchSearchTools.execute(BoundToolRequest) -> ToolResult` 符合公共
`ToolGateway` 接口，但只负责 `search.query` 和 `search.fetch`。
Coordinator 应注入复合 gateway，把这两个名字交给搜索组件，把
`files.*`、`artifacts.*`、`code.test` 交给已有的授权工具组件；不要把搜索组件
当作完整文件与工件 gateway。以下仅演示路由关系，实际网关仍负责权限与审计：

```python
class CombinedGateway:
    def __init__(self, workspace_gateway):
        self.search = ResearchSearchTools()
        self.workspace = workspace_gateway

    def execute(self, request):
        if request.tool_name in self.search.catalog:
            return self.search.execute(request)
        return self.workspace.execute(request)
```

`BoundToolRequest` 的 `run_id`、`task_id`、`caller`、`scope_id` 和 `request_id`
必须由可信 Coordinator 根据实际执行任务绑定。工具回执应完整进入当前角色可见的
`Observation`，并关联可信 `evidence_event_ids`，供引用与审查校验使用。

必须保留同一搜索组件实例跨步骤使用。`source_id` 对应的注册表目前在内存中，
按 `(run_id, caller, scope_id)` 隔离；每步重新创建实例或进程重启会失去旧 ID。
需要恢复运行时，应实现可信回执恢复，或让角色重新查询/使用可见 URL 获取正文，
不能放宽作用域校验。Reviewer 不能直接使用 Researcher 的私有 source_id；
交接工件中的公开 URL 可以作为重新获取正文的入口。

目前专用评测器的 `discovery` 和 `recovery` 阶段已显式注入该组件；
`cache` 阶段保留固定公开证据快照，避免将搜索波动混进布局对照。
公共 Dispatcher 的默认 mock 路径未改变。

## 搜索覆盖与证据要求

新工具尝试公开网页发现，并明确记录后端、失败、空结果与回退。文档入口覆盖
Python、Oracle Java/OpenJDK、C++ 参考与 Microsoft C++、MDN JavaScript、
TypeScript、Go 和 Rust 等。固定入口索引只提供导航信息，不能当作已获取正文。
`search.fetch` 可读取实际网页文本；`discover_links=True` 可额外返回页面中的
可见链接，目标页面仍须单独读取。

搜索标题、摘要、索引主题标签和链接发现均不构成全文证据。Researcher 的事实引用
需要实际 `search.fetch` 正文、可匹配引用片段、URL 和事件；截断或不完整材料需要
保留限制。Reviewer 继续核对实际输入工件版本和证据，不能仅因为 Researcher
声称已核实就放行。

搜索源站可能限制访问、返回挑战页或无相关结果，动态网页与地区差异也会影响正文。
当前排序与固定索引覆盖有限，不能保证任意开放题、中文题或论文名称都有相关结果。
Researcher 会依据回执调整查询，并阻止重复的无产出查询；该机制不等于保证找到答案。
PDF 解析仍不支持，不应以 PDF 链接或摘要代替完整论文阅读。

## 可信运行设置、缓存统计与费用边界

```python
result = execute(
    case_file,
    real=True,
    provider="deepseek",
    agent_version="v4",
    budget_profile="experiment-v4",
    cache_layout=True,
)
```

CLI 使用 `--agent-version v4 --budget-profile experiment-v4 --provider deepseek
--cache-layout on`；对照使用 `--cache-layout off`，离线使用 `--mock`。
真实调用通过现有 `Invoke-RoleBWithKey.ps1` 读取本机加密凭据，密钥不进入仓库、
case JSON 或命令参数。队友迁移机器后需配置自己的凭据与运行路径。

`experiment-v4` 只允许 DeepSeek 官网，不自动切到 HKUST。Researcher、Reviewer、
两种布局、可选 v3 对照、失败请求和修复请求，共用 **150 次 HTTP 总额度**，不是
每个角色或每个条件各 150 次。旧 v2/v3 账本保持原状。固定新账本为：

```text
/home/aurora/evocollab-sandbox/role-b-v4-control/experiment-v4-pro-0813.json
```

API 缓存 hit/miss 与可选 cached_tokens 被单独验证、记录在账本中；未知值不补零，
无效缓存计数不影响基本 token 记账。worker stdout 仍是原 `RoleExecutionResult`；
缓存诊断写入 stderr，由 launcher 提取为外层 `cache_usage`。
统计应显示 known/partial/unknown/invalid 覆盖情况，不能只报告一个命中比例。
具体格式与异常计费规则见 [API 与预算说明](ROLE_B_V4_API.md)，实验设计见
[开发评测协议](ROLE_B_V4_PROTOCOL.md)。

## 固定镜像与离线测试

以下命令在已安装 Ubuntu 与 Apptainer 的本机 WSL 内执行。构建脚本使用既有
Python 3.11 基础镜像，无需在线安装依赖；它要求 root，且只接受尚不存在的固定
构建目录和目标镜像。已有实验镜像不能原地覆盖，后续修订应由维护者保留旧快照后
建立新的可追踪构建与批次，不要删除旧镜像来规避该保护。

```bash
repo='/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
sudo bash "$repo/scripts/local/build_role_b_v4_r6.sh"
```

目标镜像是 `/home/aurora/evocollab-sandbox/images/role-b-v4-r6-python311.sif`。
脚本会执行镜像内导入/profile 检查、固定只读权限并打印 SHA-256。
验证该镜像已安装代码的完整离线测试可使用：

```bash
repo='/mnt/e/MScAI_Schooling/Natural Language Processing/Project/EvoCollab-NLP/Evo-MA-CollabSyst-RoleB'
image='/home/aurora/evocollab-sandbox/images/role-b-v4-r6-python311.sif'
/usr/bin/apptainer exec --containall --cleanenv --no-home --net --network none \
  --bind "$repo:/repo:ro" --pwd /repo "$image" \
  python -m pytest -q -o cache_dir=/tmp/pytest-cache-v4
```

这是无网络测试，不会调用付费模型。若验证尚未装入镜像的工作区代码，可额外设置
`--env PYTHONPATH=/repo/src`，但须把这种结果明确标为工作源码测试，不能冒称已验证
旧镜像内的代码。镜像、代码或 fixture 改动后需要新评测批次，保留既有失败记录。

当前仓库、镜像、凭据 helper 与工作目录包含本机固定路径；迁移需要一致适配并重新
验证隔离与权限。此版本尚未完成 Coordinator、Researcher、Coder、Reviewer 四角色
整体运行链的接线与端到端验收，独立角色测试或专用评测成功不能替代该项验收。
