# 场景团队 CLI 与连续任务

署名 FENG Fuzhao。本文说明第二阶段的 `evo_ma team` 命令。一个 session 保存四个场景成员及其不可变身份，每项顶层任务有自己的 run ID、计时、任务树与产物记录。已有 A0–A6 的 `chat`、`run` 和 `agent-test` 仍可运行原有开发案例。

## 用自拟任务创建与继续一个群

在安装了项目的 Python 环境中，从仓库根目录执行。SuperPOD 的项目运行使用获准的 CPU 批处理节点。以下使用离线设备服务台，名称和 ID 为示例，每次新彩排应取不同名称。

```bash
python -m evo_ma team create --session desk-demo --profile equipment --mode offline
python -m evo_ma team post --session desk-demo --run-id desk-intake \
  --goal '登记一批设备借还事件，先确认批次标签。' \
  --case fixtures/dev/team_equipment/round1.offline.json --provenance proxy-rehearsal
python -m evo_ma team status --session desk-demo
```

`pending_requests` 含实际问题、请求 ID 和提问成员。用输出中的 ID 替换下面的 `REQUEST_ID`。固定离线 fixture 的批次标签是 `workshop-17`，可用下面的对应答复进行协议复演。代理彩排回复应显式指定 `--provenance proxy-rehearsal`，真实用户亲自回复时使用 `human`。回复先写入 inbox，再由 `resume` 校验和消费。阅读固定样例输入和依据见 [设备服务台开发案例](../../fixtures/dev/team_equipment/assignments.json)。

```bash
python -m evo_ma team reply --session desk-demo --request-id REQUEST_ID \
  --answer 'Use the batch label workshop-17.' --provenance proxy-rehearsal
python -m evo_ma team resume --session desk-demo
python -m evo_ma team post --session desk-demo --run-id desk-counts \
  --goal '用上次交付的登记表计算已借出和已取消数量。' \
  --case fixtures/dev/team_equipment/round2.offline.json --provenance proxy-rehearsal
python -m evo_ma team export --session desk-demo
```

群聊出口包含实际 actor ID、公开消息及来源、两轮任务状态与耗时、可见产物引用。命令退出码沿用原 CLI，`WAITING_HUMAN` 是正常暂停。产物引用中的 ID 和版本可用于读取具体内容：

```bash
python -m evo_ma team artifact --session desk-demo --artifact-id ARTIFACT_ID --version 1
```

Each displayed file has its original project path, a versioned `download_name`, and an exact
`target_selector` for requesting edits. The download name includes the artifact version, a short
content hash and a short identifier of its source artifact. Two independent authors can both produce
a v1. The original path and full immutable reference remain authoritative for the group.

```bash
python -m evo_ma team artifact --session desk-demo --artifact-id ARTIFACT_ID --version 1 --download-dir downloads
python -m evo_ma team export --session desk-demo --delivery-id DELIVERY_ID --download-dir downloads
```

Use the first command to save an individual version with its displayed download name. For runnable
projects, the second command saves the whole delivery as a ZIP with the commissioned paths inside,
so imports and relative HTML links continue to work. The returned status identifies the signature
state. Use `--target-ref` with the displayed selector or download name when requesting a revision.

读取时再次校验该群已完成顶层任务的交付引用、来源 run、版本和内容摘要，输出 `ref` 和 `files`。相同 session 的新任务自动接收之前各轮已交付的引用和群内可见的对话；其他群与私聊的内容保持各自可见范围。恢复同一次任务使用 `resume`，向同一群分配新任务使用 `post`。分配和回复可分别从 `--goal-file`、`--answer-file` 读取，也可重复使用 `--accept` 指定公开验收条件，使用 `--review` 请求框架安排版本审查。

## Final-test supplied-materials mode

Create a newsroom team with `--source-mode local_only` and either `--mode live` (the configured model) or `--mode offline` (fixed actions). The source policy persists through replies, resumes and subsequent posts in that session. Existing sessions default to `web`. Use the trusted HKGAI startup settings for live course runs.

