"""Describe a failed step using the current order and exact returned versions."""
from .native_exports import exported_drafts
from .native_signoff import assigned_reviews


def checkpoint(state, run):
    order = next((o for o in run["orders"] if o["status"] != "done"), None)
    stage = "plan" if not run["orders"] else "release" if order is None else order["capability"]
    refs = {}
    for ref in [*run["staged_files"], *exported_drafts(run)]:
        key = (ref["name"], ref["owner"])
        if key not in refs or refs[key]["version"] < ref["version"]:
            refs[key] = {k:ref[k] for k in ("name","artifact_id","owner","version","sha256")}
    current = {}
    for producer in run["orders"]:
        held = [r for r in producer.get("baseline", ()) if r["name"] not in producer.get("pending_outputs", producer["outputs"])]
        for ref in [*held, *producer.get("received_files", {}).values(), *producer.get("files", ())]:
            current[ref["name"]] = producer, ref
    missing, unchecked = [], []
    for name in run["deliverables"]:
        if name not in current:
            missing.append(name)
            continue
        producer, ref = current[name]
        expected, votes = assigned_reviews(run, producer, ref)
        if not expected or any(votes.get(i, {}).get("verdict") != "pass" for i in expected):
            unchecked.append(name)
    return {"owner":order["actor_id"] if order else state["leader_id"], "stage":stage,
            "order":order["id"] if order else None, "available_versions":list(refs.values()),
            "missing_submissions":missing, "awaiting_review":unchecked}


def step_outcome(run, start):
    receipts = []
    for event in run["events"][start:]:
        if event["event"] in {"leader_issued_plan", "workspace_file_exported", "author_submitted",
                               "independent_review", "leader_final_check", "public_lookup_assigned", "ask_human"}:
            receipts.append(event["event"])
    return receipts
