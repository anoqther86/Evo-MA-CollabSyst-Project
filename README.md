# Evo-MA-CollabSyst-Project

ARIN 5202 · Evolutionary Multi-Agent Collaboration System

当前交付：FENG Fuzhao 的 A0–A6 **mock 骨架及候选接口 v1**。保留 Coordinator、Researcher、Coder、Reviewer 四角色，提供严格 JSON 协议、单步 LangGraph 调度、权威状态、委派、分享批准和保存恢复。B/C 的正式角色、工具、记忆、沙箱及评测后端尚待接入。

该骨架不调用真实模型，不运行生成代码；`DONE` 仅为流程状态，`grading=ungraded`，不代表课程完成率或真实隔离通过。

- [安装、CLI 和 B/C 接入](docs/modules/GETTING_STARTED.md)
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
