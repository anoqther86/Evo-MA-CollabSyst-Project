# Coordinator 与公共框架交接

FENG Fuzhao · 给负责最终整合和展示 CLI 的组员 B · 2026-11-22

## 接哪个版本

FENG 的工作分支为 `feat/feng-integration`。提交 `772d5ac` 包含 Coordinator 超时恢复、未结束子任务的收尾、产物导出参数和旧上下文序列化修复。`feat/framework` 是早期公共骨架。合并时请保留三人的真实提交历史。在自己的集成工作区用 `git merge-base --is-ancestor 772d5ac HEAD` 核对候选版本是否已包含这批修复，退出码 0 表示已包含。[修复与验证记录](../reports/FENG_COORDINATOR_RECOVERY_ACCEPTANCE.md)

| 版本或作业 | 实际验证内容 |
| --- | --- |
| 三人组合树 `f4dd4fef` · 作业 `793833` | FENG `49d9dbc`、B `0615d8a`、C `935abae`。六道原题按当时冻结的独立验收条件通过 2 道、失败 2 道、超时 2 道。[六题逐份交付](../reports/FENG_TEAM_MID_TEST.md) |
| 三人组合树 `2a585c7a` · 作业 `793895` | 真实 HKGAI 自拟无搜索任务，需求方读回 Coder 交付的文件并核对正确。全库发现两条旧档回放失败。 |
| 三人组合树 `5902d4fe` · 作业 `793899` | 修复旧档兼容后全库离线 3,141 项通过、0 项失败、7 项按条件跳过。复现了旧树错误，并从新树读回上一行的真实文件。[逐项机器证据](../reports/feng_coordinator_recovery_validation.json) |

上表中两个修复版本的作业都没有重新运行老师的六题。代码树标识固定的组合文件内容，分支提交号用于合并与追踪作者历史。

## 接入入口与所有权

展示 CLI 通过 `Sessions` 调用 `TeamEngine`。由框架绑定 session、run、角色和工具回执，四个角色均遵循 `Agent.step(task, context, services) -> AgentReply`。每个场景只创建一个群，在同一群按题目顺序逐项 `post`，每项使用新的 run ID。这样第二题可读取第一题已授权的指定版本及群内对话。[会话接口](../../src/evo_ma/integration/session.py) · [场景映射](../../src/evo_ma/integration/scenarios.py)

| 维护者 | 正式团队入口中的职责 |
| --- | --- |
| FENG | `ModelCoordinator`、公共契约、模型适配、角色注册桥接、状态与恢复、基础 CLI。输入输出、授权、重试或候选版本有偏差时由 FENG 跟进。 |
| B | Researcher、Reviewer、私有记忆、独立评测，以及最后的组合、测试和展示 CLI。新闻和基金研究岗位使用 `ResearcherAgentV4`。框架指定版本的 `task_kind=review` 进入 `ReviewerAgentV4`，普通 QA、事实核查或风险分析按场景角色回答。 |
| C | Coder、文件与执行工具、隔离及产物和受控 Git 发布。软件场景的开发岗位使用继承 C 的 `CoderAgent` 的 `TeamCoder`。新闻的编辑、基金的营销和软件的发布岗位按各自的角色指令运行。C 独立驱动的得分与整合入口的交付分别记录。 |

给用户显示老师的 actor ID，协议传递内部 slot。展示普通核查意见时注明任务身份；要让框架核验一份指定版本的交付物，可在 `post` 时使用 `--review`。独立评测器根据完整交付物和公开验收条件给出顶层及子任务结果。[注册与角色适配](../../src/evo_ma/integration/team.py) · [Coder 的工具契约](../../src/evo_ma/integration/coder.py)

## 在计算节点接手

以下命令在仓库根目录、已安装项目的 Python 3.11 环境中运行。`EVO_DATA_DIR` 指向当前账号可写的仓库外目录。离线彩排用新的 session 和 run ID，示例命名可在一份全新的运行目录中直接使用。

```bash
export EVO_DATA_DIR="$HOME/.local/share/evo_ma/b-handoff-rehearsal"
python -m evo_ma team create --session desk-check --profile equipment --mode offline
python -m evo_ma team post --session desk-check --run-id desk-check-1 \
  --goal '登记四张设备单并向需求方确认批次标签。' \
  --case fixtures/dev/team_equipment/round1.offline.json
python -m evo_ma team status --session desk-check
```

从 `pending_requests` 中读出本轮问题的 ID，替换 `REQUEST_ID`。以下是固定 fixture 的彩排答复。真实用户答复使用 `human`。中断后恢复原 run 时用 `resume`，重复 `post` 会触发任务 ID 或活动任务检查。

```bash
python -m evo_ma team reply --session desk-check --request-id REQUEST_ID \
  --answer 'Use the batch label workshop-17.' --provenance proxy-rehearsal
python -m evo_ma team resume --session desk-check
python -m evo_ma team post --session desk-check --run-id desk-check-2 \
  --goal '读取上一轮交付的登记表，统计实际借出和已取消的数量。' \
  --case fixtures/dev/team_equipment/round2.offline.json
python -m evo_ma team export --session desk-check
```

