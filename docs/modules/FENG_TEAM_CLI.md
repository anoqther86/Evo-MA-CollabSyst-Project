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

`--mode live` 在群创建时选择真实模型传输，运行时从项目专用环境读取模型配置。`--case` 只用于离线验收脚本。session 一经创建，成员和模式保持固定。各场景身份与底层协作接口的对应关系如下。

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