```bash
python -m evo_ma team create --session arts --profile newsroom --mode live \
  --source-mode local_only --roster fixtures/dev/team_roleb_final/01_role_initialization.md
python -m evo_ma team post --session arts --run-id notice-1 --author researcher --review \
  --goal 'Write a sourced reader notice with the venue, film start time and step-free entry contact.' \
  --accept 'Give all three details and attribute them to the desk notices.' \
  --material fixtures/dev/team_roleb_final/programme-bulletin.md \
  --material fixtures/dev/team_roleb_final/access-notice.md
```

The current assignment and the UTF-8 attachments are the research inputs. Repeat `--material` for additional files with distinct names. The dispatcher records the exact source bytes and hands the original goal, acceptance criteria, source receipts and versioned report to the formal Reviewer. Explicit author selection requires a profile with a specialist Researcher. Omitting `--author` keeps normal Coordinator dispatch.

For an editor-supplied revision, post the same goal, criteria and materials in the **same session**, replace `--author researcher --review` with `--report path/to/edited.md --source-run notice-1`, and choose a new run ID. This lets the Reviewer independently check the new file while retaining the original citations. Read the review task's `formal_review.verdict`, `reviewed_artifacts` and `issues` in `team status` or `team export`. For an external file, a completed review can return `changes_requested`. Only `pass` accepts the candidate.

## 由一个角色接收并执行私有任务

要让指定成员接任务、使用工具、交付文件，创建下述独立 session。若群任务正在运行，只需在另一个窗口向某位成员提问，使用后文的 `team private`，并传入原群 session ID。

私聊和群聊都通过 `team` 的同一套持久化入口运行。在创建会话时用 `--private-agent` 指定唯一接收者。成员参数可选 `coordinator`、`researcher`、`coder`、`reviewer`。B 的展示 CLI 可以调用 `Sessions.create(build_scenario(session_id), "live", private_agent="coder")`，再调用 `Sessions.post`。

```bash
python -m evo_ma team create --session inventory-dm --mode live --private-agent coder
python -m evo_ma team post --session inventory-dm --goal '给我的设备登记表建议三个字段。'
python -m evo_ma team post --session inventory-dm --goal '把刚才的字段名翻译成英文。'
python -m evo_ma team export --session inventory-dm
```

只有该次私聊继承它的消息、记忆和交付物。跨角色委派会先暂停。用 `team status` 核对接收者、具体子目标、选定文件版本和动作摘要后，由人用 `team reply --decision approve --action-hash ...` 或 `--decision deny` 回复，再执行 `team resume`。获批的子任务只接收授权内容，公开群和其他私聊仍各用各自的记录。离线私聊样例的 `scripts` 应以所选角色为根。私聊中若需他人审查，通过受授权的委派发出请求。

单题可加 `--no-web-search` 禁用查询与网页抓取。展示时可同时使用 `--frozen-memory` 读取本角色此前的经验并冻结新写入。自拟学习案例可改用 `--learn-memory`，让 Coordinator 在最终提交时提炼有可见事件支持的经验。每个选项只影响本题，恢复时从原状态读取。

## 离线分配的脚本格式

离线群每次 `team post` 都需要通过 `--case` 指定 UTF-8 JSON 文件。一次由协调者直接给出固定答复的最小文件如下。

```json
{
  "scripts": {
    "coordinator": [
      {
        "kind": "submit",
        "payload": {
          "result_type": "answer",
          "summary": "设备登记说明已收到。",
          "artifact_refs": [],
          "evidence_event_ids": []
        }
      }
    ]
  }
}
```

