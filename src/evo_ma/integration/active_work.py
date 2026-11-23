"""Preserve independently runnable work when another branch asks the Leader to recover."""
from evo_ma.contracts import TERMINAL_STATUSES, canonical_json
from . import requirement_sheet


def assignment_key(role, goal, acceptance, refs, dependencies, work_order=None):
    return (role, " ".join(goal.split()), tuple(sorted(" ".join(x.split()) for x in acceptance)),
            tuple(sorted(canonical_json(ref) for ref in refs)), tuple(sorted(dependencies)),
            (work_order or {}).get("capability", "primary"), tuple(sorted((work_order or {}).get("extra_tools", []))))


def _open(child):
    return child["status"] not in TERMINAL_STATUSES and not (
        child["status"] == "OFFERED" and child.get("offer_answered"))


def continue_wait(engine, parent, candidates, reason):
    # A declined offer needs the Leader's attention; a worker cannot reopen it itself.
    if not parent["input"]["scope_id"].startswith("group:"):
        return False
    tasks, ids = engine.state["tasks"], []
    for key in parent.get("children", []):
        child = tasks[key]
        if child["status"] == "OFFERED" and child.get("offer_answered"):
            return False
        if (key in candidates and _open(child) and
                child["input"]["scope_id"] == parent["input"]["scope_id"]):
            ids.append(key)
    if not ids:
        return False
    parent.update(status="WAITING_CHILD", wait_for=ids)
    engine._event("active_work_wait", parent["input"]["task_id"], parent["input"]["scope_id"],
                  child_ids=ids, reason=reason)
    return True


def wait_for_prerequisites(engine, parent, previous):
    tasks = engine.state["tasks"]
    if parent["status"] != "READY":
        return False
    # A leaf can be blocked while a parallel prerequisite of the same branch is still
    # fetching inputs. Its original output is still useful to the next recovery decision.
    pending = [k for k in previous if tasks[k]["status"] in TERMINAL_STATUSES - {"DONE"}]
    seen = set()
    direct = set(parent["children"])
    while pending:
        key = pending.pop()
        if key in seen or key not in direct:
            continue
        seen.add(key)
        pending.extend(tasks[key]["dependencies"])
    return continue_wait(engine, parent, seen, "outstanding work in the original dependency chain")


def coalesce(engine, parent, kind, payload, resume):
    state, scope = engine.state, parent["input"]["scope_id"]
    if not scope.startswith("group:") or not parent["children"] or payload.get("existing_child_task_id"):
        return False
    existing = {}
    for key in parent["children"]:
        child = state["tasks"][key]
        inp = child["input"]
        if (_open(child) and inp["scope_id"] == scope and inp["task_kind"] == "work" and
                child.get("requirement_version") == parent.get("requirement_version")):
            existing[assignment_key(inp["assigned_agent"], inp["goal"], inp["acceptance"], inp["inputs"],
                                    child["dependencies"], child.get("work_order"))] = key
    if not existing:
        return False
    sheet = requirement_sheet.for_scope(state, scope)
    items = payload["items"] if kind == "plan" else [payload]
    if kind == "plan" and len({r["local_key"] for r in items}) != len(items):
        return False  # Existing plan validation reports malformed local keys.
    aliases = {}
    for row in items:
        role = row.get("target_agent") or row["proposed_agent"]
        deps = [r.get("task_id") or aliases.get(r.get("local_key")) for r in row.get("depends_on", [])]
        if None in deps:
            continue
        refs = engine._assignment_inputs(role, scope, row["input_refs"])
        identity = assignment_key(role, row["goal"], requirement_sheet.criteria(sheet, row["acceptance"]),
                                  refs, deps, row.get("work_order"))
        key = existing.get(identity)
        if not key:
            continue
        if kind == "delegate":
            parent.update(status="WAITING_CHILD", wait_for=[key], resume_state=resume)
            engine._event("active_order_reused", parent["input"]["task_id"], scope, child_ids=[key])
            return True
        aliases[row["local_key"]] = key
    if aliases:
        def resolve(selectors):
            return [{"task_id":aliases[s["local_key"]]} if s.get("local_key") in aliases else s for s in selectors]
        payload["items"] = [row for row in items if row["local_key"] not in aliases]
        for row in [*payload["items"], *payload["updates"]]:
            if row.get("depends_on") is not None:
                row["depends_on"] = resolve(row["depends_on"])
        payload["wait_for"] = resolve(payload["wait_for"])
        engine._event("active_order_reused", parent["input"]["task_id"], scope, child_ids=list(aliases.values()))
    return False
