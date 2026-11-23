"""Preserve one commissioned, already-written file before a timed checkpoint."""
import re
import time

from evo_ma.agents.requirements import requirement_fingerprint
from evo_ma.contracts import TaskInput

from .team_clock import remaining_for_action
from .work_orders import assigned_catalog


def written_candidate(state, ready):
    root = state["tasks"][state["root_task_id"]]
    scope = root["input"]["scope_id"]
    if not scope.startswith("group:"):
        return None
    owners = {}
    for product in root.get("customer_products", []):
        owners.setdefault(product["filename"], set()).add(product["owner"])
    existing = {(r.get("filename"), r.get("owner_agent")) for r in state["artifacts"].values()
                if r.get("artifact_io") == "gateway" and scope in r.get("scopes", [])}
    candidates = []
    for task in ready:
        inp = task["input"]
        if (inp["scope_id"] != scope or not task.get("accepted") or task["status"] != "READY"
                or task.get("revision_author") or task.get("review_of")):
            continue
        latest = {}
        for item in task.get("observations", []):
            request = state["requests"].get(item.get("request_id"), {})
            result = request.get("result") or {}
            if (item["type"] != "tool" or request.get("task_id") != inp["task_id"] or request.get("scope_id") != scope
                    or request.get("status") != "DONE" or not result.get("ok") or result != item["payload"]):
                continue
            data = result.get("data", {})
            path = data.get("path")
            if (owners.get(path) != {inp["assigned_agent"]} or (path, inp["assigned_agent"]) in existing
                    or not re.search(r"(?<![\w./-])" + re.escape(path) + r"(?![\w/-])", inp["goal"], re.I)):
                continue
            if data.get("tool_name") in {"files.write","files.delete"}:
                latest.pop(path, None)
                if (data["tool_name"] == "files.write" and data.get("requirements_fingerprint")
                        and data.get("sha256") and data.get("size", 0) > 0):
                    latest[path] = (task, data, item["request_id"])
        candidates.extend(latest.values())
    return candidates[0] if len(candidates) == 1 else None


def preserve(engine, ready):
    state = engine.state
    plan = state.get("team_options", {}).get("clock_plan") or {}
    reserve = plan.get("requester_reserve_s", 0.)
    if not reserve or state.get("checkpoint_export") or plan.get("prior_checkpoint_export"):
        return False
    now = time.time()
    window = state.get("completion_window") or {}
    end = min(now + 4., now + remaining_for_action(state,engine.store,now) - 2 * reserve / 3,
              window.get("expires", state["deadline_epoch"]))
    if end - now < .5:
        return False
    candidate = written_candidate(state, ready)
    if not candidate:
        return False
    task, data, write_id = candidate
    if window and (window["task_id"] != task["input"]["task_id"] or window["kind"] != "writer"):
        return False
    ctx = engine._context(task)
    inp = TaskInput.model_validate(task["input"])
    stamp = data["requirements_fingerprint"]
    if (requirement_fingerprint(inp,ctx) != stamp or "artifacts.export" not in assigned_catalog(engine.tools,inp,ctx)
            or time.time() >= end):
        return False
    proof = {"write_id":write_id,"task_id":inp.task_id,"path":data["path"],"sha256":data["sha256"],
             "requirement_version":task.get("requirement_version"),"requirements_fingerprint":stamp,"deadline":end}
    state["checkpoint_export"] = proof
    engine._event("checkpoint_export_requested", inp.task_id, inp.scope_id, **{k:v for k,v in proof.items() if k!="task_id"})
    engine._apply(task, {"kind":"tool","resume_state":task["resume_state"],
                         "payload":{"tool_name":"artifacts.export","arguments":{
                             "paths":[data["path"]],"expected_write_sha256":data["sha256"],
                             "expected_requirements":stamp,"checkpoint_deadline":end}}})
    engine._save()
    request = state["requests"].get(task.get("pending_request_id"), {})
    if request.get("type") == "tool" and request["payload"]["tool_name"] == "artifacts.export":
        proof["export_id"] = request["request_id"]
        engine._process_tool(request)
        receipt = request.get("result") or {}
        refs = receipt.get("artifact_refs", [])
        if (receipt.get("ok") and len(refs) == 1 and refs[0]["sha256"] == data["sha256"]
                and receipt["data"].get("requirements_fingerprint") == stamp):
            proof["ref"] = refs[0]
    engine._event("checkpoint_export_finished", inp.task_id, inp.scope_id, write_id=write_id, ref=proof.get("ref"))
    return True
