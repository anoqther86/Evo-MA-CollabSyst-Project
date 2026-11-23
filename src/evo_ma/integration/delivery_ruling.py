"""Resolve a Leader's proposed release that conflicts with an independent document finding."""
from copy import deepcopy

from .acceptance_recovery import dispatch_owner_edit
from .review_ledger import dispatch_reread


def consult(engine, root, gaps, requester_id):
    scope = root["input"]["scope_id"]
    disputed = [row for row in gaps if row["status"] == "revise" and row.get("origin")]
    if not disputed or engine.state.get("revision_workflow"):
        return False
    reviewers = [engine.state["tasks"].get(g["origin"], {}).get("input", {}) for g in disputed]
    if any(inp.get("task_kind") != "work" or inp.get("assigned_agent") != "reviewer"
           or inp.get("scope_id") != scope for inp in reviewers):
        return False
    history = [row for row in root.get("delivery_rulings", []) if row["requester_id"] == requester_id]
    actions = ["stop"]
    if sum(row["action"] == "repair" for row in history) < 2:
        actions.append("repair")
    if not any(row["action"] == "clarify" for row in history):
        actions.append("clarify")
    root_id = root["input"]["task_id"]
    binding = engine._event("leader_requested_review_findings", root_id, scope, findings=disputed)
    root["delivery_ruling_request"] = {"review_task_id":binding, "requester_id":requester_id,
        "round":len(history)+1,"actions":actions,"goal":root["input"]["goal"],
        "current_requirements":list(root["input"]["acceptance"]), "decisions":deepcopy(disputed)}
    root.update(status="READY", wait_for=[])
    return True


def resolve(engine, root, reply):
    request = root.pop("delivery_ruling_request")
    scope = root["input"]["scope_id"]
    root_id = root["input"]["task_id"]
    current = next((m["message_id"] for m in reversed(engine.state["messages"]) if m["sender"] == "human"
                    and m["scope_id"] == scope and not m["message_id"].startswith("history-")), None)
    if current != request["requester_id"] or root["input"]["acceptance"] != request["current_requirements"]:
        root["status"] = "READY"
        return
    ruling = (reply.get("resume_state") or {}).get("leader_review_ruling") or {}
    reason = str(ruling.get("reason") or "").strip()[:700]
    action = ruling.get("action")
    if (reply["kind"] != "submit" or not reason or action not in request["actions"]
            or ruling.get("review_task_id") != request["review_task_id"]):
        action, reason = "stop", "No valid Leader decision on the outstanding review."
    findings = request["decisions"]
    record = {"action":action, "reason":reason, "requester_id":current, "findings":findings}
    root.setdefault("delivery_rulings", []).append(record)
    engine._event("leader_review_disposition", root_id, scope, **record)
    if action == "repair" and dispatch_owner_edit(engine, root, findings, current):
        return
    if action == "clarify":
        questions = [{**g,"status":"reread","detail":g["detail"] + " Leader's question: " + reason
                      + " Identify the unmet requirement or record an optional concern as pass_with_notes."}
                     for g in findings]
        if dispatch_reread(engine, root, questions, current):
            return
    detail = " | ".join((g.get("name") or g["ref"]["artifact_id"]) + ": " + g["detail"] for g in findings)
    message = "The Leader stopped delivery with unresolved review findings. " + reason + " Outstanding: " + detail[:1200]
    root["summary"] = message
    engine._finish(root, "BLOCKED", message)
