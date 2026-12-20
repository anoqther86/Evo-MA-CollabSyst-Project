"""Check in on an active examiner using time spent by that examiner on the assigned versions."""
from copy import deepcopy

from evo_ma.contracts import TERMINAL_STATUSES
from .review_ledger import _matching_read


def _work(state, task):
    task_id = task["input"]["task_id"]
    steps = [e["data"] for e in state["events"] if e["type"] == "role_step" and e["task_id"] == task_id
             and not e["data"].get("superseded")]
    return len(steps), sum((s.get("elapsed_ms") or 0) / 1000 for s in steps)


def _coverage(task):
    return [ref for ref in task["input"]["inputs"] if _matching_read(task, ref)]


def check(engine):
    state = engine.state
    root = state["tasks"][state["root_task_id"]]
    if root["status"] in TERMINAL_STATUSES or root["input"]["assigned_agent"] != "coordinator":
        return False
    limit = (state.get("team_options", {}).get("clock_plan") or {}).get("task_work_limit_s", 600)
    interval = min(45., max(5., limit / 6))
    changed = False
    for task in state["tasks"].values():
        inp = task["input"]
        if (task["status"] != "READY" or inp["scope_id"] != root["input"]["scope_id"] or
                inp["assigned_agent"] != "reviewer" or not inp["inputs"] or not
                (inp["task_kind"] == "review" or task.get("assessment_assignment") or task.get("exact_review_targets"))):
            continue
        steps, seconds = _work(state, task)
        coverage = _coverage(task)
        assignment = [inp["inputs"], inp.get("acceptance", []), task.get("revision", 0)]
        watch = task.get("review_watch")
        if watch is None or watch["assignment"] != assignment or coverage != watch["opened"]:
            task["review_watch"] = {"assignment":deepcopy(assignment), "opened":coverage,
                                    "since":seconds if watch or coverage else 0.}
            changed = True
            continue
        elapsed = seconds - watch["since"]
        checked = watch.get("check_step")
        if elapsed < interval or (checked is not None and (steps <= checked or elapsed < 2 * interval)):
            continue
        stalled = checked is not None
        message = ("The examiner returned no new evidence or verdict after the Leader's check-in. "
                   "Identify any usable reviewed files and report the outstanding check and its effect to the requester."
                   if stalled else "Leader check-in: which assigned versions have you opened, what substantive "
                   "requirement is still at issue, and can you give a grounded decision now? Finish the current "
                   "review or identify the specific missing evidence for the Leader.")
        payload = {"review_task":inp["task_id"], "opened_versions":coverage, "request":message,
                   "active_seconds_without_progress":round(elapsed, 2), "clearance":False}
        event = engine._event("review_escalated" if stalled else "leader_review_check_in",
                              inp["task_id"], inp["scope_id"], **payload)
        for recipient in (root, task):
            engine._observation(recipient, event, "review", "pending", payload, [event])
        if stalled:
            engine._finish(task, "BLOCKED", message)
        else:
            watch["check_step"] = steps
        changed = True
    return changed
