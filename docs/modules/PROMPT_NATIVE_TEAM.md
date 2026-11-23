# Run an instructor-defined team

## Rehearsal results for this branch

The five-scenario rehearsal used two fresh groups per scenario on DeepSeek V4 Pro. One group delegated routine decisions and the other used scripted English requester feedback. Each group attempted two tasks within a shared 13-minute budget. The requester signed 9 of 20 tasks. Nine tasks in the intervention groups produced a file the requester could name for revision. All nine authors returned the requested text in a new version, and four revised files completed independent review and signature.

Date and intent checks still need attention in a demonstration. In the museum exercise, the reviewer held a correct flyby date that followed from a dated announcement saying the encounter was one day earlier. In the print-shop exercise, a notice repeated the customer's “tomorrow” after the speaking date had changed. Check the date and speaker in the file being signed.

## Team Chat on Windows

1. Double-click **TeamChat.cmd** at the top of this checkout. If a terminal is already open in that directory, enter `.\TeamChat.cmd`.
2. Choose **New team from a teacher packet** and paste the Windows path to the ZIP, extracted folder, role file, or numbered task file. The console finds the four teacher prompts and orders the tasks. For a packet with several scenarios, choose one from the list. The original files can stay in Downloads.
3. Choose **Ask me when a decision matters** or **Team decides routine details; I sign deliveries**. This determines when the team checks choices with you.
4. At **Web search**, press Enter or choose **1** to allow members to look up public sources when needed. Choose **2** for an assignment or exam session that must run without web search. The welcome screen and `/status` show the setting. Reopening a group retains its original setting.
5. Enter `/start` to issue the first task and start the 13-minute group clock. The team shares the remaining working time equally across the remaining announced tasks when each new task starts. A two-task group initially has 6:30 for Task 1; finishing early leaves more time for Task 2. Use `/status` to see both clocks. A team can build an application, solve a problem, or make a decision from the task text alone. If you have separate reference files, add them before starting with `/attach PATH`, for example `/attach "E:\Course Materials\floor log.txt"`. Each attachment may contain up to 64 KiB of UTF-8 text.
6. You can keep chatting while the team works. When it asks a question, the message appears in the room. When it offers a delivery, the room downloads the offered versions and shows their names and local folder.

| What you want to do | What to enter in the room |
| --- | --- |
| Ask the team a question | Type the question, e.g. `Which records are you using?` |
| Give a new instruction | `/update Include the relocation date in the public notice.` |
| Take time to write feedback | Enter `/update` on its own. When the room confirms the work clock is paused, type as many lines as needed. `/send` submits them together. `/cancel` discards them and restores the prior work state. `/status` and `/files` are available while you write. |
| Base an instruction on a particular version | Enter `/files` for the current task, then `/update #2` to select the immutable version displayed on row 2 and pause to write. You can also enter `/update #2 Change the closing time to 18:00.` to send immediately. A planned file becomes selectable once it has a returned version. |
| Respond to the team's question | `/answer Use the main entrance.` or `/explain What changes between the two options?` |
| Talk to one member | `/members` lists the IDs. `/dm MEMBER_ID` opens a separate window. Type `/close` **inside that window** to close it. `/change` there lets you explicitly share an amendment with the task. |
| See task progress | `/status` shows the current task, time and who is expected to act. `/debug` asks for work-order and event detail. |
| Disable web lookup for one task in a web-enabled group | Enter `/start --no-web-search` instead of `/start`. The next task starts with its own instructions and the group's usual permission. |
| See what has been produced | The Leader announces the required filenames when it issues or changes the plan. `/files` lists the required products first, then other work and earlier versions. Each downloaded version has a link to its exact containing folder. Ctrl+click the path in Windows Terminal or enter `/open 2` for row 2. `/files 1` selects Task 1. `/staged 1` retrieves all returned versions for that task. |
| Recover from an attempt to open an unwritten file | The member gets a chance to choose a valid input, write the file, submit content, or ask for missing evidence. For an older group stopped at this error, use `/resume` while time remains. Use `/debug` to see which member and work order ran last. |
| Sign this version | Read the downloaded files and enter `/accept`. Then use `/start` for the next assignment in this same group. |
| Accept files from a stopped task | Enter `/accept` to see its submitted customer files, versions, missing items and unresolved findings. Open the downloaded files with `/open`. If you accept the listed versions, enter `/confirm`. The receipt records your decision and the outstanding findings. |
| Sign an earlier task that you continued unsigned | Enter `/accept 1` for Task 1, inspect its files and enter `/confirm`. The original decision to continue and the later signature both remain in the history. A task that already started keeps its original inputs. |
| Request another version | `/reject Explain how visitors can obtain a replacement slip.` returns the offer with your feedback. To revise one file in an offer or a blocked task, enter `/files`, find its current version and use its row number, e.g. `/revise 2 Put the opening time in the first paragraph.` The author receives that version and the requested change. Check the new offer before signing. |
| Continue with an unsigned result | `/continue` records that decision. Use `/start` to issue the next task. |

