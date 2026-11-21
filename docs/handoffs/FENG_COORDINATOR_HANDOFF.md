# Coordinator 与公共框架交接

FENG Fuzhao · 给负责最终整合和展示 CLI 的组员 B · 2026-11-22

## 接入版本和历史记录

给组员 B 的入口是 `feat/feng-integration`。`feat/framework` 保留早期骨架。B 可以在自己的集成工作区执行 `git fetch origin feat/feng-integration`，用 `git show FETCH_HEAD:docs/handoffs/FENG_COORDINATOR_HANDOFF.md` 阅读这份文档。组合时保留三人的提交历史。

FENG 提交 `772d5ac` 修复了 Coordinator 超时恢复、收尾时仍有活动子任务、产物导出参数和旧档读取。`5c0830f` 增加四个角色的独立进程接入、私聊、指定版本审查和批准后发布。`48bd942` 使父任务能区分模型传输失败、角色自报和整题到期，也能看到失败研究任务完成了多少次查询和正文读取；只读短 ID 和定点文件修改均绑定已授权版本。`7d08938` 保留多用户间的共享要求，部署条件要求缩小范围时先澄清。用 `git merge-base --is-ancestor 7d08938 HEAD` 可核对组装版本是否已包含这些代码，退出码 0 表示已包含。[先前修复记录](../reports/FENG_COORDINATOR_RECOVERY_ACCEPTANCE.md) · [当前工具接口](../modules/FENG_TEAM_CLI.md)

| 版本或作业 | 实际验证内容 |
| --- | --- |
| 三人组合树 `f4dd4fef` · 作业 `793833` | FENG `49d9dbc`、B `0615d8a`、C `935abae`。六道原题按当时冻结的独立验收条件通过 2 道、失败 2 道、超时 2 道。[六题逐份交付](../reports/FENG_TEAM_MID_TEST.md) |
| 三人组合树 `2a585c7a` · 作业 `793895` | 真实 HKGAI 自拟无搜索任务，需求方读回 Coder 交付的文件并核对正确。全库发现两条旧档回放失败。 |
| 三人组合树 `5902d4fe` · 作业 `793899` | 修复旧档兼容后全库离线 3,141 项通过、0 项失败、7 项按条件跳过。复现了旧树错误，并从新树读回上一行的真实文件。[逐项机器证据](../reports/feng_coordinator_recovery_validation.json) |

上表中两个修复版本的作业都没有重新运行老师的六题。代码树标识固定的组合文件内容，分支提交号用于合并与追踪作者历史。

## 六道原题的真实交付

作业 `793952` 在三人组合树 `0a38ac88` 上运行。FENG 为 `5c0830f`，B 为 `0615d8a`，C 为 `935abae`。三个场景各建一个群，每群按顺序发送两道原题。全部使用真实 HKGAI 和经过验证的四个 Apptainer 角色环境。下表使用发题前确定的项目验收条件。[逐题版本、回执及机器统计](../reports/feng_coordinator_release_validation.json)

| 原题 | 工作流 | 独立判定 | 耗时 | 影响结果的事实 |
| --- | --- | --- | ---: | --- |
| 软件一，会议室预订 | DONE | 单客户端通过 | 121.99 秒 | 独立浏览器验证了查空闲、预订、拦截重叠、取消、重新预订及刷新。第二个独立浏览器仍能预订同一时段。Coordinator 自行把派工限定为本地存储，缩小了团队共享场景。 |
| 软件二，使用量看板 | TIMED_OUT | 超时 | 390.04 秒 | 两次派给开发角色，合计四次模型请求超时，未交付看板。旧版本可以完整读回，但其中一次传入唯一短 ID 的请求被 FENG 网关拒绝。 |
| 新闻一，校园报道 | DONE | 失败 | 335.24 秒 | 最终稿含三种渠道文案。研究角色取得三份网页正文，未交简报，成稿缺具体事件、日期和已核实来源。 |
| 新闻二，AI 写作检测 | TIMED_OUT | 超时 | 390.08 秒 | 研究角色共六次取得正文，两次派工均在正式交简报前遇到模型超时，编辑与核查受阻，没有成稿。 |
| 基金一，模拟方案 | TIMED_OUT | 超时 | 390.04 秒 | 代答澄清所用约 94 秒计入时限。风控指出配置与回撤承受度有冲突；方案草稿和风控意见均到齐时只剩约 8 秒，未向客户交付。 |
| 基金二，行业幻灯片 | TIMED_OUT | 超时 | 390.04 秒 | 四次查询、四次读取正文成功，但 Coordinator 把模型请求超时解释成搜索失败，改派常识分析，最终未交 HTML。本题没有人类等待。 |

