"""Bound recovery of a package containing unstaged files."""

GUIDANCE = ("No files from this request were exported. For a missing assigned input, inspect the matching "
    "version and use artifacts.import to stage it if that version is required unchanged. Reading an artifact "
    "does not stage it. For a required new file, use files.write to create its actual contents. For a required "
    "initial data store, match the application's documented empty-state format. For a file created only at "
    "runtime, omit it from the export only if it is not a required deliverable; verify its creation in a test. "
    "Never invent supplied records or write an empty placeholder. If an essential input is unavailable, tell "
    "the leader what is missing. Retry only after staging the missing file or correcting the requested paths.")


def prevent_unchanged_retry(dispatcher, task, arguments, resume_state):
    names = arguments.get("paths", [arguments.get("path")] if "path" in arguments else [])
    if not isinstance(names, list) or any(not isinstance(p, str) for p in names):
        return False
    requested = set(names)
    since_failure = set()
    for ob in reversed(task["observations"]):
        if ob["type"] != "tool" or not ob.get("evidence_event_ids"):
            continue
        data = ob["payload"].get("data") or {}
        if ob["status"] in {"ok", "success"}:
            if data.get("tool_name") == "files.write" and data.get("path"):
                since_failure.add(data["path"])
            elif data.get("tool_name") == "artifacts.import":
                since_failure.update(data.get("paths", []))
            continue
        repair = data.get("export_recovery")
        if data.get("tool_name") != "artifacts.export" or not repair:
            continue
        # Reordering or adding valid paths cannot fix a known absent path.
        missing = requested.intersection(repair["missing_paths"]) - since_failure
        if not missing and (requested or repair["problem"] != "empty"):
            continue
        failure_id = ob["request_id"]
        remaining = {"prior_request": failure_id, "missing_paths": sorted(missing)}
        notices = task.setdefault("export_retry_warnings", [])
        if remaining in notices:
            reason = ("Package has unstaged files: " + ", ".join(sorted(missing))) if missing else "No package files were selected"
            dispatcher._finish(task, "BLOCKED", "DEPENDENCY_FAILED: " + reason + ". Supply/stage the required "
                "files or correct the package definition before reassigning.")
            return True
        notices.append(remaining)
        event = dispatcher._event("unchanged_export_retry", task["input"]["task_id"], task["input"]["scope_id"],
                                  prior_request_id=failure_id)
        dispatcher._observation(task, event, "error", "error", {"code": "FIX_EXPORT_BEFORE_RETRY",
            "message": GUIDANCE, "export_recovery": repair}, [event])
        task.update(status="READY", resume_state=resume_state)
        return True
    return False
