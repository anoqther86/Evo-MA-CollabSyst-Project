"""Carry an author's request to retest a repaired shared application across its export."""
from evo_ma.contracts import canonical_json, validate_reply
from .shared_acceptance import confirmed_failure


def _observed(obs):
    receipt = obs.payload
    if (obs.type == "tool" and obs.status in ("ok","success") and obs.evidence_event_ids
            and receipt.get("ok") and not receipt.get("truncated") and receipt.get("request_id") == obs.request_id):
        return receipt.get("data") or {}
    return {}


def retest_written_revision(task, context, services, intent=None):
    mode = context.scenario.get("requires_shared_contention")
    if (not mode or task.assigned_agent != "coder" or task.task_kind != "work" or context.phase != "work"
            or not {"code.test", "artifacts.export"} <= set(services.tool_catalog)
            or not context.observations or context.remaining_budget.steps_remaining <= 0
            or context.remaining_budget.remaining_seconds <= 0):
        return None
    latest = _observed(context.observations[-1])
    if intent is None:
        if latest.get("tool_name") != "artifacts.export":
            return None
    elif intent.kind != "tool" or intent.payload.tool_name != "code.test":
        return None
    # Stop at any newer test or human intervention. The next work step must follow its own outcome.
    for i in range(len(context.observations)-1,-1,-1):
        obs = context.observations[i]
        data = _observed(obs)
        if obs.type == "human":
            return None
        if data.get("tool_name") == "code.test":
            break
    else:
        return None
    tested = data.get("artifact_refs") or []
    if not isinstance(tested,list) or not all(isinstance(r,dict) and r.get("sha256") for r in tested):
        return None
    by_digest = {r["sha256"]:r for r in tested}
    if len(by_digest) != len(tested) or not confirmed_failure(data,set(by_digest),mode):
        return None
    previous = data["shared_contention"]["file_hashes"]
    if len(previous) != len(tested) or set(previous.values()) != set(by_digest):
        return None
    if intent is not None:
        arguments = intent.payload.arguments
        refs = arguments.get("artifact_refs", [])
        if (set(arguments)-{"artifact_ref","artifact_refs","suite","timeout_s"}
                or arguments.get("timeout_s",60) != 60 or not isinstance(refs,list)):
            return None
        requested = [*refs, *([arguments["artifact_ref"]] if "artifact_ref" in arguments else [])]
        if (arguments.get("suite", "public") != "public" or len(requested) != len(tested)
                or {canonical_json(r) for r in requested} != {canonical_json(r) for r in tested}):
            return None
    current = {path:by_digest[digest] for path,digest in previous.items()}
    written = dict(previous)
    for row in context.observations[i+1:]:
        info = _observed(row)
        tool = info.get("tool_name")
        path = info.get("path")
        if tool == "files.delete" and path in previous:
            return None
        if tool == "files.write" and path in previous:
            written[path] = info.get("sha256")
        if tool == "artifacts.export":
            refs = row.payload.get("artifact_refs") or []
            names = info.get("paths") or []
            if len(refs) == len(names):
                for name,ref in zip(names,refs):
                    if name in current and ref.get("sha256") == info.get("file_sha256", {}).get(name):
                        current[name] = ref
        if row.type == "tool" and row.status == "error" and row.payload.get("data", {}).get("tool_name") == "artifacts.export":
            # A genuine export error receives its own normal recovery instead of an automatic retry.
            return None
    changed = [name for name in written if written[name] and written[name] != previous[name]]
    if not any(not name.lower().endswith((".md",".txt",".rst")) for name in changed):
        return None
    for name in previous:
        if written[name] == previous[name]:
            current[name] = by_digest[previous[name]]
    missing = [name for name in changed if current[name]["sha256"] != written[name]]
    if missing:
        if intent is None:
            return None
        tool, args = "artifacts.export", {"paths":missing}
    else:
        if intent is None and not set(changed).intersection(latest["paths"]):
            return None
        tool, args = "code.test", {"artifact_refs":list(current.values()),"suite":"public"}
    return validate_reply({"task_id":task.task_id,"kind":"tool","payload":{"tool_name":tool,"arguments":args},
                           "resume_state":context.resume_state if intent is None else intent.resume_state},task,context)
