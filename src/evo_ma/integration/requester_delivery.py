"""Bind a requester's decision to the public delivery of one group assignment."""
from hashlib import sha256

from evo_ma.contracts import canonical_json
from .public_files import public_name


REVIEW_QUESTION = ("Please inspect this delivery. Do you approve these versions for the next assignment, "
                   "or would you like the team to revise them?")


def delivery_review(session_id, entry, root, manifests, published):
    documents = []
    for item in published:
        ref = item["ref"]
        manifest = manifests[f"{ref['artifact_id']}:{ref['version']}"]
        documents.append({"name": manifest.get("filename") or ref["artifact_id"], "ref": ref})
    summary = root.get("summary") or ""
    binding = {"session_id": session_id, "run_id": entry["run_id"], "summary": summary,
               "documents": documents, "goal": entry["goal"]}
    if root.get("accepted_review_record"):
        binding["file_reviews"] = root["accepted_review_record"]
    if root.get("retained_documents"):
        binding["retained_documents"] = root["retained_documents"]
    delivery_id = sha256(canonical_json(binding).encode()).hexdigest()
    complete = (root["status"] == "DONE" and bool(documents or summary.strip())
                and len(documents) == len(root.get("artifact_refs", [])))
    decision = entry.get("delivery_decision") or {}
    if decision.get("delivery_id") == delivery_id and decision.get("status") == "REJECTED":
        status = "REJECTED"
    elif not complete:
        status = "INCOMPLETE"
    elif decision.get("delivery_id") == delivery_id:
        status = decision["status"]
    else:
        status = "AWAITING_HUMAN"
    return {**binding, "delivery_id": delivery_id, "status": status,
            "feedback": decision.get("feedback") if decision.get("delivery_id") == delivery_id else None,
            "question": REVIEW_QUESTION if status == "AWAITING_HUMAN" else None}


def review_messages(review, scope, leader):
    if review["status"] == "INCOMPLETE":
        return []
    def message(slot, actor, provenance, content):
        key = f"delivery-{slot}-{review['delivery_id']}"
        return {"message_id": "history-" + key, "source_message_id": key, "run_id": review["run_id"],
                "scope_id": scope, "slot": slot, "actor_id": actor, "content": content, "provenance": provenance}
    files = ", ".join(public_name(item["name"], item["ref"])["download_name"] for item in review["documents"])
    notice = f"{REVIEW_QUESTION} Delivery ID {review['delivery_id']}."
    if files:
        notice += f" Files: {files}."
    for retained in review.get("retained_documents", []):
        origin = "interim result" if "prior_status" in retained else "delivery"
        name = public_name(retained["name"], retained["ref"])["download_name"]
        notice += f" {name} is the unchanged file from the previous {origin}."
        if finding := retained.get("previous_review"):
            notice += " Previous review: " + (finding.get("reservation") or finding["reason"])
    for row in review.get("file_reviews", []):
        scope_label = "requested edits" if row.get("review_scope") == "requested_edits" else "file review"
        disposition = "pass with reservations" if row.get("reservation") else row["verdict"]
        name = public_name(row["path"] or row["ref"]["artifact_id"], row["ref"])["download_name"]
        notice += f" {name} ({scope_label}): {disposition}. {row['reason']}"
    chat = [message("coordinator", leader, "delivery-workflow", notice)]
    if review["status"] in {"APPROVED", "ACCEPTED_CURRENT", "CHANGES_REQUESTED", "REJECTED"}:
        decision = {"APPROVED":"I approve this delivery.", "ACCEPTED_CURRENT":"I accept the available result with outstanding items.",
                    "CHANGES_REQUESTED":"Please revise this delivery.", "REJECTED":"I decline to sign this delivery."}[review["status"]]
        if review["status"] == "APPROVED" and files:
            decision += f" Signed files: {files}."
        chat.append(message("human", "human", "human", (decision + " " + (review["feedback"] or "")).strip()))
    return chat


def check_transition(previous, review, goal, revision_of):
    if revision_of is not None:
        if (previous.get("progression_decision") or revision_of != previous["run_id"] or goal.strip() != previous["goal"]
                or review and review["status"] not in {"CHANGES_REQUESTED", "INCOMPLETE"}):
            raise ValueError("A revision must retry the current assignment after a failure or a request for changes.")
    elif not review or (review["status"] not in {"APPROVED", "ACCEPTED_CURRENT"}
                        and previous.get("progression_decision", {}).get("delivery_id") != review["delivery_id"]):
        raise ValueError("The requester must approve the current delivery or explicitly choose continue-unsigned before the next assignment. "
                         "For a failed or returned assignment, retry its original goal with --revision-of RUN_ID.")
