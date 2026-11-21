from copy import deepcopy
from pathlib import Path
import json

import pytest

from evo_ma.agents.local_materials import local_material_context
from evo_ma.config import Settings
from evo_ma.contracts import TaskInput
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario


ROSTER = Path(__file__).resolve().parents[2] / "fixtures/dev/team_roleb_final/01_role_initialization.md"


def test_gateway_binds_real_audit_to_written_bytes_and_rejects_changed_text(tmp_path):
    from evo_ma.contracts import AgentContext, BoundToolRequest, Observation, RoleExecutionRequest
    from evo_ma.integration.coordinator import ModelCoordinator, ModelPersona
    from evo_ma.integration.gateway import PhaseToolGateway
    from evo_ma.integration.team import TeamBackend, build_team_registry
    from evo_ma.providers import MockModelClient
    step = ROSTER.parents[3] / "docs/reports/course_final_transfer/oral-history/researcher/step-01"
    fixture = json.loads((step / "public/input.json").read_bytes())
    task = TaskInput.model_validate(fixture["task"])
    context = AgentContext.model_validate(fixture["context"])
    registry = build_team_registry(ModelCoordinator(), ModelPersona(), source_mode="local_only")
    gateway = PhaseToolGateway(tmp_path, local_policy_hash=registry.resolve("researcher").evidence_policy_hash)
    model = MockModelClient([json.loads(p.read_bytes())["content"] for p in sorted(step.glob("call-*-result.json"))])
    result = TeamBackend(registry, model, gateway, mode="mock").run_role(
        RoleExecutionRequest(execution_id="author-step", step_seq=1, revision=0, task=task, context=context))
    assert result.ok and result.reply.kind == "tool", result
    args = result.reply.payload.arguments
    context.resume_state = result.reply.resume_state
    gateway.bind_task(task, context=context)
    def write(text, mode="write", **kwargs):
        return gateway.execute(BoundToolRequest(request_id="write", run_id=task.run_id, task_id=task.task_id,
            scope_id=task.scope_id, caller="researcher", tool_name="files.write",
            arguments={**args, "content": text, "mode": mode, **kwargs}))
    assert not write(args["content"] + " Additional assertion.").ok
    receipt = write(args["content"])
    assert receipt.ok, receipt
    assert receipt.data["validated_proposal_audit"]["report_sha256"] == receipt.data["sha256"]
    assert write(args["content"]).error.code == "VERSION_CONFLICT"
    assert write(args["content"], "update", expected_hash=receipt.data["sha256"]).error.code == "VERSION_CONFLICT"
    context.observations.append(Observation(type="tool", status="success", request_id=receipt.request_id,
        evidence_event_ids=["ack-write"], payload=receipt.model_dump(mode="json")))
    gateway.bind_task(task, context=context)
    assert write(args["content"], "update", expected_hash="a"*64).error.code == "VERSION_CONFLICT"
    assert write(args["content"], "update", expected_hash=receipt.data["sha256"]).ok


def test_duplicate_failed_writes_stop_the_owner_and_leave_both_receipts(tmp_path):
    engine = TeamEngine(Settings(data_dir=tmp_path))
    scenario = build_scenario("retry", "newsroom", roster=ROSTER)
    engine.create(run_id="duplicates", goal="Write a report.", scenario=scenario, messages=[], prior_artifacts=[],
                  mode="offline", options={"source_mode": "local_only", "author": "researcher"})
    runtime = engine._for_run("duplicates")
    runtime.state = engine.snapshot("duplicates")
    runtime._active_tools = runtime.tools
    task = runtime.state["tasks"][runtime.state["root_task_id"]]
    task["accepted"] = True
    reply = {"kind": "tool", "resume_state": {}, "payload": {"tool_name": "files.write",
             "arguments": {"path": "brief.md", "content": "Untested.", "mode": "invalid"}}}
    for expected in ("READY", "BLOCKED"):
        runtime._apply(task, deepcopy(reply))
        runtime._process_tool(runtime.state["requests"][task["pending_request_id"]])
        assert task["status"] == expected
    assert len([q for q in runtime.state["requests"].values() if not q["result"]["ok"]]) == 2
    assert "use update" in task["error"]


