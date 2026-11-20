# A0–A6 骨架：安装、CLI 与 B/C 接入

> 本地 Role B 分支新增的 Researcher、Reviewer、模型与运行入口见 [ROLE_B_LOCAL.md](ROLE_B_LOCAL.md)。下文保留原 A0–A6 mock 骨架的阶段说明。

署名：FENG Fuzhao。接口版本：候选 v1（`schema_version="1"`）。

本文对应第一阶段骨架。四角色采用固定 mock 回复；没有真实模型调用、搜索、生成代码执行或操作系统沙箱验证。`DONE` 表示流程结束，`grading=ungraded` 表示尚未独立判分。不能把这些输出写成课程完成率或演化成果。实际验证记录见 `docs/reports/` 中的阶段报告。

## 1. 安装与配置

在自己的仓库副本中使用 Python 3.11。下面的安装命令不会修改共享 Anaconda 环境：

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
```

运行时数据位于仓库外，可用 `EVO_DATA_DIR` 或每条命令的 `--data-dir` 指定。源码 checkout 的默认位置是仓库父目录中的 `runtime_data/`。当前 SuperPOD 路径为 `/home/ffengad/projects/NLP_Project/runtime_data/`。不要把该目录、私聊、记忆、`.env` 或环境目录提交到 Git。

`config.py` 只自动读取本源码 checkout 根目录的 `.env`，不会向上遍历查找其他项目凭据。安装 wheel 后如需配置文件，显式使用 `--env-file /path/to/project.env`。只支持简单的 `KEY=value`、全行 `#` 注释和成对引号，不执行 shell、变量替换或命令替换。进程环境变量优先于配置文件，CLI `--data-dir` 优先于两者。

本阶段无需 API key。推荐配置：

```dotenv
EVO_MODE=mock
EVO_DATA_DIR=/home/ffengad/projects/NLP_Project/runtime_data
EVO_LLM_PROVIDER=
EVO_MODEL=
EVO_LLM_BASE_URL=
EVO_LLM_API_KEY=
EVO_LLM_TIMEOUT_S=30
EVO_LLM_MAX_OUTPUT_TOKENS=2048
```

将来接入真实 API 时，provider 只能是 `deepseek` 或 `hkgai`。设置 key 不会自动启用真实模型；本阶段真实 transport 尚未实现，不能回退到其他供应商。`.env.example` 是可提交模板，本地 `.env` 用于以后填写真实配置。

## 2. 运行位置与基本命令

先进入仓库根目录。在 SuperPOD 上，执行测试和 mock 流程应使用学校允许的执行节点；CPU 分区采用批处理，不能用交互式 CPU 作业，也不能依赖 `/scratch`。CPU 队列等待、审批和完整系统部署属于不同环节。首阶段没有启动常驻登录节点服务。

```bash
.venv/bin/python -m evo_ma --help
.venv/bin/python -m evo_ma doctor --offline
.venv/bin/python -m evo_ma agent-test --agent researcher --case fixtures/dev/researcher/basic.json --mock
.venv/bin/python -m evo_ma run --task fixtures/dev/end_to_end/task.json --run-id demo-01 --mock
.venv/bin/python -m evo_ma status --run-id demo-01
```

首次运行需要新 `run_id`。重复 `run` 不覆盖既有运行；继续已保存任务使用 `resume`。所有运行都需要显式 `--mock`，或可信启动配置 `EVO_MODE=mock`；未指定 mock 时明确报错，不暗中切换。

CLI 输出结构化 JSON。退出码 `0` 表示命令正常处理，也可能处于等待人类状态；`1` 表示运行或角色步骤失败；`2` 表示输入、配置或入口错误。退出码不等于任务独立判分结果。

`doctor --offline` 只检查本地 Python、依赖及配置情况，不测试网络或 API，不输出 key。输出中的真实模型、工具和沙箱状态保持 `UNVERIFIED`。

## 3. 固定开发案例

