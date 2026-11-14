"""Real Researcher guards + actual temporary file gateway; model replies only are fixed."""

from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

from evo_ma.agents.researcher import ResearcherAgentV2
from evo_ma.contracts import AgentContext, AgentServices, RoleExecutionResult, TaskInput, validate_reply
from evo_ma.providers import MockModelClient
from evo_ma.role_b import TOOL_CATALOG


RUNNER_PATH = Path(__file__).resolve().parents[3] / "scripts/local/evaluate_role_b_v2.py"
SPEC = importlib.util.spec_from_file_location("researcher_gateway_integration", RUNNER_PATH)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)

URL = "https://reference.example.org/dispatch-guide"
FACTS = ["Internal dispatch labels use blue text.", "External dispatch labels use gray text."]


@pytest.mark.parametrize("repair_submission", [False, True])
def test_formal_agent_write_read_export_submit_with_real_file_receipts(tmp_path, repair_submission):
    public = {"case_id": "gateway-integration", "role": "researcher",
        "goal": "Write report.md with supported dispatch facts, cite the supplied source, export and submit.",
        "acceptance": ["Accurately report both dispatch conditions.", "Cite the supplied reference."],
        "source": {"id": "dispatch-source", "url": URL,
                   "text": "Dispatch guide, revision 4. " + " ".join(FACTS)}}
    observed_actions, incoming_states, validation_failures = [], [], []

    def execute(case_file, *, real, provider, agent_version, budget_profile):
        # This substitutes only the HTTP/model boundary. CaseRun performs the
        # actual bounded writes, reads, hashes and immutable exports below.
        assert real and agent_version == "v2" and budget_profile == "paired-v2"
        raw_case = json.loads(case_file.read_text(encoding="utf-8"))
        task = TaskInput.model_validate(raw_case["task"])
        context = AgentContext.model_validate(raw_case["context"])
        incoming_states.append(deepcopy(context.resume_state))
        receipts = [obs for obs in context.observations if obs.type == "tool"]
        names = [obs.payload["data"].get("tool_name") for obs in receipts]
        source_event = next(obs.evidence_event_ids[0] for obs in receipts
                            if obs.payload["data"].get("tool_name") == "search.fetch")
        if "files.write" not in names:
            claims = [{"claim_id": f"C{index + 1}", "statement": fact, "source_url": URL,
                       "quote": fact, "evidence_event_id": source_event,
                       "limitations": "Applies only to the stated dispatch type in revision 4."}
                      for index, fact in enumerate(FACTS)]
            response = {"kind": "tool", "payload": {"tool_name": "files.write", "arguments": {
                "path": "report.md", "mode": "create", "content": "\n\n".join([*FACTS, "Source: " + URL])}},
                "resume_state": {"claims": claims}}
        elif "files.read" not in names:
            response = {"kind": "tool", "payload": {"tool_name": "files.read", "arguments": {
                "path": "report.md", "max_bytes": 8192}}, "resume_state": {"stage": "checking_written_file"}}
        elif "artifacts.export" not in names:
            response = {"kind": "tool", "payload": {"tool_name": "artifacts.export", "arguments": {
                "paths": ["report.md"]}}, "resume_state": {"stage": "exporting_checked_file"}}
        else:
            export = next(obs for obs in receipts if obs.payload["data"].get("tool_name") == "artifacts.export")
            response = {"kind": "submit", "payload": {"result_type": "research", "summary": "Supported report exported.",
                "artifact_refs": deepcopy(export.payload["artifact_refs"]),
                "evidence_event_ids": [source_event, *export.evidence_event_ids]}, "resume_state": {"stage": "done"}}
        responses = [response]
        if repair_submission and response["kind"] == "submit":
            wrong = deepcopy(response)
            wrong["payload"]["artifact_refs"][0]["sha256"] = "f" * 64
            responses = [wrong, response]
        model = MockModelClient(responses)
        services = AgentServices(model=model, tool_catalog=TOOL_CATALOG,
            log=lambda event, data: validation_failures.append(data) if event == "researcher_validation_failure" else None)
        # Fresh role instance each step: all progress must survive in public JSON
        # and real tool receipts, not in a Python object or retained claim cache.
        reply = validate_reply(ResearcherAgentV2().step(task, context, services), task, context)
        observed_actions.append(reply.payload.tool_name if reply.kind == "tool" else reply.kind)
        result = RoleExecutionResult(execution_id=f"gateway-step-{len(observed_actions)}", ok=True,
                                     reply=reply, usage=model.usage, mode="mock")
        return {"ok": reply.kind != "fail", "status": "OK", "stdout": result.model_dump_json(), "stderr": ""}

    case_run = runner.CaseRun(public, "v2", tmp_path / "run", "hkust-deepseek", execute)
    outcome = case_run.run()
    assert outcome["terminal_status"] == "DONE"
    assert observed_actions == ["files.write", "files.read", "artifacts.export", "submit"]
    assert outcome["steps"] == 4 and outcome["usage"]["calls"] == 4 + int(repair_submission)
    assert len(validation_failures) == int(repair_submission)
    assert "claims" not in incoming_states[-1]
    tool_data = [obs["payload"]["data"] for obs in case_run.context["observations"]]
    wrote = next(data for data in tool_data if data.get("tool_name") == "files.write")
    read = next(data for data in tool_data if data.get("tool_name") == "files.read")
    exported = next(data for data in tool_data if data.get("tool_name") == "artifacts.export")
    raw = case_run.snapshot.read_bytes()
    actual_sha = hashlib.sha256(raw).hexdigest()
    assert actual_sha == wrote["sha256"] == read["sha256"] == exported["file_sha256"]["report.md"]
    assert actual_sha == outcome["artifact_ref"]["sha256"]
    assert read["text"] == raw.decode("utf-8") == outcome["artifact_text"]
    assert len(wrote["validated_claims"]) == 2
    assert "## Claim evidence" in outcome["artifact_text"]
