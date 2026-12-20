# EvoCollab

EvoCollab lets you run a team of AI agents from the terminal to build software, check facts or write reports. You define the roles and the task in Markdown. The team lead assigns work, agents use tools in private workspaces, and teammates review each other’s files. You can answer questions, request revisions and approve the result in chat.

## Environment Setup

- **Ubuntu 24.04** on x86-64, either directly or through WSL2, with a working [systemd user session](https://learn.microsoft.com/en-us/windows/wsl/systemd).
- **Python 3.11** with `venv`, or [uv](https://docs.astral.sh/uv/getting-started/installation/) to install it.
- **[Apptainer](https://apptainer.org/docs/admin/1.5/installation.html)** at `/usr/bin/apptainer` with [fakeroot support](https://apptainer.org/docs/user/1.5/fakeroot.html), user namespaces and cgroup v2 delegation for CPU, memory and process limits. On WSL2, install the Ubuntu `fakeroot` package.

## Installation

Clone the repository or extract the ZIP to a path without commas or colons. From the project root in Ubuntu, run the setup script as a regular user.

```bash
bash setup.sh
```

Setup downloads the [dependencies](requirements.lock), builds the [sandbox image](scripts/local/runner.def) and verifies the sample team’s workspaces. It requires internet access but no API key. Run `bash setup.sh --check` to repeat the checks offline.

## Example

The [makerspace example](examples/makerspace) asks four agents to draft a notice of 60–90 words explaining a delayed opening, cancelled bookings and how to rebook.

### Launch Team Chat

Run the launcher and enter a DeepSeek API key at the hidden prompt.

```bash
bash run.sh
```

For HKGAI, run `EVO_TEAM_PROVIDER=hkgai bash run.sh` instead. Live sessions use the selected model API and may incur charges even with web search disabled.

<details>
<summary>Windows console</summary>

Complete the installation above in the `Ubuntu-24.04` WSL2 distribution using the default paths. Keep the project on a Windows drive accessible from WSL. From the project root, use PowerShell 7 and Windows Python 3.11 or 3.12.

```powershell
python -m venv --without-pip .venv
pwsh -NoProfile -File .\scripts\local\Set-RoleBKey.ps1 -Provider deepseek
.\TeamChat.cmd
```

The key is saved for your Windows account. For HKGAI, use `-Provider hkgai` and set `$env:EVO_TEAM_PROVIDER = 'hkgai'` before launching `TeamChat.cmd`.

</details>

### Run the task

1. Select **New team from a teacher packet** and enter `examples/makerspace`.
2. Choose **Ask me when a decision matters**, then **Disable web search for this group**.
3. Type `/start`. If the team asks a question, reply with `/answer` followed by your message.
4. When the draft is ready, type `/files` to retrieve it. Team Chat saves the files under `~/Downloads/EvoCollab/`.

If the first file omits the rebooking instructions, request a revision in chat.

```text
/revise 1 Explain how students can rebook at the front desk.
```

Review the updated file with `/files`, then type `/accept` to sign off.

## Usage

### Custom tasks

Copy `examples/makerspace` to a new folder and edit both files.

- [`01_role_initialization.md`](examples/makerspace/01_role_initialization.md) defines each role and its unique ID. Designate one leader and keep the heading and code block format.
- [`02_task.md`](examples/makerspace/02_task.md) describes the assignment, source material and expected output.

Start a new team and enter the folder path. For a sequence of tasks, replace `02_task.md` with `02_task_1.md`, `03_task_2.md` and so on. Type `/start` after each approval to begin the next task. The team shares a 10-minute time limit across tasks. Each agent can reuse lessons from earlier work in the same group.

### Team Chat

- `/members` lists the agents. Use `/dm MEMBER` for a private conversation.
- `/attach PATH` adds a reference file before `/start`.
- `/status` shows progress and time remaining.
- `/help` lists all commands. Use `/exit` to leave and **Reopen a group** to resume.

[MIT License](LICENSE)
