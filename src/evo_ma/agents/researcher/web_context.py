"""Bound multi-agent web research inputs while retaining original evidence for guards."""
from copy import deepcopy

from evo_ma.agents.source_context import source_model_view
from evo_ma.contracts import canonical_json


def team_web_context(context):
    return context.scenario.get("source_mode") == "web" and bool(context.scenario.get("actor_id"))


def web_model_view(data, *, system_prompt, schema, team=True):
    """Bound group chatter before selecting excerpts. Human instructions and artifact reads stay exact."""
    view = deepcopy(data)
    context = view["context"]
    messages = context.get("messages", [])
    kept = []
    space = 6000
    for message in reversed(messages):
        if team and message["sender"] not in {"human", "system"}:
            size = len(canonical_json(message).encode("utf-8"))
            if size > space:
                continue
            space -= size
        kept.append(message)
    omitted = len(messages) - len(kept)
    if omitted:
        context["messages"] = list(reversed(kept))
        view["omitted_peer_message_count"] = omitted
    projected = source_model_view(view, system_prompt=system_prompt, schema=schema)
    if not projected.get("source_context_view", {}).get("budget_exceeded"):
        return projected

    # Query discovery metadata grows even after source bodies have been projected.
    # Keep bounded, navigable candidates and the original positions of all receipts,
    # including every fetch event used by evidence choices. Never shorten task,
    # human input, file content, or controller permissions to make a request fit.
    queries = []
    for observation in context.get("observations", []):
        payload = observation.get("payload", {})
        record = payload.get("data", {})
        if (observation.get("type") == "tool" and payload.get("ok")
                and payload.get("request_id") == observation.get("request_id")
                and record.get("tool_name") == "search.query" and isinstance(record.get("sources"), list)):
            queries.append(record)
    original = [record["sources"] for record in queries]
    for limit in (5, 2, 1, 0) if queries else ():
        for index, (record, candidates) in enumerate(zip(queries, original, strict=True)):
            shown = candidates[:limit] if index >= len(queries) - 2 else []
            record["sources"] = [{k: row[k] for k in ("title", "url", "source_id", "status") if k in row}
                                 for row in shown if isinstance(row, dict)]
            record["model_view_omitted_candidates"] = len(candidates) - len(record["sources"])
            record.pop("attempts", None)
        projected = source_model_view(view, system_prompt=system_prompt, schema=schema)
        if not projected.get("source_context_view", {}).get("budget_exceeded"):
            break
    return projected