`scripts` 使用内部槽位名。除了 `coordinator`，计划分配或委派到的每个槽位都要提供脚本。启用审查时也需提供 `reviewer` 脚本。每个槽位可填写非空动作数组，或填写 `{"replies": [...], "offer_reply": ...}`。后者允许指定受邀时返回的 `accept` 或 `decline` 动作，也可按顺序给出一组邀请答复。省略 `offer_reply` 时默认接受。开发案例展示了如何用 `$INPUTS`、`$FIRST_INPUT` 和 `$OBSERVATION_ARTIFACTS` 引用执行时取得的产物。[第二轮离线脚本](../../fixtures/dev/team_equipment/round2.offline.json)

可选顶层字段包括 `acceptance`（非空字符串组成的数组）、`review`（布尔值）、`budget`（正整数 `max_steps`、`max_tasks`、`max_depth`、`max_revisions`，以及正数秒数 `timeout_s`）。单角色 `agent-test` 使用的 `model_responses` 会被 `team post` 拒绝。缺少文件、缺少所需脚本或配置字段不受支持时，命令返回错误码 2，保留该群原状态。修正文件后可沿用相同的 run ID 重试。执行阶段仍会检查动作的具体参数、可见范围和产物引用，脚本动作耗尽等情况会留下实际失败记录。

## 场景配置

`--profile equipment` 提供自拟四人团队。对于老师指定的场景，分别选择 `software`、`newsroom`、`fund`，用 `--roster` 指向原压缩包，或对应的 `01_role_initialization.md`。每个场景均新建一个 session。程序只导入匹配的成员身份及原始角色指令，并记录源文件 SHA256。任务内容由人向已创建的群逐题发送。

```bash
python -m evo_ma team create --session software-example --profile software \
  --roster /home/ffengad/projects/NLP_Project/Mid_Test.zip --mode offline
```

`--mode live` 在群创建时选择真实模型传输，运行时从项目专用环境读取模型配置。`--case` 只用于离线验收脚本。B 的展示 CLI 可通过 `Sessions.post(..., options={"web_search": False})` 发送不需联网搜索的任务。该设置按任务保存，恢复后仍然生效；真实 HKGAI 调用照常运行。session 一经创建，成员和模式保持固定。各场景身份与底层协作接口的对应关系如下。

|场景|协调槽位|研究槽位|编码槽位|审查槽位|
|---|---|---|---|---|
|equipment|`desk_lead`|`records_analyst`，按内部记录分析角色指令工作|`builder`|`auditor`|
|software|`lead`|`release`，按发布角色指令工作|`dev`|`qa`|
|newsroom|`chief_editor`|`reporter`|`editor`，按编辑角色指令工作|`fact_checker`|
|fund|`fund_manager`|`research`|`marketing`，按客户沟通角色指令工作|`risk`|

实现自己的场景时，将可信 JSON 传给 `team create --profile-file profile.json`。外层对象包含 `profile` 和长度为四的 `actors`，每个成员声明唯一 `actor_id`、`slot`、`name`、`instructions`。四个 `slot` 分别为 `coordinator`、`researcher`、`coder`、`reviewer`。默认采用对应角色实现；研究或编码槽位可以显式指定 `"implementation": "persona"` 以对应其他职业职责。启动配置决定可用实现和能力，任务文本只提供工作要求。

团队 CLI 的 `live` 模式默认不限制累计模型调用次数。各角色和群共用调用账本，失败和重试也会记入。首次继续使用原 30 次账本时，程序会在同一次写入中更新限额并保留原记录，无需修改 `.env`。模型账户的实际可用额度由供应商管理。

## 四角色软件验收演练

博物馆照片领取题包含教师格式的角色文件、任务、柜台政策和待审 Python 文件。创建团队时可以用 `--researcher-implementation researcher` 让研究槽位使用专业 Researcher。发布代码用 `team post --require-reviewed-code` 要求正式放行和通过独立测试的完整交付版本。每次 `post` 可用 `--timeout-seconds 600` 为整项作业设置十分钟期限，返工、复审和等待时间也计入。

