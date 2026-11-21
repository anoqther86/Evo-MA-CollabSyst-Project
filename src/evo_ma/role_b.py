"""Fixed B worker for one public-contract step, with explicit mock/real startup."""

import argparse
import hashlib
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
    if event == "researcher_proposal_audit":
        # Opt-in public evaluation trace: bounded source/model DATA, not the
        # fixed-code diagnostics below. Never print an environment credential.
        if not isinstance(data, dict) or data.get("verdict") not in {"pass", "revise", "insufficient", "unavailable", "cached_rejection"}:
            return
        fields = ("report_sha256", "source_fingerprint", "requirements_fingerprint", "critic_version",
                  "verdict", "model_called", "judgment_is_model_based", "audit_input", "input_sha256",
                  "response_sha256", "usage", "raw_judgment", "judgment", "error", "critic_attempt",
                  "validation_diagnostic", "repair_input")
        record = {key: data[key] for key in fields if key in data}
        for field in ("report_sha256", "source_fingerprint", "requirements_fingerprint", "input_sha256", "response_sha256"):
            value = record.get(field)
            if value is not None and (not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value)):
                return
        if any(not isinstance(record[field], dict) for field in ("audit_input", "usage", "raw_judgment", "judgment", "validation_diagnostic", "repair_input") if field in record):
            return
        if "critic_attempt" in record and (type(record["critic_attempt"]) is not int or record["critic_attempt"] not in (1, 2)):
            return
        if any(type(record[field]) is not bool for field in ("model_called", "judgment_is_model_based") if field in record):
            return
        try:
            record = _redact_credential(record)
            encoded = json.dumps({"event": event, **record}, ensure_ascii=False)
            if len(encoded.encode("utf-8")) > 196608:
                view = record.pop("audit_input", {})
                observations = view.get("context", {}).get("observations", [])
                record["input_source_identities"] = [{"request_id": ob.get("request_id"),
                    "evidence_event_ids": ob.get("evidence_event_ids"),
                    "url": ob.get("payload", {}).get("data", {}).get("url")}
                    for ob in observations[:32] if isinstance(ob, dict)]
                if not record["input_source_identities"]:
                    record["input_source_identities"] = [{"request_id": item.get("request_id"),
                        "evidence_event_ids": item.get("evidence_event_ids"), "url": item.get("source_url")}
                        for item in view.get("source_receipt_index", [])[:32] if isinstance(item, dict)]
                record["audit_input_omitted"] = "logger_size_limit"
                encoded = json.dumps({"event": event, **record}, ensure_ascii=False)
            if len(encoded.encode("utf-8")) > 196608:
                encoded = json.dumps({"event": event, "error": "LOGGER_RECORD_LIMIT",
                    **{key: record.get(key) for key in ("report_sha256", "input_sha256", "response_sha256", "requirements_fingerprint")}})
            print(encoded, file=sys.stderr)
        except (TypeError, ValueError, AttributeError):
            return
        return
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
    diagnostic = {"event": event, **{key: data.get(key) for key in fields}}
    if event == "researcher_validation_failure" and data.get("code") == "HANDOFF_INVALID":
        from evo_ma.agents.researcher.handoff import HANDOFF_REASON_CODES
        handoff_reason = data.get("handoff_reason")
        if isinstance(handoff_reason, str) and handoff_reason in HANDOFF_REASON_CODES:
            diagnostic["handoff_reason"] = handoff_reason
    if event in {"researcher_validation_failure", "reviewer_validation_failure", "reviewer_repair", "reviewer_repair_exhausted"}:
        # Human-decision diagnostics carry only fixed codes and bounded indices;
        # never copy rejected row values, IDs, text or arbitrary reason strings.
        reasons = {"INVALID", "ROW_COUNT", "ROW_KEYS", "UNKNOWN_ID", "DUPLICATE_ID", "DISPOSITION",
                   "RATIONALE_TYPE", "RATIONALE_EMPTY", "RATIONALE_LENGTH", "EFFECT_TYPE", "EFFECT_EMPTY",
                   "EFFECT_LENGTH", "FALSE_APPLIED", "UNRESOLVED_CONFLICT"}
        reason, index = data.get("reason"), data.get("row_index")
        if isinstance(reason, str) and reason in reasons:
            diagnostic["reason"] = reason
        if type(index) is int and -1 <= index < 16:
            diagnostic["row_index"] = index
    print(json.dumps(diagnostic), file=sys.stderr)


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
    parser.add_argument("--provider", choices=(*PROVIDERS, "hkgai"))
    parser.add_argument("--agent-version", choices=AGENT_VERSIONS)
    parser.add_argument("--source-mode", choices=("web", "local_only"),
                        help="Use assigned prompt and files as sources for v4; disable search tools.")
    parser.add_argument("--budget-profile", choices=(*BUDGET_PROFILES, "course"))
    parser.add_argument("--reflect", action="store_true", help="Trusted v3 learning-phase reflection only.")
    parser.add_argument("--cache-layout", choices=("on", "off"), default="on",
                        help="Trusted v4 prompt-layout ablation; never read from case JSON.")
    args = parser.parse_args()
    course = args.budget_profile == "course" or args.provider == "hkgai" or (
        args.real and args.budget_profile is None and args.provider is None)
    args.provider = args.provider or ("hkgai" if course else "deepseek")
    args.agent_version = args.agent_version or ("v4" if course else "v1")
    args.budget_profile = args.budget_profile or ("course" if course else "legacy")
    args.source_mode = args.source_mode or ("local_only" if course else "web")
    started = time.monotonic()
    execution_id = "role-b-step"
    model = None
    reflection_result = None
    selected_mode = "real" if args.real else "mock"
    try:
        if course and (args.provider, args.agent_version, args.budget_profile) != ("hkgai", "v4", "course"):
            raise ValueError("The course runtime requires the course credential and the current Role B agents.")
        profile = None if course else select_profile(args.provider, args.agent_version, args.budget_profile)
        if args.source_mode == "local_only" and args.agent_version != "v4":
            raise ValueError("Local materials require agent v4.")
        if args.cache_layout == "off" and (args.budget_profile not in {"experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42"} or args.agent_version != "v4"):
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
        if args.real and course:
            from evo_ma.providers.course import Client
            run_key = hashlib.sha256(task.run_id.encode()).hexdigest()
            model = Client.from_env(Path("/control") / "course" / run_key, 48)
        elif args.real:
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
                options = {"cache_layout": args.cache_layout == "on"}
                if args.source_mode == "local_only":
                    options["source_mode"] = args.source_mode
                if (course or args.budget_profile == "research-recovery-v42") and task.assigned_agent == "researcher":
                    options["proposal_audit"] = True
                if course and task.assigned_agent == "reviewer":
                    options["quote_preflight"] = True
                agent = agent_type(**options)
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
    if args.budget_profile in {"experiment-v4", "reviewer-repair-v4", "application-v4", "application-repair-v4", "research-recovery-v42"}:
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