在第二轮导出结果的 `artifacts[].ref` 中取真实 `artifact_id` 和 `version`，替换下列两个参数。需求方应能读到 `desk-counts.json`，确认批次为 `workshop-17`，借出 lamp 1 件、meter 2 件，取消 1 件。这个彩排使用固定角色回复。[两轮输入和验收条件](../../fixtures/dev/team_equipment/assignments.json)

```bash
python -m evo_ma team artifact --session desk-check --artifact-id ARTIFACT_ID --version VERSION
```

现场运行在收到任务链接后按实际角色表建群，本组展示开始时发第一道题。在 Mid Test 软件场景，建群的命令如下。实际运行换用新 session、数据目录和对应角色文件。真实模式使用本项目的 DeepSeek 或 HKGAI 启动配置。

```bash
python -m evo_ma team create --session software-live --profile software \
  --roster ../Mid_Test.zip --mode live
```

对于无需网页搜索的任务，展示 CLI 可以调用下列 Python 接口。参数 `session_id` 和 `run_id` 由展示程序分配，`goal` 为收到的题面。将任务持久化后，恢复会沿用相同设置。老师的原 Mid Test 包含需要检索的任务，按原题验收时保留相应能力。[入口实现](../../src/evo_ma/integration/session_cli.py) · [CLI 的其他操作](../modules/FENG_TEAM_CLI.md)

```python
from evo_ma.config import load_settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.session import Sessions

def post_demo_goal(session_id, run_id, goal):
    settings = load_settings()
    sessions = Sessions(settings.data_dir, TeamEngine(settings))
    return sessions.post(session_id, goal, run_id=run_id, options={"web_search": False})
```

在单人对话中，`--private-agent` 指定唯一初始接收者。以下命令建立一段独立私聊，编号须与群聊区分。随后沿用上面的 `post`、`reply`、`resume` 和 `export`，都传这个私聊的 session。若接收者需要外部协作，界面先显示批准请求及可分享的具体内容。[私聊与受限分享](../modules/FENG_TEAM_CLI.md)

```bash
python -m evo_ma team create --session notes-dm --profile equipment \
  --private-agent coder --mode live
```

## 角色进程、代码执行、版本审查与发布

