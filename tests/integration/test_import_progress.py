from evo_ma.config import Settings
from evo_ma.contracts import TaskInput
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.scenarios import build_scenario
from test_team_gateway import call, task


def states(receipt):
    return {row["path"]: row["state"] for row in receipt.data["staging_progress"]["assigned_files"]}


def test_import_receipt_verifies_each_assigned_version_at_its_actual_destination(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    scope = "group:equipment"
    label = gateway.supplied_file("a", scope, "src/label.py", "units = 8", "prior")
    index = gateway.supplied_file("a", scope, "station-layout.json", "{}", "prior")
    gateway.supplied_file("b", "group:private", "private.txt", "private", "prior")
    member = task(refs=[label, index])
    gateway.bind_task(member)
    def stage(ref, destination="."):
        return call(gateway, member, "artifacts.import", {"artifact_ref": ref, "destination": destination})
    first = stage(label)
    assert first.ok and first.data["created_paths"] == ["src/label.py"]
    assert states(first) == {"src/label.py":"ready", "station-layout.json":"missing"}
    assert stage(label).data["created_paths"] == []
    assert states(stage(index)) == {"src/label.py":"ready", "station-layout.json":"ready"}
    assert call(gateway, member, "files.write", {"path":"src/label.py", "mode":"update",
        "expected_hash":label["sha256"], "content":"units = 12"}).ok
    conflict = stage(label)
    assert not conflict.ok and conflict.error.code == "VERSION_CONFLICT"
    assert states(conflict)["src/label.py"] == "modified"
    assert states(stage(label, "baseline")) == {"baseline/src/label.py":"ready", "baseline/station-layout.json":"missing"}
    local = call(gateway, member, "files.read", {"path":"src/label.py"})
    assert local.data["text"] == "units = 12"
    assert call(gateway, member, "files.delete", {"path":"src/label.py", "expected_hash":local.data["sha256"]}).ok
    assert stage(label).data["created_paths"] == ["src/label.py"]


def test_returning_author_stages_package_once_and_repeated_no_change_returns_to_lead(tmp_path):
    engine = TeamEngine(Settings(tmp_path))
    scene = build_scenario("observatory")
    scope = scene["scope_id"]
    def start(run, ancestry=()):
        engine.create(run_id=run, goal="Prepare the ephemeris kit.", scenario=scene, messages=[],
                      prior_artifacts=[], mode="offline", options={"source_mode":"local_only",
                      "retry_candidate_runs":list(ancestry)})
        runtime = engine._for_run(run)
        runtime.state = engine.snapshot(run)
        runtime._active_tools = runtime.tools
        return runtime
    original = start("initial")
    state = original.state
    brief = "Deliver the ephemeris kit"
    previous = original._new_task("coder", brief, scope, state["root_task_id"], [], [])
    inp = TaskInput.model_validate(previous["input"])
    original.tools.bind_task(inp)
    files = {"ephemeris.py":"print('sunrise')", "site-index.json":'{"latitude":0}'}
    for name, body in files.items():
        assert call(original.tools, inp, "files.write", {"path":name, "content":body}).ok
    refs = [entry.model_dump() for entry in call(original.tools, inp, "artifacts.export", {"paths":list(files)}).artifact_refs]
    for ref, name in zip(refs, files):
        state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"] = {"artifact_io":"gateway",
            "filename":name, "ref":ref, "scopes":[scope], "owner_agent":"coder", "source_task_id":inp.task_id}
    previous.update(artifact_refs=refs, status="BLOCKED")
    state["status"] = state["tasks"][state["root_task_id"]]["status"] = "FAILED"
    engine.store.save(state)

    retry = start("second", ["initial"])
    root = retry.state["tasks"][retry.state["root_task_id"]]
    author = retry._new_task("coder", brief, scope, root["input"]["task_id"], [], [])
    task_id = author["input"]["task_id"]
    retry._apply(author, {"kind":"accept", "payload":{}, "resume_state":{}})
    assert set(r["sha256"] for r in author["input"]["inputs"]) == set(r["sha256"] for r in refs)
    # Both are installed by the ordinary bound gateway, before a model spends a step.
    for _ in refs:
        assert retry._reconcile_children()
        request = retry.state["requests"][author["pending_request_id"]]
        assert request["payload"]["tool_name"] == "artifacts.import"
        retry._process_tool(request)
        assert request["result"]["ok"] and request["result"]["data"]["created_paths"]
    assert author["status"] == "READY" and author["step_seq"] == 0
    assert not author["artifact_refs"] and not author.get("formal_review")
    assert all(row["state"] == "ready" for row in request["result"]["data"]["staging_progress"]["assigned_files"])
    assert not retry._reconcile_children()
    # The same successful re-import gets one corrective observation, then a bounded stop.
    for _ in range(2):
        retry._apply(author, {"kind":"tool", "resume_state":{}, "payload":{"tool_name":"artifacts.import",
            "arguments":{"artifact_ref":refs[0], "destination":"."}}})
        retry._process_tool(retry.state["requests"][author["pending_request_id"]])
    assert author["status"] == "BLOCKED"
    assert any(o["payload"].get("code") == "IMPORT_MADE_NO_CHANGE" for o in author["observations"])
    assert retry._reconcile_children()
    assert any(o["payload"].get("task_id") == task_id and "repeated import" in o["payload"]["error"]
               for o in root["observations"] if o["type"] == "child" and o["status"] == "error")
