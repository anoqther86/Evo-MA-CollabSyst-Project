"""Cross-file executable deliveries must be verified and reviewed as one snapshot."""

import hashlib
import json

import pytest

from evo_ma.agents.reviewer.code_review import CodeReviewer, evidence
from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, Observation, RoleExecutionRequest, TaskInput
from evo_ma.integration.coder import TeamCoder
from evo_ma.integration.coordinator import ModelCoordinator, ModelPersona, _bind_payload
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.team import TeamBackend, build_team_registry
from evo_ma.providers import MockModelClient


@pytest.mark.parametrize("runner_configured", [False, True])
def test_coordinator_sees_actual_team_capabilities_without_acquiring_them(tmp_path, runner_configured):
    class Runner:
        isolation_verified = True
        verification_id = "configured-test-runner"

        def run_snapshot(self, request, files):
            raise AssertionError("This step makes a planning decision only")

    class Planner(MockModelClient):
        def generate_json(self, messages, schema, budget):
            packet = json.loads(messages[-1]["content"])
            assert packet["scenario"]["formal_review_enabled"]
            access = packet["scenario"]["team_tool_access"]
            assert ("code.test" in access["reviewer"]) == runner_configured
            assert ("code.run" in access["coder"]) == runner_configured
            assert "code.test" not in packet["available_tools"] and "code.run" not in access["reviewer"]
            assert "Operating-system code execution is unavailable" not in messages[0]["content"]
            return super().generate_json(messages, schema, budget)

    task = TaskInput(task_id="lead", assigned_agent="coordinator", run_id="check", scope_id="group:team",
                     goal="Verify and deliver the software.")
    context = AgentContext(scenario={"formal_review_enabled": True, "team_tool_access": {"fake": ["code.run"]}})
    backend = TeamBackend(build_team_registry(ModelCoordinator(), ModelPersona()),
                          Planner([{"kind": "submit", "payload": {"result_type": "answer", "summary": "Test.",
                                    "artifact_refs": [], "evidence_event_ids": []}}]),
                          PhaseToolGateway(tmp_path, code_runner=Runner() if runner_configured else None), mode="mock")
    result = backend.run_role(RoleExecutionRequest(execution_id="step", step_seq=1, revision=0, task=task,
                                                   context=context))
    assert result.ok, result.error


def file(name, text, media):
    return ArtifactRef(artifact_id=name, version=1,
                       sha256=hashlib.sha256(text.encode()).hexdigest(), media_type=media)


def receipt(request, name, **data):
    return Observation(type="tool", status="success", request_id=request, evidence_event_ids=["evt-" + request],
                       payload={"request_id": request, "ok": True, "data": {"tool_name": name, **data}})


def test_formal_reviewer_runs_its_own_suite_on_complete_submission():
    files = [(file("code", "print(1)", "text/x-python"), "print(1)"),
             (file("settings", "42", "application/json"), "42")]
    refs = [ref.model_dump(mode="json") for ref, _ in files]
    task = TaskInput(run_id="local", task_id="qa", scope_id="group:team", assigned_agent="reviewer",
                     task_kind="review", goal="Check the calculation", inputs=refs)
    context = AgentContext(observations=[receipt("read-" + ref.artifact_id, "files.read",
        artifact_ref=ref.model_dump(mode="json"), text=text) for ref, text in files])
    reviewer = CodeReviewer(snapshot_tests=True)
    services = AgentServices(model=MockModelClient([]), tool_catalog=["files.read", "code.test"])
    action = reviewer.step(task, context, services)
    assert action.payload.arguments == {"artifact_refs": refs, "suite": "public"}
    partial = receipt("qa", "code.test", artifact_refs=refs[:1], exit_code=0, passed=True,
                      sandbox_verification_id="verified", tests_run=3)
    context.observations.append(partial)
    assert not evidence(task, context, snapshot_tests=True)["passed"]
    # An infrastructure error, wrong snapshot or empty suite must not spin or pass.
    assert reviewer.step(task, context, services).payload.verdict == "blocked"
    complete = receipt("qa-full", "code.test", artifact_refs=refs, exit_code=1, passed=False,
                       sandbox_verification_id="verified", tests_run=3)
    context.observations[-1] = complete
    state = evidence(task, context, snapshot_tests=True)
    assert state["attempted"] == state["failed"] == state["code_expected"]
    assert not state["passed"]


