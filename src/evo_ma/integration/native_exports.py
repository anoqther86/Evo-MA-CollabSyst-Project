"""Requester-visible work consists of submitted versions and explicit order exports."""

_REF_FIELDS = ("artifact_id", "version", "name", "owner", "size", "sha256")


def exported_output(order, observation):
    result = observation.get("result", {})
    if (observation.get("tool") != "artifacts.export" or result.get("ok") is not True
            or result.get("owner") != order["actor_id"] or result.get("name") not in order["outputs"]
            or not all(key in result for key in _REF_FIELDS)):
        return None
    return {key: result[key] for key in _REF_FIELDS}


def ready_exports(order, observations, drafts):
    """Identify each immutable export that still matches the current order's last write."""
    refs = {}
    for observation in observations:
        ref = exported_output(order, observation)
        if ref and drafts.get(ref["name"]) == ref["sha256"] and ref["size"] > 0:
            refs[ref["name"]] = ref
    return refs


def explicit_exports(run):
    """Yield every explicit export, including editions later formally submitted."""
    yield from run.get("retained_exports", ())
    yield from (event["ref"] for event in run["events"] if event["event"] == "workspace_file_exported")
    for order in run["orders"]:
        for observation in order.get("observations", ()):
            ref = exported_output(order, observation)
            if ref:
                yield ref


def exported_drafts(run):
    """Read historical tool receipts as well as exports retained after a replan."""
    submitted = {(ref["artifact_id"], ref["version"]) for ref in run["staged_files"]}
    drafts = {}
    for ref in explicit_exports(run):
        key = ref["artifact_id"], ref["version"]
        if key not in submitted:
            drafts[key] = ref
    return list(drafts.values())


def retain_legacy_exports(run):
    # Older sessions saved export receipts only in the work orders about to be reset.
    logged = {(e["ref"]["artifact_id"], e["ref"]["version"]) for e in run["events"]
              if e["event"] == "workspace_file_exported"}
    remaining = [r for r in exported_drafts(run) if (r["artifact_id"], r["version"]) not in logged]
    if remaining:
        run["retained_exports"] = remaining


def returned_file(state, artifact_id, version):
    for run in state["runs"]:
        for ref in [*run["staged_files"], *exported_drafts(run)]:
            if (ref["artifact_id"], ref["version"]) == (artifact_id, version):
                return ref
    raise ValueError("This version has not been returned to the group")


def feedback_base(run, selector):
    if selector is None:
        return None
    for ref in [*run["staged_files"], *exported_drafts(run)]:
        if selector == f"{ref['artifact_id']}@{ref['version']}":
            return ref
    raise ValueError("Choose a returned file version from /files for the current task.")
