# Evo-MA-CollabSyst-Project

ARIN 5202 · Evolutionary Multi-Agent Collaboration System

本分支交付：基于 FENG Fuzhao 的 A0–A6 **mock 骨架及候选接口 v1**，增加 Role B 的 **Researcher / Reviewer v1**、搜索、私有记忆、受限模型适配及本地验证入口。保留四角色、公共 JSON 契约、单步调度、委派、分享批准和恢复机制；完整系统接入仍需 FENG/B/C 协作。

原框架默认入口仍为 mock，不运行生成代码。Role B 的独立入口已完成一次真实 DeepSeek 研究/审阅小闭环；285 项离线测试通过。`DONE`、Reviewer `pass` 与 `grading=ungraded` 都不能作为课程独立完成率。

- [安装、CLI 和 B/C 接入](docs/modules/GETTING_STARTED.md)
- [Role B v1 队友交接入口](docs/modules/ROLE_B_V1_HANDOFF.md)
- [Role B v1 测试日志、报告与真实联调证据](docs/reports/role_b_v1/README.md)
- [精简设计](docs/design/01_system_design_and_execution_plan.md)
- [公共契约与开发指南](docs/design/02_development_guide_for_codex.md)
- [阶段验证报告](docs/reports/A0_A6_REPORT.md)

Python 3.11；开发文档中文，代码标识符和 commit message 英文。运行数据与 `.env` 不提交。开发者在学校允许的节点执行测试及演示，SuperPOD CPU 分区使用批处理。

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
.venv/bin/python -m evo_ma doctor --offline
.venv/bin/python -m evo_ma agent-test --agent researcher --case fixtures/dev/researcher/basic.json --mock
```
