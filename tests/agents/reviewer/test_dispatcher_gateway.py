"""Formal Reviewer in the normal mock controller, with actual artifact file I/O.

The model is fixed and code is trusted test code. This does not claim real LLM
quality or production per-agent isolation.
"""

import hashlib

import pytest

from evo_ma.agents.reviewer import ReviewerAgent
from evo_ma.contracts import AgentServices, ArtifactRef, ToolResult
from evo_ma.providers.mock import MockModelClient
from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.fakes import FakeSandboxBackend
from evo_ma.runtime.registry import default_registry


class FileGateway:
    real_artifacts = True

    def __init__(self, directory):
        self.directory = directory
        self.calls = []
        self.ref = None

    def execute(self, request):
        self.calls.append(request)
        if request.tool_name == "artifacts.export":
            assert request.caller == "coder"
            content = (self.directory / "answer.md").read_bytes()
            (self.directory / "exported.md").write_bytes(content)
            self.ref = ArtifactRef(artifact_id="local-report", version=1,
                                   sha256=hashlib.sha256(content).hexdigest(), media_type="text/markdown")
            return ToolResult(request_id=request.request_id, ok=True, artifact_refs=[self.ref],
                              data={"tool_name": request.tool_name})
        assert request.tool_name == "files.read" and request.caller == "reviewer"
        assert request.arguments["artifact_ref"] == self.ref.model_dump(mode="json")
        content = (self.directory / "exported.md").read_bytes()
        assert hashlib.sha256(content).hexdigest() == self.ref.sha256
        return ToolResult(request_id=request.request_id, ok=True,
                          data={"tool_name": request.tool_name, "artifact_ref": self.ref.model_dump(mode="json"),
                                "text": content.decode()})


def reviewer_services(request):
    task, context = request.task, request.context
    if task.assigned_agent != "reviewer":
        return AgentServices(model=MockModelClient())
    if context.phase == "offer":
        reply = {"kind": "accept", "payload": {}}
    elif not context.observations:
        reply = {"kind": "tool", "payload": {"tool_name": "files.read", "arguments": {
            "artifact_ref": task.inputs[0].model_dump(mode="json")}}}
    else:
        events = context.observations[-1].evidence_event_ids
        reply = {"kind": "submit", "payload": {"result_type": "review", "summary": "Document content checked.",
                 "artifact_refs": [], "evidence_event_ids": events, "verdict": "pass", "issues": [],
                 "reviewed_artifacts": [ref.model_dump(mode="json") for ref in task.inputs]},
                 "resume_state": {"review_checks": [{"criterion": criterion, "evidence_event_ids": events}
                                                       for criterion in task.acceptance]}}
    reply["task_id"] = task.task_id
    return AgentServices(model=MockModelClient([reply]), tool_catalog=["files.read", "artifacts.export"])


def test_dispatcher_routes_real_export_and_reviews_actual_current_document(tmp_path):
    (tmp_path / "answer.md").write_text("The validated result is 42.\n", encoding="utf-8")
    gateway = FileGateway(tmp_path)
    spec = {"mode": "mock", "goal": "Produce and review the document", "assigned_agent": "coder",
            "review": True, "acceptance": ["The document states the validated result."],
            "scripts": {"coder": [
                {"kind": "tool", "payload": {"tool_name": "artifacts.export", "arguments": {"paths": ["answer.md"]}}},
                {"kind": "submit", "payload": {"result_type": "code", "summary": "Document ready.",
                 "artifact_refs": "$OBSERVATION_ARTIFACTS", "evidence_event_ids": []}},
            ]}}
    registry = default_registry(spec["scripts"])
    registry.register("reviewer", ReviewerAgent(), replace=True)
    runtime = Dispatcher(tmp_path / "state", registry=registry, tools=gateway,
                         sandbox=FakeSandboxBackend(registry, services_factory=reviewer_services))
    runtime.create_run(spec, "local-document")
    result = runtime.advance("local-document")
    assert result["status"] == "DONE"
    assert result["mode"] == "mock" and result["grading"] == "ungraded"
    state = runtime.store.load("local-document")
    work = state["tasks"][state["root_task_id"]]
    review = state["tasks"][work["review_task_id"]]
    assert review["input"]["inputs"] == work["artifact_refs"] == [gateway.ref.model_dump(mode="json")]
    manifest, = state["artifacts"].values()
    assert manifest["artifact_io"] == "gateway"
    assert manifest["scopes"] == ["group:default"] and manifest["owner_agent"] == "coder"
    assert [request.tool_name for request in gateway.calls] == ["artifacts.export", "files.read"]
    assert all(request.scope_id == "group:default" for request in gateway.calls)
    assert (tmp_path / "exported.md").read_text() == "The validated result is 42.\n"
    assert review["observations"][0]["payload"]["data"]["text"] == "The validated result is 42.\n"
    assert not any(event["type"] == "invalid_reply" for event in state["events"])


