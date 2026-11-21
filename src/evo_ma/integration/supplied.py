"""Trusted team input receipts and same-group citation continuity."""
from hashlib import sha256

from evo_ma.agents.local_materials import local_material_context
from evo_ma.contracts import AgentContext, ArtifactRef, Observation, TaskInput, ToolResult, canonical_json


def receipt_digest(value):
    return sha256(canonical_json(value).encode()).hexdigest()


def pinned_read(gateway, task, raw):
    ref = ArtifactRef.model_validate(raw)
    name, text = next(iter(gateway.inspect(ref, task.scope_id).items()))
    token = receipt_digest([task.run_id, task.task_id, task.scope_id, raw])[:24]
    request_id = "input-read-" + token
    result = ToolResult(request_id=request_id, ok=True, data={"tool_name": "files.read",
        "path": name, "title": name, "text": text, "sha256": ref.sha256,
        "artifact_ref": raw, "size": len(text.encode()), "truncated": False})
    return Observation(type="tool", status="success", request_id=request_id,
                       evidence_event_ids=["input-bytes-" + token], payload=result.model_dump(mode="json"))


def sources(task, observations, goal):
    context = AgentContext(observations=observations, scenario={"supplied_assignment": goal})
    prepared = local_material_context(task, context)
    return [obs.model_dump(mode="json") for obs in prepared.observations
            if obs.payload.get("data", {}).get("tool_name") == "task.material"]


def prior_sources(store, gateway, run_id, scope, goal, options):
    state = store.load(run_id)
    root = state["tasks"][state["root_task_id"]]
    earlier = state.get("team_options", {})
    if (state.get("scenario", {}).get("scope_id") != scope or state["status"] != "DONE"
            or earlier.get("source_mode") != "local_only" or root["input"]["goal"] != goal
            or root["input"]["acceptance"] != options.get("acceptance", [])
            or earlier.get("materials", {}) != options.get("materials", {})
            or len(root["artifact_refs"]) != 1):
        raise ValueError("Prior submission must be a completed single-report delivery in this group with the same assignment and materials.")
    ref = root["artifact_refs"][0]
    manifest = state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]
    if manifest["ref"] != ref or scope not in manifest["scopes"] or manifest.get("owner_agent") != "researcher":
        raise ValueError("Expected the exact Researcher delivery in this group.")
    gateway.inspect(ref, scope)
    author = state["tasks"][manifest["source_task_id"]]
    task = TaskInput.model_validate(author["input"])
    if task.run_id != run_id or task.scope_id != scope or task.assigned_agent != "researcher" or ref not in author["artifact_refs"]:
        raise ValueError("The report has no bound Researcher source task.")
    return sources(task, author["observations"], goal)