在配备本项目 Python 镜像和 Apptainer 的 WSL 主机上，从仓库根目录启动执行服务。把 `EVO_IMAGE` 设为已安装镜像的绝对路径。在同一 WSL 用户下，分别给 Coder 和 Reviewer 配置可信测试目录。Reviewer 会执行两组测试。

```bash
export EVO_RUN_DIR=$(mktemp -d)
export EVO_CODE_RUNNER_SOCKET="$EVO_RUN_DIR/runner.sock"
PYTHONPATH=src python3 -m evo_ma.integration.code_runner serve \
  --socket "$EVO_CODE_RUNNER_SOCKET" --image "$EVO_IMAGE" \
  --public-tests fixtures/dev/team_four_release/public \
  --review-tests fixtures/dev/team_four_release/review
```

服务显示 `Verified code runner ready` 后，在终端或团队 CLI 所在容器中设置相同的连接。若 CLI 也在 Apptainer 中运行，把该私有目录只读挂载为 `/run/evo-runner`，并在 CLI 环境设置 `EVO_CODE_RUNNER_SOCKET=/run/evo-runner/runner.sock`。每次执行都从指定版本重新装载文件，启动独立的断网 Python 环境，生成包含文件摘要、测试套件摘要和实际结果的回执。

如果首次验收要求先保留原稿，把整个团队的交付要求写在 `--accept`，把每个版本都应满足的程序行为写在 `--code-accept`。这让 Reviewer 可以检查原稿、指出行为错误，随后用相同的程序标准验收修订稿。对于同一份发布作业，已通过正式审阅的研究交接报告会连同版本记录送进同组 Coder 的工作上下文。

```bash
python scripts/integration/four_release.py --mode offline --session museum-off \
  --data-dir /evidence/offline-state --output /evidence/offline
python scripts/integration/four_release.py --mode live --session museum-live \
  --data-dir /evidence/live-state --output /evidence/live
```

离线演练固定角色动作，代码、测试和版本复核实际执行。实测通过标准 `team create`、`team post --review` 发题，使用已配置的 HKGAI 课程账号。每次演练使用新 session 和输出目录。`result.json` 保存发题至返回的墙钟耗时、按角色统计的调用、实际返工意见和两个版本的测试回执，`trace.json` 保存团队 CLI 的公开交付记录。

## 第二个窗口与指定成员私聊

在另一个终端使用相同的 `EVO_DATA_DIR` 和 session。软件组的 `--agent` 可填课堂角色 `lead`、`dev`、`qa`、`release`，也可填对应的 `coordinator`、`coder`、`reviewer`、`researcher`。其他场景使用各自名单中的角色 ID。

```sh
python -m evo_ma team private --session demo --agent qa --thread statistics --message "How does a median differ from a mean?"
python -m evo_ma team private --session demo --agent qa --thread statistics --message "Give me an example with five values."
python -m evo_ma team private --session demo --agent dev --thread progress --include-status --message "What is the state of your assigned work?"
```

同一 session、成员与 `--thread` 共享该私聊的问答历史。省略 `--thread` 时使用 `main`。答复沿用该成员的课堂身份与职责，采用普通问答模式。实时模式使用当前配置的课程模型和共用的调用账本，离线模式返回带标记的演练确认。私聊单独存储，不占用组任务的写锁，也不会把提问或回答写入组内任务、产物或导出记录。`--include-status` 仅额外提供当前组任务的 run ID、状态，以及所问成员本人在其中的公开任务 ID、类型和状态。要补充组内任务指令，使用 `team update`。

## 接入受控的 Git 发布

部署者可以在构造 `TeamEngine(settings, publication_target=target)` 时提供 `evo_ma.integration.publication.GitReleaseTarget`。它接收 C 的 `GitPublisher` 实例、无凭据的仓库地址、分支、完整基线 SHA、持有该提交的本地 Git 镜像、从产物文件名到指定目标文件的映射，以及固定提交说明。提交身份由部署者在 `GitPublisher` 初始化时配置。发布暂存目录应由控制进程独占，位于角色工作区之外。

