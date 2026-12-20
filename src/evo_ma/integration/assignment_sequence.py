"""Requester-visible results at a stopped assignment and ordered task numbering."""
from hashlib import sha256

from evo_ma.contracts import TERMINAL_STATUSES, canonical_json


def assignment_position(state, revision_of):
    roots = [run for run in state["runs"] if not run.get("revision_of")]
    if not revision_of:
        return len(roots) + 1, None, 0
    if not roots:
        raise ValueError("No assignment is available for revision")
    parent = state["runs"][-1]
    root = roots[-1]
    count = len(state["runs"]) - state["runs"].index(root)
    return len(roots), root["run_id"], parent.get("revision_round", count - 1) + 1


def continuation_counts(state, entry):
    """Count actual transitions in this assignment, including sessions saved before separate budgets."""
    runs = {run["run_id"]: run for run in state["runs"]}
    result = {"requester_revision_round": 0, "recovery_round": 0}
    while entry.get("revision_of"):
        runs.pop(entry["run_id"], None)
        parent = runs.get(entry["revision_of"])
        if parent is None:
            raise ValueError("Invalid assignment recovery history.")
        kind = entry.get("continuation_kind")
        if kind is None:
            # Recovering a failed edit can inherit requester_revision from an earlier run.
            # Only a decision on the immediate predecessor constitutes a fresh requester edit.
            decision = parent.get("delivery_decision") or {}
            local_edit = (entry.get("requester_revision") or {}).get("source_run_id") == parent["run_id"]
            kind = "requester_revision" if local_edit or decision.get("status") == "CHANGES_REQUESTED" else "recovery"
        result[kind + "_round"] += 1
        entry = parent
    return result