| 文件 | 演示内容 |
| --- | --- |
| `fixtures/dev/<role>/basic.json` | 单角色一个有界 step；替换 `<role>` 为四个小写角色之一 |
| `fixtures/dev/end_to_end/task.json` | Coordinator 计划、Researcher/Coder mock 产物、指定版本 Reviewer 固定反馈、汇总 |
| `fixtures/dev/end_to_end/delegation.json` | Coder 发起 Researcher 子任务，父任务让出执行位置，再接收 Observation |
| `fixtures/dev/end_to_end/reoffer.json` | Researcher 先拒绝，Coder 调整后沿用同一子任务 ID 重新邀请 |
| `fixtures/dev/end_to_end/clarification.json` | 澄清请求落盘，真实 CLI 回复后恢复 |
| `fixtures/dev/end_to_end/private_share.json` | 私聊委派前准备具体分享动作，批准后才创建受限子任务 |
| `fixtures/dev/end_to_end/model_backed_agent.json` | 用 `agent-test` 给自定义角色注入固定模型回复；不是 `run` 案例 |

`mock.artifact` 使用 `{ "paths": ["report.md"], "text": "固定 mock 文本" }` 登记内容 hash 和产物引用。它不会读取这些路径或执行文件，是替身工具，不是 C 的真实产物导出实现。

四角色案例中的 Reviewer `pass` 是 fixture 中固定的协议输入；它只能证明对应版本反馈被框架正确处理，不能证明文档、来源或代码已经通过真实审查。

## 4. 人类回复、批准与恢复

启动澄清案例：

```bash
.venv/bin/python -m evo_ma run --task fixtures/dev/end_to_end/clarification.json --run-id human-demo --mock
.venv/bin/python -m evo_ma status --run-id human-demo
```

从 `pending_requests` 读取真实 `request_id`，把答复保存为仓库外的 TXT 文件。下面的 `REQUEST_ID` 和 `/path/to/answer.txt` 是需要替换的占位符：

```bash
.venv/bin/python -m evo_ma reply --run-id human-demo --request-id REQUEST_ID --answer-file /path/to/answer.txt
.venv/bin/python -m evo_ma resume --run-id human-demo
```

`reply` 只向 Human Inbox 写入待消费回复，不修改权威 `state.json`。`resume` 才由 dispatcher 验证并消费回复。新 Python 进程仍使用原始任务 ID、起始时间、预算和请求记录。

启动分享案例后，`status` 会显示待批准动作及 `action_hash`。批准必须匹配该摘要；拒绝不用摘要。两条命令任选其一，不能先批准再把同一个请求当成未答请求拒绝：

```bash
.venv/bin/python -m evo_ma approve --run-id share-demo --request-id REQUEST_ID --decision approve --action-hash ACTION_HASH
.venv/bin/python -m evo_ma approve --run-id share-demo --request-id REQUEST_ID --decision deny
.venv/bin/python -m evo_ma resume --run-id share-demo
```

这里的 `share-demo` 来自先前执行的 `run --task fixtures/dev/end_to_end/private_share.json --run-id share-demo --mock`。批准绑定具体接收者、目标、输入引用和用途，不授予读取整个私聊历史的权限。无效、过期或已经消费的请求不能再次推进流程。

## 5. 私聊与群聊入口

```bash
.venv/bin/python -m evo_ma chat --mode group --session team-demo --message "演示一次固定协作流程" --mock
.venv/bin/python -m evo_ma chat --mode private --agent coder --session coder-dm --message "这是一条私聊开发输入" --mock
```

省略 `--message` 时，CLI 向真实用户读取一次输入；不会让 Agent 调用 `input()`。每次输入创建一个新 run，可用 `--run-id` 固定名称。同一 session 使用相同 scope；本阶段不自动加载上一 run 的整段聊天记录。群聊包含用户与四角色，私聊只包含用户与选定角色。