def process_export(tmp_path, gateway, existing=None):
    runtime = Dispatcher(tmp_path)
    runtime.create_run({"goal": "Export a local document", "assigned_agent": "coder"}, "export")
    runtime._active_tools = gateway
    if existing:
        runtime.state["artifacts"].update(existing)
    task = runtime.state["tasks"][runtime.state["root_task_id"]]
    runtime._apply(task, {"kind": "tool", "resume_state": {}, "payload": {
        "tool_name": "artifacts.export", "arguments": {"paths": ["answer.md"]}}})
    request = runtime.state["requests"][task["pending_request_id"]]
    runtime._process_tool(request)
    return runtime, request


def test_default_gateway_keeps_legacy_mock_export(tmp_path):
    class LegacyGateway:
        real_artifacts = False

        def execute(self, request):
            raise AssertionError("Legacy artifacts.export must remain the mock implementation")

    runtime, request = process_export(tmp_path, LegacyGateway())
    assert request["status"] == "DONE"
    manifest, = runtime.state["artifacts"].values()
    assert manifest["content"] == "MOCK artifact: answer.md"
    assert "artifact_io" not in manifest


@pytest.mark.parametrize("conflict", ["hash", "scope", "owner", "older-owner"])
def test_gateway_export_cannot_overwrite_artifact_identity_or_scope(tmp_path, conflict):
    old_ref = ArtifactRef(artifact_id="existing", version=1, sha256="a" * 64, media_type="text/markdown")
    new_ref = old_ref.model_copy(update={"sha256": "b" * 64} if conflict == "hash" else
                                  {"version": 2} if conflict == "older-owner" else {})
    fresh_ref = ArtifactRef(artifact_id="fresh", version=1, sha256="f" * 64, media_type="text/markdown")
    existing = {"existing:1": {"ref": old_ref.model_dump(mode="json"),
                              "scopes": ["private:coder"] if conflict == "scope" else ["group:default"],
                              "owner_agent": "researcher" if conflict in {"owner", "older-owner"} else "coder"}}

    class ConflictingGateway:
        real_artifacts = True

        def execute(self, request):
            return ToolResult(request_id=request.request_id, ok=True, artifact_refs=[fresh_ref, new_ref])

    runtime, request = process_export(tmp_path, ConflictingGateway(), existing)
    assert request["status"] == "FAILED"
    assert runtime.state["artifacts"] == existing  # no partially registered fresh ref


@pytest.mark.parametrize("variant", ["failure", "truncated", "wrong-request"])
def test_gateway_bad_receipt_registers_no_artifact(tmp_path, variant):
    class BadReceiptGateway:
        real_artifacts = True

        def execute(self, request):
            return ToolResult(request_id="other" if variant == "wrong-request" else request.request_id,
                              ok=variant != "failure", truncated=variant == "truncated",
                              error={"code": "TOOL_ERROR", "message": "Export failed."} if variant == "failure" else None,
                              artifact_refs=[ArtifactRef(artifact_id="bad", version=1, sha256="d" * 64, media_type="text/markdown")])

    runtime, request = process_export(tmp_path, BadReceiptGateway())
    assert request["status"] == "FAILED"
    assert runtime.state["artifacts"] == {}