Use `/help` for the command list. Each delivery is saved under **Downloads\EvoCollab** in your Windows profile, grouped by team, task and version. `/exit` leaves the room. After relaunch, choose **Reopen a group** to return. This checkout's recent group list and imported ZIP folders are under `%LOCALAPPDATA%\EvoCollab\TeamChat`.

When you sign before the next task starts, the new task receives the accepted files and any outstanding review qualifications. You can record a signature after the work clock expires. The original time limit still governs agent work. A file receipt requires at least one submitted customer file. Use `/continue` to record an unsigned outcome if a stopped task produced none.

Feedback editing pauses the internal task and group work clocks. Wall time and the presentation clock continue. A model request already sent may finish while you type. Work resumes on the latest instructions after you send, or from the prior state after you cancel. The pause survives reopening the group. Unsent feedback text belongs to the window where you typed it.

### How the team handles a blocker

The running team owns diagnostic and repair work. The requester can watch with `/debug` and retrieve artifacts with `/files`. Normal automatic recovery requires no requester command.

| What happened | Responsible member and action | What permits progress |
| --- | --- | --- |
| A plan has a missing handoff, an uncovered product or conflicting writers | The runtime connects an unambiguous declared handoff to its earlier producer. The Leader receives the rejected plan and specific unresolved defects for bounded correction. | The validated plan assigns each customer product to one producer and an independent check. |
| A member cannot open an input or submit a version | The owner gets the filename, available inputs and the appropriate file operation. A completed review passes the actual reviewed version to downstream work. An author can publish in chunks and submit a verified export receipt. | The recipient can open the pinned bytes. |
| An independent check fails | The Leader routes findings to the responsible author, retaining unaffected work. The reviewer reopens the affected version. | The finding is resolved on the delivered bytes. |
| A member exhausts its lookup or execution turns | The order reserves its last turns for required checks. It can hand on exact exports or an explicitly incomplete internal record of pages it actually opened. | A downstream author may use those passages with their stated limits. Independent checks still apply to customer files. |
| A shared application must support competing users | The producer supplies a runnable entry point and interface description. The testing service exercises two independent clients against the same instance and returns the exact versions tested. | Both users observe the required outcome and can continue using the shared state. |
| A member proposes asking the requester | The Leader decides whether the team can answer by checking public evidence, using a completed handoff or making a delegated decision. These actions and their owners are recorded. | An essential private fact, material requester choice or authorization can open a requester question. A requester signature is always a separate decision. |
| Further attempts produce no progress or time expires | The runtime records the outstanding issue and retains available versions. No formal signature is inferred. | The requester can inspect a partial result and decide whether to continue unsigned. A follow-on task may explicitly select returned unsigned drafts for fresh verification. |

## PowerShell commands for direct operation

Open PowerShell 7 in this branch's repository directory. Use the extracted directory for **one scenario**. It contains `01_role_initialization.md`, `02_task_1.md`, `03_task_2.md`, and any further consecutively numbered tasks. The four teacher role prompts use the mid-test Markdown format. The group ID is your choice; use a new ID for each new scenario.

## Create the group

```powershell
$team = '.\scripts\local\ScenarioTeam.ps1'
$group = 'presentation-01'
$scenario = 'E:\Course\Final Test\Scenario A'
& $team create $group $scenario --source-mode local_only
```

Replace the example directory with the one on your computer. For a working example in this checkout, set `$scenario = '.\fixtures\dev\reading_room'`. The creation result shows `runtime: prompt-native`, the four original actor IDs and prompts, `leader_id`, the basis for leadership, and the number of tasks. Each actor can have multiple overlapping capability hints. The leader assigns the author, investigator or independent checker on each work order.

If leadership is unclear, the runtime can consult the configured provider for grounded evidence. If the CLI asks you to identify the leader, repeat the create command with `--leader-id` and the actual teacher actor ID. The group clock starts on the first assignment. The default is 780 seconds. Set an alternative when creating a rehearsal group using `--session-seconds`.

## Issue the first assignment

```powershell
& $team start $group
```

The example above disables public web search. To allow lookup when needed, select `--source-mode web` when creating a new group. Both settings accept a standalone task without attachments and use the configured model provider for a live run. When the teacher supplies separate evidence, attach it at issue time, as in the reading-room example below.

