"""Project scope-bound search activity without granting source content."""


def add_child_progress(state, parent, typ, status, payload):
    if typ != "child" or status != "error" or payload.get("status") not in {"FAILED", "TIMED_OUT"}:
        return payload
    child_id = payload.get("task_id")
    child = state.get("tasks", {}).get(child_id, {})
    owner, subject = parent.get("input", {}), child.get("input", {})
    scope = subject.get("scope_id")
    if (not child_id or not scope or scope != owner.get("scope_id") or child.get("status") != payload["status"]
            or subject.get("parent_task_id") != owner.get("task_id") or not subject.get("parent_task_id")):
        return payload
    events = {e.get("data", {}).get("request_id") for e in state.get("events", [])
              if e.get("type") == "tool_receipt" and e.get("task_id") == child_id and e.get("scope_id") == scope
              and e.get("data", {}).get("ok") is True}
    queries = bodies = 0
    for rid in events:
        request = state.get("requests", {}).get(rid, {})
        receipt = request.get("result") or {}
        if (not rid or request.get("type") != "tool" or request.get("status") != "DONE"
                or request.get("request_id") != rid or receipt.get("request_id") != rid
                or request.get("task_id") != child_id or request.get("scope_id") != scope or receipt.get("ok") is not True):
            continue
        tool = request.get("payload", {}).get("tool_name")
        data = receipt.get("data") or {}
        if tool != data.get("tool_name"):
            continue
        if tool == "search.query":
            queries += 1
        elif (tool == "search.fetch" and data.get("body_fetched") is True
              and isinstance(data.get("text"), str) and data["text"].strip()):
            bodies += 1
    if queries or bodies:
        return {**payload, "child_search_activity": {"completed_queries": queries, "reads_with_body": bodies,
                                                     "formal_delivery": False}}
    return payload
