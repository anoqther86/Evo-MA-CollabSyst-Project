"""Expose immutable, reviewed customer files while the rest of the team is still working."""
from .customer_products import declarations
from .review_ledger import _matching_read, latest_product_reviews
from .work_orders import is_author


def reviewed_documents(state, scope):
    """Return current per-file opinions; these are never approval of a whole delivery."""
    if not scope.startswith("group:") or state.get("scenario", {}).get("scope_id") != scope:
        return []
    root = state["tasks"][state["root_task_id"]]
    contracted = {(p["owner"], p["filename"]) for p in declarations(state, root)}
    if not contracted:
        return []
    names = {name for _, name in contracted}
    refs = []
    for manifest in state["artifacts"].values():
        ref = manifest["ref"]
        owner = manifest.get("owner_agent")
        if (manifest.get("filename") not in names or scope not in manifest.get("scopes", [])
                or manifest.get("artifact_io") != "gateway" or owner == "reviewer"):
            continue
        author = state["tasks"].get(manifest.get("source_task_id"), {})
        if ((owner, manifest.get("filename")) not in contracted and ref not in author.get("accepted_writer_products", [])):
            continue
        if (author.get("status") == "DONE" and author["input"]["scope_id"] == scope
                and author["input"]["assigned_agent"] == owner and ref in author.get("artifact_refs", [])):
            refs.append(ref)

    workflow = state.get("revision_workflow")
    if workflow and workflow.get("candidate_refs"):
        refs = [ref for ref in refs if ref in workflow["candidate_refs"]]
    if not refs:
        return []

    documents = []
    for reviewer_id, decision in latest_product_reviews(state, scope, refs).values():
        ref = decision["ref"]
        key = f"{ref['artifact_id']}:{ref['version']}"
        manifest = state["artifacts"].get(key, {})
        reviewer = state["tasks"].get(reviewer_id, {})
        if (decision["verdict"] not in {"pass", "changes_requested"} or manifest.get("ref") != ref
                or decision.get("path") != manifest.get("filename") or reviewer.get("status") != "DONE"
                or reviewer["input"]["assigned_agent"] != "reviewer" or reviewer["input"]["scope_id"] != scope
                or ref not in reviewer["input"]["inputs"] or is_author(reviewer.get("work_order"))
                or reviewer.get("assessment_assignment") or not decision.get("read_event")):
            continue
        cited_reads = [o for o in reviewer.get("observations", [])
                       if decision["read_event"] in o.get("evidence_event_ids", [])]
        if _matching_read({"observations":cited_reads}, ref):
            item = {"name":decision["path"], "ref":ref, "review_verdict":decision["verdict"],
                    "review_task_id":reviewer_id, "file_review":decision}
            if (manifest["owner_agent"], decision["path"]) not in contracted:
                item["pending_owner_handoff"] = sorted(owner for owner, name in contracted if name == decision["path"])
            documents.append(item)
    return documents


def stage(state, scope):
    documents = reviewed_documents(state, scope)
    if not documents:
        return None
    return {"status":"INTERIM_REVIEWED", "independent_approval":False, "documents":documents,
            "run_id":state["run_id"], "requirement_version":state["tasks"][state["root_task_id"]].get("requirement_version")}
