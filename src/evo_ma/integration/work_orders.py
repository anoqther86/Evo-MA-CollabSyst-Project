"""Tools that an authenticated group leader can add for one bounded assignment."""
from evo_ma.contracts.models import WorkOrder
from .requirement_sheet import denied_tools, for_scope


SUPPLEMENTAL_TOOLS = frozenset({
    "files.write", "artifacts.export", "code.test", "code.run", "search.query", "search.fetch",
})


def grantable(gateway, actor, source_mode, restricted=()):
    allowed = set(actor.get("grantable_tools", SUPPLEMENTAL_TOOLS))
    if gateway.code_runner is None:
        allowed.difference_update({"code.run", "code.test"})
    elif not getattr(gateway.code_runner, "work_order_execution", False):
        allowed -= {"code.run", "code.test"} - set(gateway.catalog(actor["slot"]))
    if source_mode == "local_only" or gateway.search is None:
        allowed.difference_update({"search.fetch", "search.query"})
    return sorted((allowed & SUPPLEMENTAL_TOOLS) - set(restricted))


def issue(gateway, state, parent, target, order):
    if order is None:
        return None
    scene = state["scenario"]
    if parent["input"]["assigned_agent"] != "coordinator" or parent["input"]["scope_id"] != scene["scope_id"]:
        raise ValueError("Only the group leader may grant work-order tools")
    member = next(actor for actor in scene["actors"] if actor["slot"] == target)
    order = WorkOrder.model_validate(order)
    source_mode = state["team_options"].get("source_mode", "web")
    restricted = denied_tools(for_scope(state, parent["input"]["scope_id"]))
    denied = set(order.extra_tools) - set(grantable(gateway, member, source_mode, restricted))
    if denied:
        raise ValueError("Unavailable work-order tools: " + ", ".join(sorted(denied)))
    if target == "reviewer" and order.capability != "author" and (
            {"files.write", "artifacts.export"} & set(order.extra_tools)):
        raise ValueError("Commission a separate author work order to package an independent judgment")
    if order.capability == "author" and not {"files.write", "artifacts.export"}.issubset(
            ({*gateway.catalog(target), *order.extra_tools} - restricted)):
        raise ValueError("An author needs files.write and artifacts.export for this work order")
    return order.model_dump()


def is_author(order):
    return isinstance(order, dict) and order.get("capability") == "author"


def assigned_catalog(gateway, task, context):
    catalog = list(gateway.catalog(task.assigned_agent))
    restricted = set(context.scenario.get("requirement_denied_tools", [])) if context is not None else set()
    catalog = [tool for tool in catalog if tool not in restricted]
    if context is not None and context.scenario.get("source_mode") == "local_only":
        catalog = [tool for tool in catalog if tool not in {"search.query", "search.fetch"}]
    order = context.scenario.get("work_order") if context is not None else None
    if (task.task_kind != "work" or not task.parent_task_id or not order
            or task.scope_id != context.scenario.get("scope_id") or not task.scope_id.startswith("group:")
            or task.assigned_agent != context.scenario.get("slot")):
        return catalog
    # The isolated child receives the host's final task catalog; it has no gateway or grant issuer.
    if hasattr(gateway, "code_runner"):
        allowed = grantable(gateway, context.scenario, context.scenario.get("source_mode", "web"), restricted)
        catalog.extend(name for name in order["extra_tools"] if name in allowed and name not in catalog)
    return catalog
