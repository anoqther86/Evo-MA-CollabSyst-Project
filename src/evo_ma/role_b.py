"""Fixed B worker for one public-contract step, with explicit mock/real startup."""

import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import sys
import time

from evo_ma.agents.researcher import ResearcherAgent
from evo_ma.agents.reviewer import ReviewerAgent
from evo_ma.config import Settings
from evo_ma.contracts import AgentContext, AgentServices, ErrorInfo, ModelUsage, RoleExecutionResult, TaskInput, validate_reply
from evo_ma.providers.mock import MockModelClient
from evo_ma.providers.budgeted import BudgetedModelClient

TOOL_CATALOG = ["search.query", "search.fetch", "files.read", "files.write", "files.delete",
                "artifacts.import", "artifacts.export", "code.test"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--real", action="store_true")
    parser.add_argument("--budget-ledger", type=Path, default=Path("/control/deepseek-budget.json"))
    args = parser.parse_args()
    started = time.monotonic()
    execution_id = "role-b-step"
    model = None
    selected_mode = "real" if args.real else "mock"
    try:
        if args.case.stat().st_size > 1024 * 1024:
            raise ValueError("Case exceeds the byte limit.")
        case = json.loads(args.case.read_text(encoding="utf-8"))
        task = TaskInput.model_validate(case["task"])
        context = AgentContext.model_validate(case["context"])
        if task.assigned_agent not in {"researcher", "reviewer"}:
            raise ValueError("Only B roles are available in this fixed worker.")
        if args.real:
            settings = Settings(data_dir=args.budget_ledger.parent, mode="real", provider="deepseek",
                                model="deepseek-v4-pro", base_url="https://api.deepseek.com",
                                api_key=os.environ.get("EVO_LLM_API_KEY", ""),
                                max_output_tokens=1024, timeout_s=30)
            model = BudgetedModelClient(settings, ledger_path=args.budget_ledger)
        else:
            model = MockModelClient(case.get("model_responses", []))
        services = AgentServices(model=model, memories=context.memories, tool_catalog=TOOL_CATALOG)
        agent = ResearcherAgent() if task.assigned_agent == "researcher" else ReviewerAgent()
        with redirect_stdout(sys.stderr):
            reply = validate_reply(agent.step(task, context, services), task, context)
        result = RoleExecutionResult(execution_id=execution_id, ok=True, reply=reply,
                                     usage=model.usage, mode=selected_mode,
                                     elapsed_ms=(time.monotonic() - started) * 1000)
    except Exception:
        # Validation/transport errors may include input data or authentication values.
        result = RoleExecutionResult(execution_id=execution_id, ok=False, mode=selected_mode,
                                     error=ErrorInfo(code="INVALID_REPLY", message="Role B startup or step failed validation."),
                                     usage=model.usage if model is not None else ModelUsage(),
                                     elapsed_ms=(time.monotonic() - started) * 1000)
    print(result.model_dump_json())
    return 0 if result.ok and result.reply.kind != "fail" else 1


if __name__ == "__main__":
    raise SystemExit(main())
