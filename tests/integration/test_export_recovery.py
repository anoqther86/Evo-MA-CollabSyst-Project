"""An incomplete export must identify real staging work without publishing a partial package."""
import json

import pytest

from evo_ma.config import Settings
from evo_ma.contracts import AgentContext, AgentServices, BoundToolRequest, Observation, TaskInput
from evo_ma.integration.coder import TeamCoder
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.providers import MockModelClient


def test_scoped_export_identifies_missing_input_and_distinguishes_seed_from_runtime(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    seed = gateway.supplied_file("clinic", "group:clinic", "guidelines.txt", "Retain case.", "source")
    foreign = gateway.supplied_file("other", "group:other", "roster.json", "private records", "source")
    task = TaskInput(run_id="clinic", task_id="pack", assigned_agent="coder", scope_id="group:clinic", inputs=[seed],
        goal="Package pulse.py, the supplied guidelines and an initial empty roster.json. The program creates session.log on use.")
    gateway.bind_task(task)
    def call(name, **kwargs):
        return gateway.execute(BoundToolRequest(run_id=task.run_id, task_id=task.task_id, request_id="request",
            caller="coder", scope_id=task.scope_id, tool_name=name, arguments=kwargs))
    assert call("files.write", path="pulse.py", content="print('Hello')", mode="create").ok
    assert call("files.read", artifact_ref=seed).ok
    paths = ["pulse.py", "guidelines.txt", "roster.json", "session.log"]
    failed = call("artifacts.export", paths=paths)
    assert not failed.ok and failed.error.recoverable and not failed.artifact_refs
    info = failed.data["export_recovery"]
    assert info["staged_paths"] == ["pulse.py"] and info["missing_paths"] == paths[1:]
    assert info["assigned_candidates"] == {"guidelines.txt": [seed]}
    assert foreign["artifact_id"] not in json.dumps(info)
    observation = Observation(request_id="request", type="tool", status="error",
        payload=failed.model_dump(), evidence_event_ids=["observed"])
    class Correct(MockModelClient):
        def generate_json(self, messages, schema, budget):
            retry = messages[-1]["content"]["tool_recovery"]
            assert retry["missing_paths"] == paths[1:] and retry["assigned_candidates"] == {"guidelines.txt": [seed]}
            return super().generate_json(messages, schema, budget)
    correction = {"kind": "tool", "payload": {"tool_name": "artifacts.import",
        "arguments": {"artifact_ref": "ref1", "destination": "."}}}
    reply = TeamCoder().step(task, AgentContext(observations=[observation]),
                             AgentServices(model=Correct([correction]), tool_catalog=gateway.catalog("coder")))
    assert reply.kind == "tool" and call(reply.payload.tool_name, **reply.payload.arguments).ok
    assert call("files.write", path="roster.json", content="[]", mode="create").ok
    final = call("artifacts.export", paths=paths[:3])
    assert final.ok and final.data["paths"] == paths[:3] and len(final.artifact_refs) == 3
    assert gateway.inspect(final.artifact_refs[2], task.scope_id) == {"roster.json": "[]"}


@pytest.mark.parametrize("paths", [[], ["notes.txt", "missing.tsv"]])
def test_unchanged_export_escalates_once_with_actual_missing_file(tmp_path, paths):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("edit"), "offline")
    def tool(name, **args):
        return {"kind": "tool", "payload": {"tool_name": name, "arguments": args}}
    retry = tool("artifacts.export", paths=list(reversed(paths)))
    answer = sessions.post("edit", "Package the delivery.", run_id="package", options={"scripts": {"coordinator": [
        tool("files.write", path="notes.txt", content="Existing notes.", mode="create"),
        tool("artifacts.export", paths=paths), retry, retry]}})
    assert answer["status"] == "BLOCKED"
    state = sessions.engine.snapshot("package")
    failures = [r for r in state["requests"].values() if r["type"] == "tool" and r["payload"]["tool_name"] == "artifacts.export"]
    assert len(failures) == 1 and len([e for e in state["events"] if e["type"] == "unchanged_export_retry"]) == 1
    assert ("missing.tsv" if paths else "No package files") in state["tasks"][state["root_task_id"]]["error"]


def test_retry_admitted_after_real_file_creation(tmp_path):
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("repairs"), "offline")
    def tool(name, **args):
        return {"kind": "tool", "payload": {"tool_name": name, "arguments": args}}
    request = tool("artifacts.export", paths=["identifiers.tsv"])
    answer = sessions.post("repairs", "Prepare identifiers.", run_id="rows", options={"scripts": {"coordinator": [
        request, request, tool("files.write", path="identifiers.tsv", mode="create", content="id\n"),
        request, {"kind": "submit", "payload": {"result_type": "answer", "summary": "Prepared identifiers.",
                                              "artifact_refs": [], "evidence_event_ids": []}}]}})
    assert answer["status"] == "DONE"
    state = sessions.engine.snapshot("rows")
    exports = [r["result"] for r in state["requests"].values() if r["payload"].get("tool_name") == "artifacts.export"]
    assert [r["ok"] for r in exports] == [False, True]
