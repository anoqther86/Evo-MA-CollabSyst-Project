"""Bound recovery by the current commission, published versions and decisions."""
from hashlib import sha256
import json

from .customer_products import declarations, product_status
from .review_ledger import latest_product_reviews


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _orders(kind, payload, manifest):
    rows = payload.get("items", []) if kind == "plan" else [payload]
    orders = []
    for row in rows:
        owner = row.get("proposed_agent", row.get("target_agent"))
        goal = " ".join(row.get("goal", "").lower().split())
        criteria = sorted(" ".join(s.lower().split()) for s in row.get("acceptance", []))
        filenames = sorted(x["filename"] for x in manifest if x["filename"].lower() in goal)
        # Keep a materially different instruction or set of evidence eligible for recovery.
        orders.append([owner, filenames, goal if len(rows) == 1 else "", criteria, sorted(r["sha256"] for r in row.get("input_refs", [])),
                       row.get("work_order")])
    return sorted(_digest(order) for order in orders)


def inventory(state, task):
    scope = task["input"]["scope_id"]
    refs = [r["ref"] for r in state["artifacts"].values() if scope in r.get("scopes", []) and r.get("ref")]
    products, missing = product_status(state, task, refs)
    reviews = latest_product_reviews(state, scope, [r for values in products.values() for r in values])
    return products, missing, reviews


def failed_child_inventory(state, parent, typ, status, payload):
    if (typ != "child" or status != "error" or parent.get("input", {}).get("task_id") != state.get("root_task_id")
            or not declarations(state, parent)):
        return payload
    products, missing, reviews = inventory(state, parent)
    return {**payload, "delivery_inventory":{
        "missing_products":missing, "submitted_products":products,
        "latest_file_decisions":[{"ref":row["ref"], "verdict":row["verdict"], "reason":row.get("reason", "")}
                                 for _,row in reviews.values()]}}


def checkpoint(engine, task, kind, payload, resume):
    state = engine.state
    if task["input"]["task_id"] != state["root_task_id"] or not (manifest := declarations(state, task)):
        return False
    children = [state["tasks"][key] for key in task["children"]]
    failed = [c for c in children if c["status"] in {"BLOCKED", "TIMED_OUT", "FAILED"}]
    if not failed or not (orders := _orders(kind, payload, manifest)):
        return False
    scope = task["input"]["scope_id"]
    products, missing, reviews = inventory(state, task)
    versions = {label: sorted({r["sha256"] for r in values}) for label, values in products.items()}
    decisions = sorted((row["ref"]["sha256"], row["verdict"], row.get("reason", "")) for _,row in reviews.values())
    prerequisites = set()
    for child in children:
        if child["status"] == "DONE":
            prerequisites.update(r["sha256"] for r in child.get("artifact_refs", []))
            if child.get("assessment_assignment") and child.get("summary"):
                prerequisites.add(_digest(child["summary"]))
    evidence = _digest([versions, decisions, sorted(prerequisites), task.get("requirement_version"), manifest])
    key = _digest([evidence, orders])
    earlier = sum(e["type"] == "delivery_recovery_checkpoint" and e["scope_id"] == scope and
                  e["data"].get("key") == key for e in state["events"])
    ev = engine._event("delivery_recovery_checkpoint", task["input"]["task_id"], scope, key=key,
                       progress=evidence, missing=missing, available=[k for k,v in versions.items() if v],
                       failed_orders=[c["input"]["task_id"] for c in failed], repeat=earlier)
    if not earlier:
        return False
    from .active_work import continue_wait
    if continue_wait(engine, task, task["children"], "unchanged retry while original work is outstanding"):
        task["resume_state"] = resume
        return True
    have = ", ".join(label for label, values in versions.items() if values) or "none"
    message = (f"Same recovery order, with unchanged products and review decisions. Missing author submissions: "
               f"{', '.join(missing) or 'none'}. Submitted products: {have}. Resolve the outstanding file or review "
               "decision directly. Reuse an applicable clearance only for the exact version and requirements.")
    engine._observation(task, ev, "error", "error", {"code":"UNCHANGED_DELIVERY_RECOVERY", "message":message}, [ev])
    task["resume_state"] = resume
    if earlier >= 2:
        task["summary"] = message
        engine._finish(task, "BLOCKED", "DEPENDENCY_FAILED: " + message)
    else:
        task["status"] = "READY"
    return True


def metrics(snapshot):
    """Count completed recovery intervals without a new artifact, prerequisite or current review decision."""
    root = snapshot.get("tasks", {}).get(snapshot.get("root_task_id"), {})
    scope = root.get("input", {}).get("scope_id")
    if not scope:
        return {}
    events = [e for e in snapshot.get("events", []) if e.get("scope_id") == scope]
    bound = None
    cost = stagnant = 0
    observed_changes = set()
    advanced = False
    first_submitted = None
    for event in events:
        data = event.get("data", {})
        if event["type"] == "delivery_recovery_checkpoint":
            if bound and bound == data["progress"] and not advanced:
                stagnant += cost
            bound, cost, advanced = data["progress"], 0, False
        elif event["type"] == "role_step" and bound:
            cost += (data.get("usage") or {}).get("calls", 0)
        elif event["type"] in {"task_terminal", "artifact_review_recorded"}:
            pieces = []
            if event["type"] == "task_terminal" and data.get("status") == "DONE":
                child = snapshot["tasks"].get(event["task_id"], {})
                submitted = child.get("artifact_refs", [])
                pieces = [r["sha256"] for r in submitted]
                if child.get("assessment_assignment") and child.get("summary"):
                    pieces.append(_digest(child["summary"]))
                if submitted and not first_submitted and declarations(snapshot, root):
                    products, _ = product_status(snapshot, root, submitted)
                    if any(products.values()):
                        first_submitted = event.get("timestamp")
            elif event["type"] == "artifact_review_recorded":
                pieces = [_digest([r["ref"]["sha256"], r["verdict"], r.get("reason"),data.get("requirement_version")])
                          for r in data.get("items", []) if r.get("ref") and r.get("verdict") != "reference"]
            advanced |= bool(set(pieces) - observed_changes)
            observed_changes.update(pieces)
    if bound and snapshot.get("status") in {"FAILED", "BLOCKED", "TIMED_OUT"} and not advanced:
        stagnant += cost
    return {"first_submitted_product_at":first_submitted,
            "formally_delivered_at":snapshot.get("finished_at") if snapshot.get("status") == "DONE" else None,
            "stalled_recovery_calls":stagnant}
