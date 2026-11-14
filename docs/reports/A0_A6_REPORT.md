# A0–A6 骨架交付与验证报告

署名：FENG Fuzhao。日期：2026-11-14（Asia/Hong_Kong）。

本阶段交付可安装的 **mock 协作骨架及候选公共接口 v1**。最终 CPU 验证为 **112 passed**，构建 wheel、单独安装该包、从安装目录调用自定义角色及四角色流程均通过。这里的通过是代码与固定开发案例验证，不是课程任务完成率、真实模型能力、操作系统隔离或演化效果。

## 1. 版本与范围

- 仓库：`Evo-MA-CollabSyst-Project`；工作分支：`feat/framework`。
- 开发起点：`08e53e7561cb08ae02b89c382802b572b29afbb1`，原有设计与调研资料。
- 骨架提交：`9d30d96f1504089495e733ac0e7237aa8b327815`。
- 恢复、审查及 mock 模型接入加固：`01c53b0e3436dcf75be1a8a5c7fa831d95b53eeb`。
- **最终验收源码：`ac44faae6d23a0ec20918eef1876031562f6b8c5`**；该版修正新增循环依赖测试中的邀请状态。报告整理期间仅补充文档和验证摘要。
- 提交使用本账号已经核对的真实 Git 身份 `Fengfz <143165926+Fengfz@users.noreply.github.com>`；没有代造 B/C 贡献。

已确认的协议补充有两项：`delegate.existing_child_task_id` 支持稳定子任务 ID 的重新邀请；私聊跨角色委派在注册子任务前，先准备内容绑定的分享动作并等待人类批准。两项均有正反测试和指南说明。

## 2. A0–A6 对照

| 项目 | 已交付内容 | 验证与边界 |
| --- | --- | --- |
| A0 安装与配置 | `pyproject.toml`、精确依赖列表、`src/` 包、CLI、`.env.example` 和忽略规则 | Python 3.11.5；依赖一致性检查、wheel 构建及单独安装通过。真实配置暂空 |
| A1 公共契约 | Task/Context/Reply、产物、工具、模型、worker、人类回复与服务 Protocol；八类动作和 JSON Schema | 字段、身份、scope、审批 hash、非法引用、恢复状态大小等正反测试 |
| A2 mock 服务 | MockModelClient、工具/沙箱/记忆/产物替身、固定脚本角色 | 无 key 可运行；生成代码执行明确不可用；不会回退到真实供应商 |
| A3 四角色与独立入口 | 四个独立注册实例、`agent-test --implementation`、固定 JSON worker、模型回复注入示例 | 四角色基本案例、可信插件、新进程 worker 和独立 wheel 调用通过；不代替 B/C 正式角色 |
| A4 模拟协作 | LangGraph 有界单步、计划、邀请、接受/拒绝、提交、产物引用、指定版本审查与有限返工 | 四角色 fixture、审查版本不匹配、返工上限、取消传播和依赖环测试通过 |
| A5 委派与恢复 | 稳定请求 ID、父任务等待、重新邀请、澄清、分享批准/拒绝、原子状态及审计恢复 | 新进程回复后恢复、过期/错误摘要拒绝、重复消费防护、不确定工具结果不重放等测试通过 |
| A6 接入交付 | 候选接口 v1、B/C 接入文档、可直接运行的模型接口示例、英文提交记录 | 框架侧交付就绪；**B/C 尚未实际接入，三人共同冻结和模块验收仍待后续完成** |

主要位置：[公共契约](../../src/evo_ma/contracts/)、[运行框架](../../src/evo_ma/runtime/)、[CLI](../../src/evo_ma/cli.py)、[固定开发案例](../../fixtures/dev/)、[接入说明](../modules/GETTING_STARTED.md)。

`state.json` 是唯一权威状态，`events.jsonl` 为审计副本。已有状态不被同 ID 的新 `run` 覆盖；等待及恢复保留起始时间、预算、任务/请求身份。保存中断和审计损坏的测试使用受控故障注入；不能据此承诺 NFS 跨主机锁语义、实际断电或存储故障下零丢失。

## 3. 实际验证记录

测试在 SuperPOD `cpu` 分区的 `intel-02` 批处理节点执行。每次申请 2 CPUs、4 GB、15 分钟；使用 `mscaispod2026` / `cpu_qos`，无 GPU。实际用了授权上限 4 次中的 3 次。没有在登录节点运行项目测试或常驻服务。

| 作业 | 时间（香港） | 真实结果 | 说明 |
| --- | --- | --- | --- |
| `780492` | 15:22:13–15:22:28，15 秒 | 102 passed；COMPLETED `0:0` | 初轮工作树验证；依赖检查、CLI、schema 和 wheel 构建通过。此轮未在日志捕获源码 commit，只作为初步证据 |
| `780502` | 15:34:52–15:35:03，11 秒 | 111 passed / 1 failed；FAILED `1:0` | HEAD `01c53b0`；新增循环依赖测试在 offer 阶段提前设置工作游标，未走到目标路径。脚本在 pytest 失败后停止，未执行此轮构建 |
| `780503` | 15:36:13–15:36:26，13 秒 | **112 passed；COMPLETED `0:0`** | HEAD `ac44faa`；修正 fixture 后全套通过，依赖检查、wheel 构建与独立安装验证均通过 |