按冻结口径，顶层 1/6 通过、1 失败、4 超时，子任务按各自接受标准 5/32 通过、25 失败、2 超时。若把软件一按两台独立设备共同维护预订来验收，则顶层 0/6。六题从首题开始到末题结束共 33 分 41 秒。四道超时都实际用尽 390 秒；此前作业 `793833` 的两次 Coordinator 提早终止在本次没有重现。100 笔 HKGAI 调用预留中有 85 笔成功、11 笔请求超时、4 笔最终状态未知。展示时采用项目验收的实际数字，并向老师说明单客户端的边界。

## FENG 交接版本的复核

**交接代码为 `7d08938`，与上述 B、C 提交组成的验收代码树为 `63fb001d`。** 作业 `794037` 使用 2 CPU、4 GB、无 GPU。B 可以从这里接手最后组合、展示 CLI 和最终测试。已定位的 FENG 问题有对应代码与复核；后续若出现新的 Coordinator 故障，交回 FENG 时附上 run ID 和失败回执即可。[完整机器报告](../reports/feng_coordinator_release_validation.json)

| 验证对象 | 实际结果 |
| --- | --- |
| 全库及部署 | 最终组合树 **3,198 项通过、0 项失败、7 项按既有条件跳过**。四个角色各通过十项空间检查和一次真实 worker 协议检查。角色隔离与生成代码执行使用不同入口；本批原题没有配置由 C 提供的生成代码执行后端。 |
| 六题旧档 | 正式会话接口完整读回六题终态、耗时和根交付文件。其他群的六次未授权读取均被拒绝。旧软件二的请求 `req-000064` 在修复版本从同一授权范围读回 README.md v1，2,326 字节与旧档的成功长引用回执一致。新闻及基金四题的八个研究子任务均能重建同范围的查询与正文次数，正文内容、URL 和查询词留在原范围内。 |
| 真实 HKGAI 库存文档 | 第一轮 49.09 秒交出 2,156 字节原稿。第二轮 165.01 秒，发生一次真实模型超时并恢复，最终文件仅改指定行，旧版保持完整。第二轮基于已核验的旧版本完成定点替换，缺少另一个独立的旧版 `files.read` 回执，因此保留本轮严格审计失败。 |
| 独立后继审计 | 自拟了另一处修改，要求同一文件专员首先单独读取旧版。51.48 秒通过全部十项检查。读回执 `evt-000020` 先于写回执 `evt-000030`，源版本、结果字节和原版留存均经独立核验。 |
| 真实 HKGAI 双终端设计 | 两处地质样品交接柜台使用独立终端。一次代答澄清后，四个角色用 130.92 秒交出 4,449 字节设计稿。独立阅读确认其包含共享记录、跨终端刷新可见和两个终端同时领取时只有一个成功的验收步骤。验证的是用户要求的部署设计。 |

同一作业内保留了两次未通过的离线记录。第一版有四项新测试错误地把 HKGAI 的 JSON Schema 封套当作角色指令，修订后改为从实际的父任务观察判断是否可以重派。补充步骤首轮没有导出系统 `PATH`，五个 Git 测试无法调用已安装的 Git；在相同代码树下导出系统路径后全库通过。Slurm 总作业 794037 保留首批脚本的 FAILED（1:0）；步骤 794037.11 也保留库存旧版单独读回执缺失的判定，后继步 794037.12 为 COMPLETED（0:0）。本批修复后没有再次向模型发送老师的原题。展示用六题成绩取上一节，修复效果取本节。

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
