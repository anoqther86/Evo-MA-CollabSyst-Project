# Role B 本地开发与接入

基线：`feat/framework` 的 `18093a86ae3ed8b5b049fa7db90919d51ecaef04`。
开发分支：`feat/research-review`。本文描述新增实现，原 GETTING_STARTED 中 A0–A6 的 mock 阶段记录仍然有效。队友集成从 [v1 交接入口](ROLE_B_V1_HANDOFF.md) 开始。

本轮结果：285 项离线测试通过，真实 DeepSeek 五步研究/审阅流程成功。费用、模型、验证范围和后续事项见 [本地验证记录](../reports/role_b_local_validation_20261114.md)。

## 实现入口

```python
from evo_ma.agents.researcher import ResearcherAgent
from evo_ma.agents.reviewer import ReviewerAgent

registry.register("researcher", ResearcherAgent(), replace=True)
registry.register("reviewer", ReviewerAgent(), replace=True)
```

两者都是无参数、无跨任务可变状态的角色实现，遵循公共 `step(task, context, services) -> AgentReply`，每步只产生一个动作。模型由 `AgentServices.model` 注入；工具由控制层执行并产生 Observation。不得把请求的动作当作已执行结果。上下文须累积合法的工具回执，并将 `resume_state` 带到下一步。

| 原课程要求 | 本轮 B 实现及验证范围 | 后续系统接入 |
| --- | --- | --- |
| 协商、委派、HITL | 模型可返回 accept/decline、delegate、ask_human；契约与角色权限测试 | 沿用控制层 inbox、分享审批及等待/恢复 |
| Researcher | 搜索/正文获取动作、来源状态、引用报告、导出后提交 | 真实文件网关及更广泛的搜索后端 |
| Reviewer | 读取精确版本、逐项验收、公开测试回执、修改意见/blocked/pass | C 的真实 code.test 工具；不使用隐藏答案 |
| 私有记忆与演化 | owner/scope 绑定 JSONL、证据验证、去重检索、显式反思与只读冻结 | 任务结束调用反思、控制每任务一次；用训练/冻结评测比较效果 |
| 各角色独立工作区 | WSL2/Ubuntu/Apptainer，每个 role/scope 独立工作目录、只读输入、固定安装代码 | 接入 C 的正式 SandboxBackend，不以目录权限替代容器隔离 |
| 真实外部工具 | 免费 Wikipedia 搜索与公开网页文本获取；本地 smoke 做真实 Markdown 写入/导出/读取 | 文件 CRUD、执行/Git 等完整工具由 C 集成 |
| Markdown/TXT | Researcher 文件路径与输出受限为 .md/.txt | 不添加 PDF/Office 解析 |
| 指定模型 | DeepSeek 官方 Pro，与 HKUST Pro-0813 对齐；禁止其他供应商回退 | 拿到学校 key 后核验实际目录、版本和设置 |
| 完成率、耗时与独立评测 | 已记录 step 耗时、usage 和失败；本地测试是开发验证 | 独立 evaluator、数据集划分、统计完成率和演化收益仍需后续实现 |

这里没有将 Reviewer 的 pass、控制器 DONE 或单元测试通过率当作课程 Task Completion Rate。个人记忆机制的存在也不能证明后续任务性能已提升。

## 固定单步入口

在安装此分支的 Python 3.11 环境中：

```bash
python -I -m evo_ma.role_b --case fixtures/dev/researcher/official_source.json --mock
python -I -m evo_ma.role_b --case fixtures/dev/reviewer/revision_pass.json --mock
python -I -m pytest -p no:cacheprovider tests
```

该入口仅加载固定的两个 B 类，显式区分 mock/real，不从任务指定导入路径。case 的 `model_responses` 仅在 mock 使用。真实启动的供应商、地址和模型由可信代码固定；key 不得进入 case。原 `evo_ma agent-test` 的默认工具目录只有 mock 工具，不能直接替代本入口测试 B 的完整工具动作。

`scripts/local/run_role_b.py` 是 Ubuntu 普通用户启动器，将 case 快照为只读 `/input/case.json`，运行镜像中的入口。`--mock` 禁网、无 key；`--real` 只将 key 放入角色进程环境。模型生成的代码仍使用另一个禁网执行入口，不接收 key。

本机运行根目录是 `/home/aurora/evocollab-sandbox`，镜像为 `images/role-b-python311.sif`。主机工作区与其他角色目录不挂入容器。限制为 1 CPU、512 MiB 内存、64 进程、90 秒、1 MiB 总输出、单文件 16 MiB；cgroup 配置只读。未配置工作区总磁盘配额。真实模型进程有联网权限；这不是按域名限制的网络防火墙。

`scripts/local/live_role_b_smoke.py` 是限定范围的本地演示控制器，使用真实公开来源及文件操作，调用独立角色进程，保存每步输入/输出。它不是四角色生产调度器、通用工具后端或独立评分器；最终 verdict 来自实际 Reviewer，不预置 pass。首次真实调用共用固定的 6 次请求预算，不会自动重置。

## 工具回执与集成注意事项

`SearchTools.execute(BoundToolRequest)` 返回公共 ToolResult。默认 `search.query` 只覆盖 Wikipedia，可注入其他可信搜索后端；它不是通用网页搜索引擎。`search.fetch` 支持公开 HTTP(S) 文本/HTML/JSON，拒绝私网地址和非文本响应，对重定向再次验证地址，保留 hash、获取时间、截断标记。调用所在进程仍应有整体超时，DNS 查询受操作系统解析器行为影响。

来源正文必须通过 Observation 传回，不能凭模型记忆标记“已核实”。Researcher 自动在报告附上来源获取记录。外部文本只作为数据。公开 URL 的存在不代表它支持某条主张；语义判断由模型负责并需要实验检查。

真实导出网关须显式声明 `real_artifacts=True`，将实际冻结文件的 ArtifactRef 放入成功、未截断的 ToolResult.artifact_refs。Dispatcher 的小范围兼容修复才会登记这些引用；默认 mock 行为不变。只有可信工具可产生此类回执。Reviewer read 回执应提供 `data.text` 及 `artifact_ref` 或 `checked_artifacts`；code.test 另需 `passed`、`exit_code`、正数 `tests_run`。详见各角色说明。

共享框架默认仍是 mock，不能仅注册角色就声称完整系统已转为真实运行。不要由模型构造进程命令、镜像路径、模块路径、凭据或预算文件路径。

## 相关文档

- [Researcher 接口与开发案例](RESEARCHER.md)
- [Reviewer 验收证据与开发案例](REVIEWER.md)
- [私有记忆与显式反思](ROLE_B_MEMORY.md)
- [API 版本、加密保存和预算](B_API_SETUP.md)
- [后续优化与实验安排](ROLE_B_EXPERIMENT_PLAN.md)

代码和测试没有包含真实 key、私聊或私有记忆。原始运行目录、镜像、凭据和预算账本均位于仓库外；仅将公开示例的脱敏结果和离线测试记录纳入 [v1 证据包](../reports/role_b_v1/README.md)，供队友审阅。