B 可在自己的计算作业内用已安装的 Python 3.11 运行 `scripts/integration/prepare_team_roles.py --repo "$PWD" --runtime-dir "$role_parent/runtime"`。`role_parent` 为该批次新建的节点临时目录。使用成功输出的绝对路径设置 `EVO_TEAM_ROLE_LAUNCHER`，保存生成的 `verification.json`，再启动 live 会话。准备与检查均可在展示开始前完成。可复制的完整命令见[计算节点部署步骤](../modules/FENG_TEAM_CLI.md#在-superpod-部署固定角色进程)。

| 接入项 | B 在展示与整合时使用的接口 |
| --- | --- |
| 固定角色进程 | 部署方把受信启动器的绝对可执行路径填入 `EVO_TEAM_ROLE_LAUNCHER`。控制器以内部槽位名作为唯一参数调用该程序。启动器在该槽位的环境内执行已安装包的 `python -I -m evo_ma.role_worker --team-role SLOT`。它通过标准输入输出收取一次有界角色步骤，模型请求由父进程使用项目凭据代理。run 固定启动器 SHA-256，恢复时检查同一版本。未配置时四个固定角色运行在控制进程中。实际隔离结论以该计算节点对启动器、挂载和权限的验证记录为准。[父进程适配](../../src/evo_ma/integration/role_process.py) · [worker 协议](../../src/evo_ma/integration/role_stdio.py) |
| 生成代码执行 | C 的受信部署提供已验证的后端对象，集成侧通过 `TeamEngine(settings, code_runner=runner)` 注入。网关要求 `isolation_verified is True`、非空 `verification_id` 及 `run_snapshot(request, files)`。Coder 可以对已获授权的指定版本请求 `code.run`、`code.test`，Reviewer 可请求 `code.test`。查回执中的版本、测试数量、退出码和验证 ID。普通 CLI 使用默认后端，独立工具测试与团队端到端执行分别计数。[产物与执行网关](../../src/evo_ma/integration/gateway.py) |
| 指定版本的审查 | 文件交付启用 `--review` 后，控制器只在同一 scope、相同的完整产物版本集合、先前正式审查覆盖本次验收条件时复用完成的审查。换版本、增加验收条件或首次提交新的产物集合时，检查新审查任务的 `inputs` 是否等于该次提交的引用。[审查回归案例](../../tests/integration/test_team_version_review.py) |
| 受控 Git 发布 | 部署方将 C 的 `GitPublisher`、允许的仓库、分支、基准提交 SHA、基准镜像、产物到目标文件的映射及提交说明绑定成 `GitReleaseTarget`，通过 `TeamEngine(settings, publication_target=target)` 注入。目标文件须是该基准提交已跟踪的常规文件。Coder 对已授权版本发出 `git.prepare` 后，界面显示目标、实际 diff 和文件摘要。真实用户核对该动作，以待批请求 ID 和 action hash 批准，再 `resume` 供 Coder 发出 `git.publish`。记录 `VERIFIED` 回执和提交 SHA。若结果为 `UNKNOWN`，由发布负责人核对目标分支。本轮验收禁用网络远端发布，使用临时本地裸仓库验证 commit、push 和目标引用。[发布绑定与核验](../../src/evo_ma/integration/publication.py) |

## 验收、恢复和定位

- **跨作业恢复。** 若启动器或挂载位于某一次作业的临时目录，只能在该部署仍可用时复现这个 run。跨作业继续同一任务需要能解析到同一受信部署和相同启动器摘要。长期环境配置应使用实际部署方提供的稳定路径。
- **任务是否完成。** `team status` 读取当前 run，`team export` 给出同群每一题的 `tasks`、`tool_receipts`、`artifacts`、`execution_time_s` 和 `grading`。先核对目标及确切版本，再由 B 的评测器验收。CLI 退出码 0 也用于正常等待人类。统计时区分失败、实际耗时到期和无法判定。
- **请求是否超时。** 核对 `runs/<run_id>/state.json` 中根任务的错误、`deadline_epoch`、`events`、子任务状态和工具回执。HKGAI 单次调用超时且还有时间、步数和本任务的一次恢复机会时，应有 `model_retry_scheduled` 及原因 `model_request_timeout` 的任务观察。第二次超时或整题到期可以合法结束。若满足恢复条件却提前终止，请附该任务 ID、事件 ID 和终止时间交回 FENG。
- **子任务未结束。** Coordinator 过早提交时应有 `coordinator_submit_deferred`。框架等待可继续的子任务或有效人类回复，邀请已拒时保留拒绝原因。有活动子任务却出现根任务成功交付，或恢复后重复执行原工具请求，可按同一 run 复核。缺研究简报、缺执行回执或无法打开交付物时，按事件找到第一处缺失，并保留工作角色及调用者。
- **分享和批准。** 群只导出本群可见消息，公开证据中只列记忆的形成与检索 ID。私聊跨角色分享要绑定具体输入版本、接收者和用途并取得批准。代理可代答普通澄清。受控动作须当事人核对待批动作后，以原请求 ID 及其 action hash 批准。展示端使用作用域过滤后的接口，勿向其他群展示原始状态或私有记忆。
- **规划经验。** 自拟开发案例可以给 `Sessions.post` 传 `options={"learn_memory": True}`。Coordinator 可在同一步最终提交时提炼带可见反馈事件的经验。控制器等到整次交付成功再写入该角色、该 scope 的记忆。用 `learn_memory=False` 冻结本题写入，后续任务仍可检索之前的经验。评测时保留学到的 memory ID、后续动作和原始证据。省略该选项时沿用已有澄清记录方式。
- **隔离和发布的历史证据。** 在 `5902d4fe` 中，四个固定角色在控制进程内执行。该版本默认团队工具目录未注入已验证的代码执行后端，也未开放对外 Git 发布。独立浏览器对 HTML 的检查有独立回执。展示时注明每份证据对应的版本、工具及实际运行环境。[C 的平台证据](../reports/CODER_DELIVERY_REPORT.md)

六题的交付分数和故障归属分别记录。归因时从结果逆向查看首次缺少的交付物、对应角色、最近一次模型或工具回执、Coordinator 接到的观察、剩余预算和随后动作。模型调用超时记录哪次传输超时；确认有时间、步数、恢复机会而调度器提前把根任务置为终态，才记为 FENG 恢复缺陷。上游未交简报要核对下游实际依赖和重派记录。角色请求文件导出则核对其参数、工作区权限和网关回执。无法区分执行角色、外部服务与调度原因的情况，记录为“归属待定”，保留 run ID 与关键事件。

若要复现 FENG 已定位的边界行为，在同一集成版本的 CPU 计算环境运行下列离线测试。六题现场结果另存该次源码版本、session/run ID、耗时、实际产物和独立判定。项目维护者可查权威状态；对外反馈只需对应的错误、时间和已脱敏的事件 ID。

```bash
python -m pytest -q tests/integration/test_coordinator_timeout.py \
  tests/integration/test_coordinator_finalization.py \
  tests/integration/test_context_replay_compatibility.py \
  tests/integration/test_sessions.py tests/integration/test_team_gateway.py \
  tests/integration/test_private_team_sessions.py tests/integration/test_team_version_review.py \
  tests/integration/test_role_process.py tests/integration/test_role_stdio.py \
  tests/integration/test_planning_memory.py
```
