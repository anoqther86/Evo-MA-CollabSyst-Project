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
from evo_ma.contracts import AgentContext, AgentServices, ErrorInfo, ModelUsage, RoleExecutionResult, TaskInput, validate_reply
from evo_ma.providers.mock import MockModelClient
from evo_ma.providers.profiles import (AGENT_VERSIONS, BUDGET_PROFILES, PROVIDERS,
                                       CredentialBindingError, build_client, select_profile)

TOOL_CATALOG = ["search.query", "search.fetch", "files.read", "files.write", "files.delete",
                "artifacts.import", "artifacts.export", "code.test"]


def _diagnostic_log(event, data):
    # This event is built from the Researcher v2 classifier's fixed allowlists,
    # never from provider response bodies or Pydantic input/context values.
    if event == "researcher_validation_failure":
        fields = ("prompt_version", "attempt", "code", "field", "violation")
    elif event in {"reviewer_validation_failure", "reviewer_repair", "reviewer_repair_exhausted"}:
        fields = ("prompt_version", "attempt", "code", "check_index", "repairable")
    elif event == "reviewer_contract_failure":
        fields = ("prompt_version", "errors")  # v4 emits only masked field paths and error type codes.
    else:
        return
    print(json.dumps({"event": event, **{key: data.get(key) for key in fields}}), file=sys.stderr)


def _redact_credential(value):
    """Defend the reflection output boundary without logging provider text."""
    key = os.environ.get("EVO_LLM_API_KEY", "")
    if isinstance(value, str):
        return value.replace(key, "[redacted]") if key else value
    if isinstance(value, list):
        return [_redact_credential(item) for item in value]
    if isinstance(value, dict):
        return {name: _redact_credential(item) for name, item in value.items()}
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true")
    mode.add_argument("--real", action="store_true")
    parser.add_argument("--budget-ledger", type=Path, help="Legacy-only trusted ledger override.")
    parser.add_argument("--provider", choices=PROVIDERS, default="deepseek")
    parser.add_argument("--agent-version", choices=AGENT_VERSIONS, default="v1")
    parser.add_argument("--budget-profile", choices=BUDGET_PROFILES, default="legacy")
    parser.add_argument("--reflect", action="store_true", help="Trusted v3 learning-phase reflection only.")
    parser.add_argument("--cache-layout", choices=("on", "off"), default="on",
                        help="Trusted v4 prompt-layout ablation; never read from case JSON.")
    args = parser.parse_args()
    started = time.monotonic()
    execution_id = "role-b-step"
    model = None
    reflection_result = None
    selected_mode = "real" if args.real else "mock"
    try:
        profile = select_profile(args.provider, args.agent_version, args.budget_profile)
        if args.cache_layout == "off" and (args.budget_profile not in {"experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4"} or args.agent_version != "v4"):
            raise ValueError("Cache-layout ablation requires a v4 campaign and agent v4.")
        if args.reflect and (args.budget_profile != "experiment-v3" or args.agent_version != "v3"):
            raise ValueError("Reflection requires trusted experiment-v3 and agent v3 startup.")
        if args.budget_ledger is not None and args.budget_profile != "legacy":
            raise ValueError("Paired evaluation has a fixed ledger path.")
        if args.case.stat().st_size > 1024 * 1024:
            raise ValueError("Case exceeds the byte limit.")
        case = json.loads(args.case.read_text(encoding="utf-8"))
        task = TaskInput.model_validate(case["task"])
        context = AgentContext.model_validate(case["context"])
        if task.assigned_agent not in {"researcher", "reviewer"}:
            raise ValueError("Only B roles are available in this fixed worker.")
        if args.budget_profile == "reviewer-repair-v4" and task.assigned_agent != "reviewer":
            raise ValueError("Reviewer repair v4 is restricted to reviewer tasks.")
        if args.real:
            model = build_client(profile, os.environ, Path("/control"), legacy_ledger_path=args.budget_ledger)
        else:
            model = MockModelClient(case.get("model_responses", []))
        services = AgentServices(model=model, memories=context.memories, tool_catalog=TOOL_CATALOG,
                                 log=_diagnostic_log)
        if args.reflect:
            from evo_ma.memory.reflection import reflect

            with redirect_stdout(sys.stderr):
                proposal = reflect(task, context, services, learn_memory=True)
            reflection_result = {"execution_id": execution_id, "ok": True,
                                 "reflection": proposal.model_dump(mode="json") if proposal is not None else None,
                                 "error": None, "usage": model.usage.model_dump(mode="json"),
                                 "elapsed_ms": (time.monotonic() - started) * 1000, "mode": selected_mode}
        else:
            if args.agent_version == "v4":
                from evo_ma.agents.researcher import ResearcherAgentV4
                from evo_ma.agents.reviewer import ReviewerAgentV4
                agent_type = ResearcherAgentV4 if task.assigned_agent == "researcher" else ReviewerAgentV4
                agent = agent_type(cache_layout=args.cache_layout == "on")
            elif args.agent_version == "v3":
                from evo_ma.agents.researcher import ResearcherAgentV3
                from evo_ma.agents.reviewer import ReviewerAgentV3
                agent = ResearcherAgentV3() if task.assigned_agent == "researcher" else ReviewerAgentV3()
            elif args.agent_version == "v2":
                from evo_ma.agents.researcher import ResearcherAgentV2
                from evo_ma.agents.reviewer import ReviewerAgentV2
                agent = ResearcherAgentV2() if task.assigned_agent == "researcher" else ReviewerAgentV2()
            else:
                agent = ResearcherAgent() if task.assigned_agent == "researcher" else ReviewerAgent()
            with redirect_stdout(sys.stderr):
                reply = validate_reply(agent.step(task, context, services), task, context)
            result = RoleExecutionResult(execution_id=execution_id, ok=True, reply=reply,
                                         usage=model.usage, mode=selected_mode,
                                         elapsed_ms=(time.monotonic() - started) * 1000)
    except CredentialBindingError as error:
        result = RoleExecutionResult(execution_id=execution_id, ok=False, mode=selected_mode,
                                     error=ErrorInfo(code="PERMISSION_DENIED", message=str(error)),
                                     elapsed_ms=(time.monotonic() - started) * 1000)
    except Exception:
        # Validation/transport errors may include input data or authentication values.
        result = RoleExecutionResult(execution_id=execution_id, ok=False, mode=selected_mode,
                                     error=ErrorInfo(code="INVALID_REPLY", message="Role B startup or step failed validation."),
                                     usage=model.usage if model is not None else ModelUsage(),
                                     elapsed_ms=(time.monotonic() - started) * 1000)
    if args.budget_profile in {"experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4"}:
        print(json.dumps({"event": "provider_cache_usage", "cache_usage": getattr(model, "cache_usage", [])},
                         ensure_ascii=False, allow_nan=False), file=sys.stderr)
    if args.reflect:
        if reflection_result is None:
            reflection_result = {"execution_id": execution_id, "ok": False, "reflection": None,
                                 "error": result.error.model_dump(mode="json"),
                                 "usage": result.usage.model_dump(mode="json"),
                                 "elapsed_ms": result.elapsed_ms, "mode": selected_mode}
        print(json.dumps(_redact_credential(reflection_result), ensure_ascii=False))
        return 0 if reflection_result["ok"] else 1
    print(result.model_dump_json())
    return 0 if result.ok and result.reply.kind != "fail" else 1


if __name__ == "__main__":
    raise SystemExit(main())
