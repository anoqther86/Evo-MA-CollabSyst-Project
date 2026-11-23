# Evo-MA-CollabSyst-Project

ARIN 5202 · Evolutionary Multi-Agent Collaboration System

## Windows 群聊入口

本分支按老师的四份角色说明建组，识别其中的 Leader，再按每道任务分配工作、工具和验收职责。默认模型为 DeepSeek 官网的 `deepseek-v4-pro`，运行时使用本机保存的凭据。

在本分支根目录双击 **TeamChat.cmd**，粘贴老师发来的 ZIP、场景文件夹或任务文件路径，即可建组。群聊会显示需要你回答的问题、待签收的文件和下载位置。运行中可私聊成员、追加要求或要求返工。[Team Chat 操作说明](docs/modules/PROMPT_NATIVE_TEAM.md)

## FENG 第二阶段集成

在 `feat/feng-integration` 上使用 `python -m evo_ma team` 建立四人场景群、逐项分配任务、回答澄清问题和取回指定版本的交付物。群内每项任务单独记录其状态和耗时。运行说明和本阶段实际观测分别见 [团队 CLI](docs/modules/FENG_TEAM_CLI.md) 和 [集成彩排报告](docs/reports/FENG_PHASE2_REPORT.md)。

Coordinator 在老师六道原题上的交接前实跑、失败与自拟复核见 [Mid Test 专项验收](docs/reports/FENG_COORDINATOR_MID_TEST.md)。

组员 B 搭建展示 CLI 时，从[Coordinator 与公共框架交接](docs/handoffs/FENG_COORDINATOR_HANDOFF.md)获取组合版本、验收结果和调用示例。

## Role B v5 · Researcher 与 Reviewer

v5 基于期中六题优化了 Researcher 的本地资料引用、表格计算和 Reviewer 的证据核对。期末演示使用课程 HKGAI 模型 `t2_hkgai-v3_fp8_1m_e10`，可通过 `source_mode="local_only"` 让两个角色只使用题干和随题材料。[英文接入与运行说明](docs/reports/course_final_hkgai/OPERATIONS.md)

六题主测中，Researcher 有 2 份报告通过内部审查，Reviewer 对 6 份正误对照稿中的 5 份判定正确。逐题结果、修复后复测和实际耗时见 [v5 实验报告](docs/reports/course_final_hkgai/README.md)。同题的上一轮记录见 [v4.4 课程模型基线](docs/reports/mid_hkgai_v44/README.md)。

## 队友交付与历史实验

**Role B v4.3 交付**，日期 **2026-11-20**，分支 **`feat/research-review`**。本版汇集 v4.2 之后的审查格式、文档验收、引用语义、日期检查及报告返工恢复改动。运行时继续选择 `agent_version="v4"`，沿用公共接口。

先看 [v4.3 交付说明](docs/modules/ROLE_B_V4_3_RELEASE.md)、[英文详细交接](docs/handoffs/role_b_quote_loop_en.md)、[中文简要交接](docs/handoffs/role_b_quote_loop_cn.md)及 [最新实验结果与实际报告](docs/reports/role_b_closed_loop_20261119d/README.md)。[发布副本完整离线检查](docs/reports/role_b_v43_release/README.md) **2,232 项通过**，涵盖前期 2,212 项回归及 20 项恢复测试。Java 原报告已正确通过；HTTP 报告完成真实返工、内部验收、正式写入及全新复审。Python 初审漏判和部分子句证据定位仍需优化，JavaScript 真实闭环尚未完成。

最新报告闭环实验共 **42 次官网调用**，其中 HTTP 使用了用户授权的 **4 次追加额度**；这是该实验的用量，其他历史实验单独记账。发布版本不重置调用额度。历史报告中的“本地／未 push”描述各自运行时的状态，原始结果和失败记录完整保留。以下为历史版本入口。

**Role B v4.1 历史交付**，分支 **`feat/research-review`**。包含多语言资料检索与查询恢复、Researcher 部分交接与引用绑定、Reviewer 代码审阅和真实测试绑定，以及中途追加要求的处理。运行时仍选择 `agent_version="v4"`；v4.1 是当时的交付版本，不改变公共 JSON 契约或自动切换原生 mock 调度器。

最终镜像离线检查 **1,442 项通过**。本轮验证了五个应用的辅助代码返工链，以及两个模拟追加要求后的 Reviewer/Coder 返工链。Researcher 的 CSV 完整交付、URL 澄清后完整恢复和部分建议的正确性仍有问题，Reviewer 仍会误报；不能称为已完成原生四角色自治系统。最新应用修复实验官网调用为 **148/150**，不是全部 v4 历史实验的调用总数。