这些是流程入口，默认回答来自固定 mock 脚本，并非真实模型理解。角色上下文过滤由框架执行；普通文件目录和同一用户下的本地运行不能作为真实隔离证明。

## 6. B/C 如何接入

公共类型仅从 `evo_ma.contracts` 导入。角色实现保留统一签名：

```python
from evo_ma.contracts import AgentContext, AgentReply, AgentServices, TaskInput

class MyResearcher:
    def step(self, task: TaskInput, context: AgentContext,
             services: AgentServices) -> AgentReply:
        # 这里实现本人角色；每次仅返回一个结构化动作。
        ...
```

该片段只展示签名，不是可运行角色实现。不要将 `...` 当作有效返回结果。B 维护 Researcher、Reviewer、搜索、记忆与独立评测；C 维护 Coder、真实沙箱、产物及执行/Git 工具；公共类型和调度由 FENG 维护。

独立开发可以通过可信 CLI 参数选择自己的可导入类：

```bash
.venv/bin/python -m evo_ma agent-test --agent researcher --case fixtures/dev/researcher/basic.json --mock --implementation my_package.researcher:MyResearcher
```

类需可无参数实例化；复杂依赖可在自己的类中绑定，或用 Python 测试直接构造。`--implementation` 是开发者显式指定的可信启动入口，不能由模型、任务 JSON 或工作区文件决定。集成时调用 `AgentRegistry.register(role, instance, replace=True)`，无需修改 dispatcher。B 的两个角色必须分别注册，不能共享可变角色状态或私有上下文。

仓库自带一个可直接运行的公共接入示例 `evo_ma.examples.ModelReplyExample`。它调用 `services.model.generate_json`，再校验并返回结构化动作；不承担 Researcher 的正式实现：

```bash
.venv/bin/python -m evo_ma agent-test --agent researcher --case fixtures/dev/end_to_end/model_backed_agent.json --mock --implementation evo_ma.examples:ModelReplyExample
```

`agent-test` 的 fixture 可包含 `model_responses` 数组，每项是一份预先固定的 JSON 模型输出。CLI 通过 `services_factory` 为这一次角色 step 注入 `MockModelClient`；自定义角色可像正式实现一样使用统一 ModelClient。`replies` 则用于直接驱动 ScriptedAgent，两者含义不同。没有配置模型回复时，MockModelClient 明确报队列耗尽错误，不伪造输出或连接真实 API。示例结果中的 `usage.calls=1` 是一次模拟调用，不代表消耗了模型额度。

运行完整流程可向 `Dispatcher` 注入 registry、sandbox、tools 和已绑定 memory 服务。首次接入优先使用 FakeSandboxBackend、FakeToolGateway、MockModelClient 和固定队友回复，不等待其他正式后端就绪。真实沙箱实现就绪后，C 应复用相同 `RoleExecutionRequest/Result`，JSON 通过固定 `role_worker` 入口交换，凭据通过可信启动环境注入而非进入请求。

`python -I -m evo_ma.role_worker` 从 stdin 接收一个请求，向 stdout 输出一个结果；日志写 stderr。worker 不能从请求中选择 import 路径。该入口在第一阶段仍是 mock，`-I` 也不能替代操作系统隔离。

## 7. 本阶段边界与验收

公共契约的 JSON Schema 可通过 `.venv/bin/python -m evo_ma.contracts` 导出。八类动作和正反样例在 `fixtures/contracts/`，行为测试位于 `tests/contracts/` 与 `tests/runtime/`。在获准节点运行 `.venv/bin/python -m pytest`，具体测试结果以阶段报告和对应 commit 为准。

本阶段不包含 B/C 的正式实现、真实模型适配验收、真实搜索/代码/Git 工具、操作系统沙箱或独立评分。候选接口 v1 交付不等于 B/C 已实际接入，也不等于三人已共同冻结或验收。后续接口变化由 FENG 更新公共类型、fixtures、详细开发指南和迁移说明。
