"""Spend a bounded share of the requester reserve on one actionable work order."""
import re
import time
from datetime import datetime

from .team_clock import remaining_for_action


def _recent(iso, now):
    return bool(iso and 0 <= now - datetime.fromisoformat(iso).timestamp() <= 45)


def candidate(state, ready, now):
    root = state["tasks"][state["root_task_id"]]
    products = {item["filename"]: item["owner"] for item in root.get("customer_products", [])}
    if not products:
        return None
    scope = root["input"]["scope_id"]
    exports = {name: [] for name in products}
    for manifest in state["artifacts"].values():
        name = manifest.get("filename")
        producer = state["tasks"].get(manifest.get("source_task_id"))
        if (name in products and products[name] == manifest.get("owner_agent")
                and scope in manifest.get("scopes", []) and manifest.get("artifact_io") == "gateway"
                and producer and producer["input"]["assigned_agent"] == products[name]):
            exports[name].append(manifest["ref"])
    missing = [name for name, refs in exports.items() if not refs]
    for task in ready:
        inp = task["input"]
        if inp["scope_id"] != scope:
            continue
        targets = task.get("exact_review_targets") or []
        if (not missing and inp["assigned_agent"] == "reviewer" and "reviewer" not in products.values() and targets
                and _recent(task.get("assigned_at"), now) and all(ref in inp["inputs"] for ref in targets)
                and all(any(r in targets for r in refs) for refs in exports.values())):
            return {"task_id": inp["task_id"], "kind": "review", "targets": targets}
        if len(missing) != 1 or inp["assigned_agent"] != products[missing[0]] or not inp["inputs"]:
            continue
        filename = missing[0]
        order = " ".join([inp["goal"], *inp.get("acceptance", [])])
        if not re.search(r"(?<![\w./-])" + re.escape(filename) + r"(?![\w/-])", order, re.I):
            continue
        dependencies = task.get("dependencies") or []
        if not dependencies or not all(state["tasks"][d]["status"] == "DONE" for d in dependencies):
            continue
        for event in reversed(state["events"]):
            if (event["type"] == "source_handoff_received" and event["task_id"] == inp["task_id"]
                    and event["data"]["producer"] in dependencies and _recent(event["timestamp"], now)
                    and any(r in inp["inputs"] for r in event["data"]["refs"])):
                return {"task_id": inp["task_id"], "kind": "writer", "filename": filename}
    return None


def choose(engine, ready, now=None):
    now = time.time() if now is None else now
    state = engine.state
    plan = state["team_options"].get("clock_plan") or {}
    window = state.get("completion_window")
    if not window:
        reserve = plan.get("requester_reserve_s", 0.)
        if not reserve or plan.get("prior_completion_window"):
            return None
        # Both the global wall and this task's remaining credit must still cover
        # the protected minimum, even when an earlier model call overran the checkpoint.
        remaining = remaining_for_action(state, engine.store, now)
        allowance = min(45., reserve / 3, remaining - reserve * 2 / 3)
        if allowance < 12:
            return None
        selected = candidate(state, ready, now)
        if not selected:
            return None
        window = state["completion_window"] = {**selected, "expires": now + allowance, "allowance_s": allowance}
        engine._event("completion_window_opened", selected["task_id"], state["scenario"]["scope_id"],
                      **{key: value for key, value in window.items() if key != "task_id"})
        engine._save()
    if now >= window["expires"]:
        return None
    own = next((task for task in ready if task["input"]["task_id"] == window["task_id"]), None)
    if own:
        if window["kind"] == "writer" and any(
                m.get("source_task_id") == window["task_id"] and m.get("artifact_io") == "gateway"
                and m.get("filename") == window["filename"] for m in state["artifacts"].values()):
            return None  # The real export is now available for inspection at the checkpoint.
        return own
    reviewer = state["tasks"][window["task_id"]]
    if window["kind"] == "review" and reviewer["status"] == "DONE" and not window.get("leader_called"):
        for event in reversed(state["events"]):
            if event["type"] != "artifact_review_recorded" or event["task_id"] != window["task_id"]:
                continue
            passed = [row["ref"] for row in event["data"].get("items", [])
                      if row.get("verdict") == "pass" and row.get("read_event")]
            if all(target in passed for target in window["targets"]):
                leader = next((t for t in ready if t["input"]["task_id"] == state["root_task_id"]), None)
                if leader:
                    window["leader_called"] = True
                    engine._save()
                    return leader
            break
    return None


def allows_action(state, task, reply):
    window = state.get("completion_window")
    if not window:
        return True
    remaining = window["expires"] - time.time()
    if remaining <= 0:
        return False
    task_id = task["input"]["task_id"]
    if task_id != window["task_id"]:
        return (window.get("leader_called") and task_id == state["root_task_id"]
                and reply["kind"] in {"submit", "fail"})
    if reply["kind"] in {"accept", "submit", "fail"}:
        return True
    if reply["kind"] != "tool":
        return False
    name = reply["payload"]["tool_name"]
    args = reply["payload"]["arguments"]
    if name in {"files.read", "artifacts.import"}:
        return True
    if window["kind"] == "writer":
        if name == "files.write":
            return args.get("path") == window["filename"]
        return name == "artifacts.export" and args.get("paths") == [window["filename"]]
    if name == "code.test":
        # The execution service applies another 10 s transport allowance.
        available = int(remaining) - 11
        timeout = args.get("timeout_s", 60)
        if available < 1 or type(timeout) is not int or timeout < 1:
            return False
        args["timeout_s"] = min(timeout, available)
        return True
    return False