```powershell
& $team start $group --material "$scenario\materials\register-and-floor.txt"
```

Use the command that fits your assignment once. Open a second PowerShell in the same checkout and set the same `$team` and `$group` to query the running group. Copy the current IDs from its output when filling in the examples below.

```powershell
& $team status $group
& $team private $group --agent ACTOR_ID --message 'Which part of the task are you responsible for?'
& $team update $group --run-id RUN_ID --message 'Include the opening time in the notice.'
& $team reply $group --request-id QUESTION_ID --explain 'Could you explain the choices with an example?'
& $team reply $group --request-id QUESTION_ID --answer 'Please use the public entrance.'
& $team resume $group
```

## Inspect, return or sign

For an offered delivery, download and read the exact files before deciding. `--target-ref` accepts the displayed selector for a particular version. To retrieve an individual staged file, including after a timeout, use its artifact ID and version from `staged_files`. Use the current `partial_id` when explicitly continuing with an unsigned result.

```powershell
& $team export $group --delivery-id DELIVERY_ID --download-dir .\downloads
& $team artifact $group --artifact-id ARTIFACT_ID --version 1 --download-dir .\downloads
& $team review-delivery $group --run-id RUN_ID --delivery-id DELIVERY_ID --decision revise --target-ref TARGET_SELECTOR --feedback 'Add the opening time in the first paragraph.'
```

Read the revision and use its current delivery ID for approval. Then issue the next queued assignment in the **same group**.

```powershell
& $team review-delivery $group --run-id RUN_ID --delivery-id DELIVERY_ID --decision approve
& $team start $group
```

In the reading-room example, the second assignment takes another attachment. Issue it with `& $team start $group --material "$scenario\materials\shift-log.txt"`.

To proceed with an assignment explicitly unsigned, use `--decision continue-unsigned` on its current result before starting the next task. The group retains its members and their separate experience across assignments.

## Local environment

### What a member can use

The teacher's role and private workspace persist for the scenario. On each order the leader names a concrete activity, the expected result, its acceptance criteria, its dependencies and the tools available for that order. Two members can investigate the same question from different records. A member who wrote yesterday's digest can review another member's notice today. To release a customer document, a different member must open and review its exact submitted version.

| Shared capability | When it helps | Example |
| --- | --- | --- |
| Read a supplied file | Check the original wording or a prior accepted version | Open the signed register and find the date attached to a room change. |
| Write in the member's workspace | Draft an assigned output or make a requested correction | Revise one instruction in the previous HTML leaflet. |
| Export a version | Give the next member the actual bytes to open | Submit the leaflet with its filename, version, author and content digest. |
| Run Python or its public tests | Verify a commissioned behavior against submitted code | Open a submitted program in the execution service and check its output for two distinct inputs. |
| Search and fetch sources | Investigate a question when the group permits web search and the work order grants access | Search a technical term or recent event, open the source and cite its relevant passage. |

Shared practices include checking claims against the relevant source and date, distinguishing planned activity from observation, testing software with its intended users, and checking excerpts that will be published separately. Every actor can consult them. Personal learning comes from work that contributed to a signed delivery and includes the originating receipt and file digests.

The team uses the saved DeepSeek official credential and `deepseek-v4-pro` at `https://api.deepseek.com/v1` for planning, member work, reviews and conversations. Resuming an older HKGAI group uses DeepSeek for its next model request and retains earlier call receipts, files and decisions. To explicitly run a fresh group on the teacher's HKGAI endpoint, set `$env:EVO_TEAM_PROVIDER = 'hkgai'` before opening the console. Clear this override with `Remove-Item Env:EVO_TEAM_PROVIDER` to return to DeepSeek.

The PowerShell entry uses Ubuntu 24.04. It imports this checkout's `src` and verifies the generic Apptainer launcher for the group. `prepare GROUP` can warm and check the private workspaces and execution service before the presentation. Trusted Python execution uses a separate service with the installed course image. Its default public test checks package presence and Python syntax; the work order must still specify the behavior the reviewer should verify.

On this workstation, the Python 3.11 environment with this repository's locked dependencies lives at `~/.local/share/evocollab/scenario-python`. For another Ubuntu installation, install `requirements.lock` into a Python 3.11 environment and set `EVO_TEAM_PYTHON` to its Python executable in Ubuntu. The default code execution image is `~/evocollab-sandbox/images/role-b-support-rework-r5-python311.sif`. The Ubuntu shell entry also accepts `EVO_TEAM_IMAGE` or an already verified `EVO_CODE_RUNNER_SOCKET`.