def test_coder_binds_aliases_and_rejects_an_untested_data_dependency():
    refs = [file("code", "print(1)", "text/x-python"), file("settings", "42", "application/json")]
    task = TaskInput(run_id="local", task_id="dev", scope_id="group:team", assigned_agent="coder",
                     goal="Deliver code and its settings", inputs=refs)
    submit = {"kind": "submit", "payload": {"result_type": "code", "summary": "Tested",
              "artifact_refs": ["ref1", "ref2"], "evidence_event_ids": ["evt-unit"]}}
    test = {"kind": "tool", "payload": {"tool_name": "code.test",
            "arguments": {"artifact_refs": ["ref1", "ref2"], "suite": "public"}}}
    services = AgentServices(model=MockModelClient([test, submit, submit]), tool_catalog=["code.test"])
    coder, context = TeamCoder(), AgentContext()
    expected = [ref.model_dump(mode="json") for ref in refs]
    assert coder.step(task, context, services).payload.arguments["artifact_refs"] == expected
    for snapshot in (expected[:1], expected):
        context.observations = [receipt("unit", "code.test", artifact_refs=snapshot, exit_code=0,
            passed=True, sandbox_verification_id="verified", tests_run=2)]
        if snapshot != expected:
            with pytest.raises(ValueError, match="code.test"):
                coder.step(task, context, services)
        else:
            assert coder.step(task, context, services).payload.artifact_refs == refs


def test_bound_ids_resolve_only_current_unambiguous_versions_across_reference_fields():
    source = file("input-unique", "source", "text/x-python").model_dump()
    v1 = file("export-stable", "first", "text/x-python").model_dump()
    v2 = {**file("export-stable", "second", "text/x-python").model_dump(), "version": 2}
    scope = {"ref1": source, "ref2": v1, "ref3": v2}
    selectors = ["input-unique", "export-stable", "export-stable@v1", "ref3", "elsewhere",
                 "export-stable@v3", v2]
    expected = [source, "export-stable", v1, v2, "elsewhere", "export-stable@v3", v2]
    for key in ("ref", "artifact_ref"):
        for selector, bound in zip(selectors, expected):
            result = _bind_payload("tool", {"arguments": {key: selector, "destination": "."}}, scope, {})
            assert result["arguments"] == {key: bound, "destination": "."}
    assert _bind_payload("tool", {"arguments": {"artifact_refs": selectors}}, scope, {})["arguments"] == {
        "artifact_refs": expected}
    for key in ("artifact_refs", "reviewed_artifacts", "input_refs"):
        assert _bind_payload("submit", {key: selectors}, scope, {})[key] == expected
    plan = {"items": [{"proposed_agent": "dev", "input_refs": selectors}]}
    assert _bind_payload("plan", plan, scope, {"dev": "coder"})["items"][0] == {
        "proposed_agent": "coder", "input_refs": expected}


def test_coder_rebinds_literal_id_after_failed_import_using_visible_current_version():
    ref = file("input-a3b4", "sample", "text/x-python")
    task = TaskInput(task_id="dev", assigned_agent="coder", run_id="check", scope_id="group:team",
                     goal="Stage the assigned executable.", inputs=[ref])
    failed = Observation(type="tool", status="error", request_id="failed-import", evidence_event_ids=["error-1"],
        payload={"request_id": "failed-import", "ok": False, "data": {"tool_name": "artifacts.import"},
                 "error": {"code": "TOOL_ERROR", "message": "Invalid reference.", "recoverable": False}})

    class Repair(MockModelClient):
        def generate_json(self, messages, schema, budget):
            packet = messages[-1]["content"]
            assert packet["tool_recovery"]["request_id"] == failed.request_id
            assert packet["available_refs"] == {"ref1": ref.model_dump()}
            return super().generate_json(messages, schema, budget)

    response = {"kind": "tool", "payload": {"tool_name": "artifacts.import",
                "arguments": {"artifact_ref": "input-a3b4", "destination": "."}}}
    result = TeamCoder().step(task, AgentContext(observations=[failed]),
                              AgentServices(model=Repair([response]), tool_catalog=["artifacts.import"]))
    assert result.payload.arguments == {"artifact_ref": ref.model_dump(), "destination": "."}