先看 [v4.1 交付摘要](docs/modules/ROLE_B_V4_1_RELEASE.md)、[队友接入说明](docs/modules/ROLE_B_V4_APPLICATION_REPAIR_HANDOFF.md)和 [最新完整结果与已知问题](docs/reports/role_b_v4_application_repair/README.md)。早期 v4 资料见 [基础接入](docs/modules/ROLE_B_V4_HANDOFF.md)、[搜索范围](docs/modules/RESEARCH_SEARCH_V4.md)与 [原 v4 实验](docs/reports/role_b_v4/README.md)。下面保留 v3 历史交付说明。

Reviewer 的后续引用阻塞修复使用独立 `reviewer-repair-v4` 入口，原 v4 实验入口保留历史 r6 镜像。参见 [修复接口说明](docs/modules/ROLE_B_V4_REVIEWER_REPAIR.md)与 [正确/错误报告对照结果](docs/reports/role_b_v4_reviewer_repair/README.md)。

Role B v3 历史交付，目标分支 **`feat/research-review`**：基于 FENG Fuzhao 的 A0–A6 **mock 骨架及候选接口 v1**，以 **Researcher / Reviewer v3** 为当时的交接入口，保留 v1/v2 实现和实验作为比较基线。v3 包含紧凑证据呈现、执行状态跟踪、可修复审阅检查、官方资料索引、真实文本返工及冻结记忆对照。四角色公共 JSON 契约保持兼容；完整系统接入仍需 FENG/B/C 协作。

最终 v3 记录为 **792 项离线测试通过、六题真实回归 6/6**，资料发现与文本返工闭环跑通；小规模记忆对照未观察到成绩提升。原框架默认入口仍为 mock，真实 v3 需显式选择；尚未完成 Researcher→Coder→真实代码测试的整组集成。`DONE`、Reviewer `pass` 与 `grading=ungraded` 都不能直接作为课程独立完成率，也不能用本次开发题推断隐藏测试表现。

- [安装、CLI 和 B/C 接入](docs/modules/GETTING_STARTED.md)
- [Role B v3 交付摘要与范围](docs/modules/ROLE_B_V3_RELEASE.md)
- [Role B v3 队友接入与本地复现](docs/modules/ROLE_B_V3_HANDOFF.md)
- [实际编程应用联动测试：三题、六次代码审阅及未跑通的环节](docs/reports/role_b_v4_application/README.md)
- [v3 实验结果、失败记录与费用](docs/reports/role_b_v3/README.md)
- [同一配额主题：Researcher / Reviewer 的 v2/v3 四份回答](docs/reports/role_b_v3_showcase/README.md)
- [正式两轮对照的原始样例与人工审计](docs/reports/role_b_v3/SAMPLES.md)
- [v3 开发与 P1 实验协议](docs/modules/ROLE_B_V3_PROTOCOL.md)
- [Role B v2 本地交接入口](docs/modules/ROLE_B_V2_HANDOFF.md)
- [v2 修复、完整闭环与同题三轮测试结果](docs/reports/role_b_v2_repair/README.md)
- [v2 独立开发评测与边界](docs/modules/ROLE_B_V2_EVALUATION.md)
- [Role B v1 队友交接入口](docs/modules/ROLE_B_V1_HANDOFF.md)
- [Role B v1 测试日志、报告与真实联调证据](docs/reports/role_b_v1/README.md)
- [精简设计](docs/design/01_system_design_and_execution_plan.md)
- [公共契约与开发指南](docs/design/02_development_guide_for_codex.md)
- [阶段验证报告](docs/reports/A0_A6_REPORT.md)

v1–v3 的默认关键词搜索覆盖英文 Wikipedia；v3 另有 Python 3.14 `json`、`pathlib`、`asyncio-task` 三页官方索引。v4 的专用入口改用公开网页发现、多来源回退和多语言文档索引；默认 mock 调度器不自动切换，实际覆盖与限制见 v4 文档及实验。

Python 3.11；开发文档中文，代码标识符和 commit message 英文。凭据、实时运行目录和大型镜像不提交；经过检查的历史实验记录保存在 `docs/reports/`。首次安装需要依赖包源或预先准备的缓存，安装后可先做不计费的离线检查。以下安装和 mock 入口不会自动把主调度器切换为真实 v3。开发者在学校允许的节点执行测试及演示，SuperPOD CPU 分区使用批处理。

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
.venv/bin/python -m evo_ma doctor --offline
.venv/bin/python -m evo_ma agent-test --agent researcher --case fixtures/dev/researcher/basic.json --mock
```