只在配置该目标的 live 会话中，Coder 才能通过 `git.prepare` 提交它已获授权的产物版本列表。控制器暂停，供人核对仓库、分支、文件、完整 diff、作者、基线和动作摘要。人通过 `team reply` 批准该摘要并执行 `resume` 后，Coder 可以用 `git.publish` 执行这一个发布。成功回执中的 `commit_sha` 必须与远端分支核验一致。结果为 `UNKNOWN` 时由部署者核查远端和暂存记录，同一仓库、分支及基线的再发布受到持久锁定。当前 C 的 diff 生成支持修改基线中已有的常规文件，因此新增文件会在审批前返回工具错误。

## 在 SuperPOD 部署固定角色进程

在获准的 Linux CPU 作业内，使用自己冻结的项目 checkout、已安装依赖的 Python 3.11 环境，以及节点本地临时目录。以下 Bash 命令在仓库根目录执行；若项目解释器位于别处，修改 `project_python`。节点须支持 Apptainer 的用户、挂载、PID 和无外部网络命名空间。工具从 PATH 或 SuperPOD 安装位置找到 Apptainer，也可用 `--apptainer` 指定其绝对路径。

```bash
set -eu
project_python="$PWD/.venv/bin/python"
role_parent=$(mktemp -d "${SLURM_TMPDIR:-/tmp}/evo-ma-roles.XXXXXXXX")
role_launcher=$("$project_python" -IB scripts/integration/prepare_team_roles.py \
  --repo "$PWD" --runtime-dir "$role_parent/runtime")
export EVO_TEAM_ROLE_LAUNCHER="$role_launcher"
"$project_python" -m json.tool "$role_parent/runtime/verification.json"
```

`--runtime-dir` 应为尚未创建的目录，且位于仓库外。部署工具为四个角色分别创建可写工作区，以只读方式挂载项目的 `src/`、Python 运行时和依赖。每个角色在容器内核对私有哨兵、其他角色和控制器哨兵的不可见性、环境变量、隔离命名空间、网络接口与只读挂载，再通过真实启动器收取一次合成邀请。凭据检查使用人工生成的标记值，探针不访问外部模型服务。所有检查成功才输出启动器的绝对路径；按角色的证据保存在 `verification.json`。失败时查看该目录中对应角色的 `probe-*.stderr`。[部署入口](../../scripts/integration/prepare_team_roles.py) · [容器内检查](../../scripts/integration/check_role_space.py)

在同一作业内，用该配置运行后续 `team create --mode live`、`team post`、`team resume`。为可复核性，保留部署报告、checkout 的提交号以及每次 run 的启动器摘要。批次临时目录随作业结束可能被清理；恢复原 run 需要同一受信部署。固定角色的进程隔离和 C 的生成代码执行是两个独立入口，后者的证据应包含所执行文件的版本和实际测试回执。

固定进程继承当前会话的来源设置。普通角色动作每步最多调用一次模型；专业 Researcher 的工作步骤和 Reviewer 的正式审阅可在同一步内完成草稿修正和独立核验，由控制端逐次计量并共享该步时限，每步最多六次。可用工具仍按当前成员授权。

## 保存与审阅

### 演示途中补充要求或回答提问

运行中的组任务可以从第二个终端接收新要求。先用 `team status` 找到正确的 run ID。追加要求会进入这次作业的输入记录，调度器在下一次可控步骤将它交给同组成员。已经开始的模型请求仍计入用量。旧标准下的验收记录保留作追溯，当前版本需要按新要求重新验收。

```bash
python -m evo_ma team update --session demo --run-id release-1 \
  --update-id footer-1 --message "Add the dispatch desk email to the notice."
python -m evo_ma team status --session demo
python -m evo_ma team reply --session demo --request-id REQUEST_ID \
  --answer "The dispatch label is BLUE-17."
python -m evo_ma team resume --session demo
```