def public_revision(workflow, snapshot, scope):
    view = {key:workflow[key] for key in ("stage", "round", "writer_ids", "owners", "coverage", "review_task_id", "latest_decisions",
                                         "history", "leader_decisions", "retained_documents", "reason") if key in workflow}
    for key in ("candidate_refs", "source_refs", "support_refs"):
        view[key] = [ref for ref in workflow.get(key, []) if isinstance(ref, dict) and
                     scope in snapshot["artifacts"].get(f"{ref.get('artifact_id')}:{ref.get('version')}", {}).get("scopes", [])
                     and snapshot["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]["ref"] == ref]
    return view


def checkpoint(entry, snapshot, scope):
    """Expose only actual submissions from this group's orders, including outstanding checks."""
    if snapshot["status"] not in TERMINAL_STATUSES or snapshot["status"] == "DONE":
        raise ValueError("Only a stopped incomplete assignment has an interim result")
    root = snapshot["tasks"][snapshot["root_task_id"]]
    documents = []
    workflow = snapshot.get("revision_workflow")
    candidates = None
    if workflow:
        candidates = public_revision(workflow, snapshot, scope)["candidate_refs"]
        for carried in workflow.get("retained_documents", []):
            ref = carried["ref"]
            manifest = snapshot["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
            if (manifest.get("ref") == ref and manifest.get("artifact_io") == "gateway"
                    and scope in manifest.get("scopes", []) and manifest.get("filename") == carried["name"]):
                decision = next((row for row in workflow.get("latest_decisions", []) if row["ref"] == ref), None)
                documents.append({"name":carried["name"],"ref":ref,
                                  "review_verdict":decision["verdict"] if decision else
                                  carried.get("prior_status", "unchanged_prior_delivery")})
        # A deadline or a sibling's failure may fall between a writer's submission and review dispatch.
        for writer_id in workflow.get("writer_ids", []):
            writer = snapshot["tasks"].get(writer_id, {})
            if writer.get("status") == "DONE" and writer.get("artifact_refs"):
                owner = writer["input"]["assigned_agent"]
                candidates = [r for r in candidates if snapshot["artifacts"][f"{r['artifact_id']}:{r['version']}"]["owner_agent"] != owner]
                candidates.extend(writer["artifact_refs"])
    reasons = [workflow["reason"]] if workflow and workflow.get("reason") else []
    staged = {}
    if any(e["type"] == "requester_feedback_checkpoint" for e in snapshot.get("events", [])):
        commissioned = {(p["owner"],p["filename"]) for p in root.get("customer_products", [])}
        for record in snapshot["artifacts"].values():
            if (record.get("artifact_io") == "gateway" and scope in record.get("scopes", [])
                    and (record.get("owner_agent"),record.get("filename")) in commissioned):
                staged.setdefault(record.get("source_task_id"), []).append(record["ref"])
    for task in snapshot["tasks"].values():
        inp = task["input"]
        if inp["scope_id"] != scope:
            continue
        if task.get("error") and task["error"] not in reasons:
            reasons.append(task["error"])
        refs = candidates if candidates is not None else task.get("proposed_artifact_refs") or task.get("artifact_refs", [])
        if staged and candidates is None:
            refs = [*refs, *staged.get(inp["task_id"], [])]
        for ref in refs:
            manifest = snapshot["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
            if (manifest.get("artifact_io") == "gateway" and manifest.get("ref") == ref
                    and manifest.get("source_task_id") == inp["task_id"] and scope in manifest.get("scopes", [])
                    and manifest.get("owner_agent") == inp["assigned_agent"]):
                decision = next((row for row in (workflow or {}).get("latest_decisions", [])
                                 if row["ref"] == ref), None)
                item = {"name":manifest.get("filename") or ref["artifact_id"], "ref":ref,
                        "review_verdict":decision["verdict"] if decision else "unverified"}
                if item not in documents:
                    documents.append(item)
    decisions = list((workflow or {}).get("latest_decisions", []))
    if snapshot.get("reviewed_delivery_protocol"):
        from .reviewed_delivery import reviewed_documents
        from .replan_materials import retained_replan_documents
        by_ref = {canonical_json(doc["ref"]):doc for doc in documents}
        for doc in reviewed_documents(snapshot, scope):
            if candidates is None or doc["ref"] in candidates:
                by_ref[canonical_json(doc["ref"])] = doc
                if doc["file_review"] not in decisions:
                    decisions.append(doc["file_review"])
        documents = list(by_ref.values())
        exposed = {doc["name"] for doc in documents}
        documents.extend(doc for doc in retained_replan_documents(snapshot, scope) if doc["name"] not in exposed)
    binding = {"run_id":entry["run_id"], "goal":entry["goal"], "summary":root.get("summary") or "",
               "outcome":snapshot["status"], "documents":documents, "unresolved":reasons,
               "latest_decisions":decisions}
    key = sha256(canonical_json([scope, binding]).encode()).hexdigest()
    saved = entry.get("delivery_decision") or {}
    return {**binding, "delivery_id":key, "status":saved["status"] if saved.get("delivery_id")==key else "INCOMPLETE",
            "independent_approval":False}


def accepted_interim_manifest(store, source_run_id, ref, scope, delivery_id):
    """Revalidate the actual human decision before importing an unfinished version into a later assignment."""
    import json
    from evo_ma.runtime.store import safe_id
    source = store.load(source_run_id)
    scenario = source["scenario"]
    if scope != scenario["scope_id"] or not scope.startswith("group:"):
        raise ValueError("The interim result belongs to another group")
    path = store.data_dir / "sessions" / safe_id(scenario["session_id"]) / "session.json"
    with path.open(encoding="utf-8") as handle:
        session = json.load(handle)
    entry = next((r for r in session["runs"] if r["run_id"] == source_run_id), None)
    if entry and scenario == session["scenario"] and entry.get("delivery_decision", {}).get("provenance") == "human":
        selected = checkpoint(entry, source, scope)
        if (selected["delivery_id"] == delivery_id and selected["status"] == "ACCEPTED_CURRENT"
                and any(item["ref"] == ref for item in selected["documents"])):
            return dict(source["artifacts"][f"{ref['artifact_id']}:{ref['version']}"])
    raise ValueError("This exact interim result has not been accepted by the requester")