最终 pytest 控制台用时 6.33 秒；JUnit suite 用时 6.104 秒，两者计时范围不同。Slurm 用时包含解释器启动、测试、构建和安装。这些数值不是模型协作任务的性能评测。

独立安装检查用 `pip --no-index --no-deps --target` 安装新 wheel，再以 `python -I` 启动验证程序。程序确认 `evo_ma.__file__` 位于目标安装目录而非源码目录，然后执行 offline doctor、自定义模型接口角色和四角色 mock 流程。包本身独立安装；依赖复用已验证的项目 `.venv`，未声称完成另一台主机或全新操作系统的部署验证。

测试覆盖的关键行为：

- 八类动作及非法字段、冒用角色/任务、跨 scope 上下文和不匹配产物引用被拒绝。
- 四角色各自启动；自定义角色从 `AgentServices` 获得固定 MockModelClient 回复。
- 子任务拒绝后沿用逻辑 ID 再邀请；父任务等待时其他任务可以推进。
- 私聊分享批准前没有接收方子任务；批准仅转交摘要绑定内容，不复制原私聊历史或记忆；拒绝、错误摘要和过期请求不授权。
- Human Inbox 独立写入，只有 dispatcher 消费有效回复并改动权威状态；跨进程恢复不重置时间和请求。
- 工具已落盘结果可恢复；执行意图存在而回执缺失时明确阻塞，不自动重复执行副作用。
- Reviewer 只确认指定产物集；旧版本 pass 不批准新版本；返工有界，父任务终止不会被迟到审查复活。
- 原子替换失败保留上一快照；单个 run 排他锁；审计缺口/截断被保留并从权威状态修复；终态恢复不重新执行任务。
- 即使继承外部 tracing 启用变量，LangGraph 调用也关闭外部追踪；相应测试禁止网络请求以验证这一点。

## 4. 证据与依赖

[机器可读验证摘要](a0_a6_validation.json) 记录三轮测试数量、失败项、Slurm 状态、源码版本、JUnit 摘要校验值和 wheel 校验值。原始证据保留在本账号仓库外：

```text
/home/ffengad/projects/NLP_Project/runtime_data/verification/
  check-1.sbatch / check-1-780492.log / tests-1.xml
  check-2.sbatch / check-2-780502.log / tests-2.xml
  check-3.sbatch / check-3-780503.log / tests-3.xml
  check-wheel-3.py / wheel-check-3.json / slurm-accounting.txt
```

关键已装版本：Python 3.11.5、LangGraph 1.2.22、Pydantic 2.14.3、httpx 0.28.1、pytest 9.2.0。完整环境版本保存在 [requirements.lock](../../requirements.lock)，其 SHA256 为 `87dd260b3a43b7f89d2d93f6e7c572e00aaff4afed79d1be03ffdcd9c6fc37bd`。这是该环境的精确版本列表，不是跨平台依赖解析或带全部包下载哈希的锁定格式。

最终 wheel SHA256：`1180bde18327f3474587f537874f80d4f3482d264b953fe933f58324da855677`。构建产物、运行数据、`.venv` 与 `.env` 不提交。

## 5. 配置与后续交接

本地 `.env` 已建立，权限 `0600`，模型配置为空且被 Git 忽略。**本阶段无需填写 API Key。** 后续真实模型阶段再由 FENG 提供本项目专用的 provider、endpoint、model、认证方式及额度；key 仅填本地配置，不发到聊天或提交仓库。真实 transport 尚未实现，填写 key 不会自动开启真实模型。

B/C 从本分支建立各自开发分支，先按 [接入说明](../modules/GETTING_STARTED.md) 安装并运行自己角色的固定案例；通过 `--implementation MODULE:CLASS` 或注册器替换角色，直接导入公共契约。B 分别维护 Researcher 和 Reviewer，以及搜索、记忆、评测；C 维护 Coder、工具、沙箱、产物与受控 Git 发布。FENG 继续维护公共契约、调度和 Coordinator，接口变更集中同步。

后续仍须完成：真实 DeepSeek/HKGAI 适配、模型驱动规划、完整多轮会话、真实工具/发布、角色及生成代码沙箱、JSONL 个体记忆和跨任务应用证据、独立评测器及教师测试集适配。环境能力、费用和正式测试规则需在相应阶段验证。本轮没有实现这些成员模块，没有消耗模型额度，没有下载镜像/模型，没有提交课程成绩，也没有将 `DONE` 或 mock Reviewer pass 当成任务完成率。