如果 `post` 已因等候答复返回，使用 `resume` 继续同一次作业。相同更新 ID 可用于重试。缺少关键材料时，成员可直接请求澄清。交互式发布也可在 Coordinator 多次重复失败派单后向用户索取一次提示，`--on-stall stop` 可用于无人值守的失败对照。任务的总时间和执行预算继续生效。

在 `EVO_DATA_DIR/sessions/<session_id>/session.json` 中保存成员、模式和任务登记。每个 run 的权威记录保存在 `runs/<run_id>/state.json`。展示与导出时从这些状态重建公开记录，跨轮输入遵循 session 的 group scope 和原交付授权。单次分配会先登记再启动；进程在两步之间中断时，可以用同一 session 的 `resume` 继续。用 `--data-dir` 指定仓库外的独立运行目录。

`grading` 表示评测状态。彩排的正确性需对照真正读到的产物、用户答复和独立检查记录。导出的 `memory_events` 标识本群角色在哪个步骤形成或检索到哪些经验 ID，`tool_receipts` 给出同群实际工具回执的事件 ID、状态与已打开的产物引用。来源 run 和版本见 `imported_artifacts`。这些元数据可以回溯至原始状态，不包含私有记忆正文或文件内容。新一轮能读到群聊历史只证明会话延续；判断经验是否改变后续行为还需核对具体动作。

### 文件读取和局部修改

在群聊或私聊中，`files.read` 的 `artifact_ref`（别名 `ref`）优先传本任务获授的完整引用，包含 `artifact_id`、`version`、`sha256` 和 `media_type`。如果角色只给出一个 ID，网关仅在本任务已获授的引用中匹配。恰好一个版本时可读；同 ID 有多个版本时返回 `VERSION_CONFLICT`，需要从任务输入选择具体版本。未获授的 ID 返回 `PERMISSION_DENIED`。指定 `path` 时还须与引用的文件名相符。

局部更新现有工作区文件时，先读取当前版本，再将读取回执的哈希原样填入 `expected_hash`。例如把 `notes.md` 中唯一的标题改名，可以发送以下工具参数。

```json
{"path":"notes.md","mode":"update","expected_hash":"<本次读取回执中的 sha256>","edit":{"old":"## Draft","new":"## Findings"}}
```

从已获授的交付物派生新文件时，使用 `mode: "create"`、新的 `path`、完整 `base_ref` 和 `edit`。网关读取指定版本的授权内容，将修改写入调用方的工作区；交付新文件还需通过 `artifacts.export` 取得新引用。两种模式都要求 `old` 是非空、在原文中恰好出现一次的字面文本，`new` 可以为空。一次调用可选择 `content` 或 `edit`；哈希冲突时应先重新读取并核对版本。

### 从失败回执判断已完成的工作

查看父任务的 child observation 及子任务的 `failure_context`。当 `source=model_transport`、`provider=hkgai`、`cause=timeout` 时，控制器已把该步真实模型传输的失败与执行 ID 对齐。`source=role_report` 记录角色回报的错误；`role_step_deadline` 表示单步执行租期用尽；`run_deadline` 表示整题绝对时限已到。旧档可能没有该字段，此时要同时核对原始角色、模型用量、时间和终态回执，保留无法确定的归因。

同一会话范围内的直接子任务以 `FAILED` 或 `TIMED_OUT` 结束后，如果存在成功回执，父任务可收到 `child_search_activity`。其中 `completed_queries` 统计完成的 `search.query` 调用；`reads_with_body` 统计实际读到非空正文的 `search.fetch`，重复读取同一网址也按调用次数计。控制器逐一核对任务、scope、请求和回执。计数随 `formal_delivery: false` 传给父任务；其中没有网页内容、URL、源 ID 或私聊消息。认定事实得到核查或正文已交给编辑，还需查到具体交付物、可见引用及其来源。下游的 `DEPENDENCY_FAILED` 应追溯到第一个未完成的前置任务。
