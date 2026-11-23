"""Prepare a returning author's assigned draft once; bound redundant import attempts."""
from collections import Counter
import hashlib

from evo_ma.contracts import canonical_json
from .work_orders import is_author


NEXT_STEP = ("Use the verified staging inventory for this destination. A ready path already has the exact "
    "assigned bytes. Read or edit it, stage a missing assigned member if needed, or move on to the actual "
    "work. A modified path is local work: preserve it and inspect before making a deliberate guarded edit. "
    "Importing is neither an export nor a test.")


def recovered_inputs(state, task):
    inp = task["input"]
    if (task["status"] != "READY" or not task["accepted"] or not inp["parent_task_id"] or inp["task_kind"] != "work"
            or inp["scope_id"] != state["scenario"]["scope_id"]
            or (inp["assigned_agent"] != "coder" and not is_author(task.get("work_order")))):
        return []
    files = [(ref, state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})) for ref in inp["inputs"]]
    selected = task.get("revision_working_files")
    if selected is not None:
        files = [(ref,man) for ref,man in files if any(row["ref"]==ref for row in selected)]
    names = Counter(man.get("filename") for _, man in files)
    attempted = task.get("revision_imports_requested", [])
    return [ref for ref, man in files if man.get("artifact_io") == "revision_input" and man.get("ref") == ref
            and man.get("owner_agent") == inp["assigned_agent"] and inp["scope_id"] in man.get("scopes", [])
            and man.get("filename") and (selected is not None or names[man["filename"]] == 1) and ref not in attempted]


def monitor_import(dispatcher, task, request, result):
    progress = result.data.get("staging_progress")
    if not progress:
        return
    if result.data.get("created_paths"):
        task.pop("unchanged_imports", None)
        return
    # Each check used exact bytes at the actual destination. A different version,
    # target or changed sibling invalidates the previous warning.
    key = hashlib.sha256(canonical_json([result.data["artifact_ref"], progress]).encode()).hexdigest()
    warned = task.setdefault("unchanged_imports", [])
    if key in warned:
        path = ", ".join(result.data["paths"])
        unresolved = [row["path"] for row in progress["assigned_files"] if row["state"] != "ready"
                      and row.get("use") != "historical_reference"]
        detail = " Remaining identified inputs: " + ", ".join(unresolved) if unresolved else ""
        dispatcher._finish(task, "BLOCKED", "DEPENDENCY_FAILED: repeated import makes no progress for " + path
                           + "." + detail + " Inspect the staged files and resume the actual work.")
        return
    warned.append(key)
    event = dispatcher._event("unchanged_import_notice", task["input"]["task_id"], task["input"]["scope_id"],
                              request_id=request["request_id"])
    dispatcher._observation(task, event, "error", "error", {"code": "IMPORT_MADE_NO_CHANGE",
        "message": NEXT_STEP, "staging_progress": progress}, [event])
