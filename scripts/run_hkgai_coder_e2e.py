"""Run one real HKGAI-driven Coder loop with local bounded tools."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from uuid import uuid4

from evo_ma.agents.coder import CoderAgent
from evo_ma.contracts import AgentContext, AgentServices, BoundToolRequest, Budget, Observation, TaskInput
from evo_ma.providers import HKGAIModelClient
from evo_ma.tools import CoderToolGateway


def main() -> int:
    required = ["EVO_LLM_API_KEY", "EVO_LLM_BASE_URL", "EVO_MODEL", "EVO_DATA_DIR"]
    if any(not os.environ.get(name) for name in required):
        print("Missing required trusted environment configuration.", file=sys.stderr)
        return 2
    data_root = Path(os.environ["EVO_DATA_DIR"]).expanduser().resolve()
    run_id = "hkgai-coder-e2e-" + uuid4().hex[:8]
    workspace = data_root / "workspaces" / run_id / "coder" / "scope-e2e"
    workspace.mkdir(parents=True, exist_ok=True)
    model = HKGAIModelClient(
        base_url=os.environ["EVO_LLM_BASE_URL"], api_key=os.environ["EVO_LLM_API_KEY"],
        model=os.environ["EVO_MODEL"], timeout_s=45, max_output_tokens=8192,
    )
    gateway = CoderToolGateway(workspace, data_root, "coder", "scope-e2e")
    task = TaskInput(
        run_id=run_id, task_id="coder-e2e", assigned_agent="coder", scope_id="scope-e2e",
        goal=("Create solution.py with normalize_text(value): lowercase text and collapse all whitespace. "
              "Create tests/test_solution.py with at least empty, repeated-whitespace and Unicode cases. "
              "Use files.write, run code.test, then artifacts.export both files. Do not delegate. "
              "Submit only after a successful test observation and an exported ArtifactRef."),
        acceptance=["pytest passes", "empty and Unicode cases exist", "immutable artifact exported"],
    )
    context = AgentContext(remaining_budget=Budget(steps_remaining=12, remaining_seconds=600))
    trace, exported, format_repairs = [], {}, 0
    tools = ["files.read", "files.write", "files.delete", "code.run", "code.test", "artifacts.export"]
    for step in range(1, 13):
        context.remaining_budget.steps_remaining = 13 - step
        try:
            reply = CoderAgent().step(task, context, AgentServices(model=model, tool_catalog=tools))
        except Exception as exc:
            item = {"step": step, "status": "INVALID_REPLY", "error": str(exc)[:1000],
                    "response": model.last_content}
            trace.append(item)
            print(json.dumps({"progress": item}, ensure_ascii=False), flush=True)
            if format_repairs < 1:
                format_repairs += 1
                context.observations.append(Observation(
                    request_id=f"format-{step}", type="error", status="invalid",
                    payload={"code": "INVALID_REPLY", "message": str(exc)[:1000]},
                    evidence_event_ids=[f"event-format-{step}"],
                ))
                continue
            break
        item = {"step": step, "kind": reply.kind, "reported_model": model.last_model,
                "model_error": model.last_error}
        trace.append(item)
        print(json.dumps({"progress": item}, ensure_ascii=False), flush=True)
        context.resume_state = reply.resume_state
        if reply.kind == "fail" and model.last_error == "invalid_json" and format_repairs < 1:
            format_repairs += 1
            item["status"] = "FORMAT_REPAIR"
            context.observations.append(Observation(
                request_id=f"format-{step}", type="error", status="invalid",
                payload={"code": "INVALID_REPLY", "message": "Return one complete JSON AgentReply object."},
                evidence_event_ids=[f"event-format-{step}"],
            ))
            continue
        if reply.kind == "tool":
            request_id = f"tool-{step}"
            tool = reply.payload.tool_name
            result = gateway.execute(BoundToolRequest(
                request_id=request_id, run_id=task.run_id, task_id=task.task_id,
                caller="coder", scope_id=task.scope_id, tool_name=tool, arguments=reply.payload.arguments,
            ))
            item.update(tool=tool, tool_ok=result.ok, error=result.error.code if result.error else None,
                        error_message=result.error.message if result.error else None, tool_data=result.data)
            print(json.dumps({"tool_result": item}, ensure_ascii=False), flush=True)
            for ref in result.artifact_refs:
                exported[f"{ref.artifact_id}:{ref.version}"] = ref.model_dump(mode="json")
            context.observations.append(Observation(
                request_id=request_id, type="tool", status="success" if result.ok else "error",
                payload={"tool_name": tool, "data": result.data,
                         "artifact_refs": [ref.model_dump(mode="json") for ref in result.artifact_refs],
                         "error": result.error.model_dump(mode="json") if result.error else None},
                evidence_event_ids=[f"event-{step}"],
            ))
            continue
        if reply.kind == "submit":
            submitted = {f"{ref.artifact_id}:{ref.version}" for ref in reply.payload.artifact_refs}
            success = bool(exported) and submitted <= set(exported) and bool(submitted)
            report = {
                "status": "PASS" if success else "FAIL", "requested_model": model.model,
                "usage": model.usage.model_dump(mode="json"), "trace": trace,
                "exported_artifacts": list(exported.values()), "submitted_artifacts": sorted(submitted),
                "workspace": str(workspace), "api_key_logged": False,
            }
            report_path = data_root / f"{run_id}.json"
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print(json.dumps({**report, "report_path": str(report_path)}, ensure_ascii=False))
            return 0 if success else 1
        item["status"] = "UNEXPECTED_ACTION"
        break
    report = {"status": "FAIL", "requested_model": model.model, "usage": model.usage.model_dump(mode="json"),
              "trace": trace, "exported_artifacts": list(exported.values()), "api_key_logged": False}
    path = data_root / f"{run_id}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({**report, "report_path": str(path)}, ensure_ascii=False))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