def test_pinned_reviewer_only_sees_candidate_as_document_and_authentic_sources(tmp_path):
    engine = TeamEngine(Settings(data_dir=tmp_path))
    scenario = build_scenario("evidence", "newsroom", roster=ROSTER)
    opts = {"source_mode": "local_only", "materials": {"note.txt": "From the register:\r\narrival is 16:00.\r\n"},
            "acceptance": ["Name the arrival time."], "author": "researcher", "review": True}
    goal = "Tell the reader when the boat arrives."
    def create(run_id, options):
        engine.create(run_id=run_id, goal=goal, scenario=scenario, messages=[], prior_artifacts=[],
                      mode="offline", options=options)
        runtime = engine._for_run(run_id)
        runtime.state = engine.snapshot(run_id)
        return runtime, runtime.state["tasks"][runtime.state["root_task_id"]]

    runtime, author = create("first", opts)
    assert not any(v.startswith("search.") for v in runtime.tools.catalog("researcher"))
    author_input = TaskInput.model_validate(author["input"])
    ctx = local_material_context(author_input, runtime._context(author))
    original_sources = [obs for obs in ctx.observations if obs.payload["data"]["tool_name"] == "task.material"]
    assert {obs.payload["data"]["text"] for obs in original_sources} == {goal, opts["materials"]["note.txt"]}
    empty = {"result_type": "research", "artifact_refs": [], "summary": "Claimed delivery.", "evidence_event_ids": []}
    with pytest.raises(ValueError, match="newly exported"):
        runtime._submit(author, empty)
    with pytest.raises(ValueError, match="by this author"):
        runtime._submit(author, {**empty, "artifact_refs": [author_input.inputs[0].model_dump()]})
    # Exercise normal bound export and dispatcher review creation. This is a
    # byte/provenance test; it supplies no simulated audit or model verdict.
    from evo_ma.contracts import BoundToolRequest
    request = dict(request_id="export", run_id=author_input.run_id, task_id=author_input.task_id,
                   scope_id=author_input.scope_id, caller="researcher")
    runtime.tools.bind_task(author_input)
    def call(name, args):
        return runtime.tools.execute(BoundToolRequest(**request, tool_name=name, arguments=args))
    assert call("files.write", {"path": "report.md", "content": "The boat arrives at 16:00."}).ok
    export = call("artifacts.export", {"paths": ["report.md"]})
    ref = export.artifact_refs[0].model_dump()
    runtime.state["artifacts"][f"{ref['artifact_id']}:1"] = {"ref": ref, "scopes": [author_input.scope_id],
        "owner_agent": "researcher", "source_task_id": author_input.task_id, "artifact_io": "gateway"}
    runtime._submit(author, {"result_type": "research", "artifact_refs": [ref], "summary": "Boat arrival reported",
                             "evidence_event_ids": [x.evidence_event_ids[0] for x in original_sources]})
    reviewer = runtime.state["tasks"][author["review_task_id"]]
    assert reviewer["input"]["goal"] == goal and reviewer["input"]["acceptance"] == opts["acceptance"]
    ctx2 = local_material_context(TaskInput.model_validate(reviewer["input"]), runtime._context(reviewer))
    assert {ob.payload["data"]["url"] for ob in ctx2.observations if ob.payload["data"]["tool_name"] == "task.material"} == {ob.payload["data"]["url"] for ob in original_sources}
    assert reviewer["input"]["inputs"] == [ref]
    returned = deepcopy(author)
    returned["observations"].append({"request_id": "qa-return", "type": "review", "status": "error",
        "payload": {"verdict": "changes_requested", "reviewed_artifacts": [ref]}, "evidence_event_ids": []})
    with pytest.raises(ValueError, match="these exact report bytes"):
        runtime._submit(returned, {**empty, "artifact_refs": [ref]})
    author["status"] = runtime.state["status"] = "DONE"
    runtime._save()
    control = {k: v for k, v in opts.items() if k not in {"author", "review"}}
    control.update(report={"name": "amended.md", "text": "Arrival was logged."}, source_run_id="first")
    negative, review = create("second", control)
    task = TaskInput.model_validate(review["input"])
    assert task.task_kind == "review" and task.assigned_agent == "reviewer" and len(task.inputs) == 1
    assert task.inputs[0].sha256 != ref["sha256"]
    ctx = negative._context(review)
    bound = local_material_context(task, ctx)
    assert [ob for ob in bound.observations if ob.payload["data"]["tool_name"] == "task.material"] == original_sources
    # A copied or edited old observation cannot enter review by asserting a URL.
    forged = deepcopy(ctx)
    forged.scenario.pop("delivered_source_receipts")
    assert all(ob.payload["data"]["tool_name"] != "task.material" for ob in local_material_context(task, forged).observations)
    with pytest.raises(ValueError, match="same assignment"):
        create("changed", {**control, "materials": {"note.txt": "Different."}})
