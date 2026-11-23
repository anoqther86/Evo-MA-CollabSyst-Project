"""Session wall time and per-assignment working time across human waits and retries."""
from datetime import datetime
import time

from evo_ma.contracts import TERMINAL_STATUSES


class TimeBudgetExhausted(ValueError):
    pass


def _epoch(value):
    return datetime.fromisoformat(value).timestamp() if value else None


def _clip(value):
    return round(max(0., value), 2)


def _queued_answers(snapshot, store):
    if store is None or not hasattr(store, "inbox_dir"):
        return {}
    # Team admission writes this exact file only after validating the bound reply.
    from evo_ma.runtime.store import safe_id
    folder = store.inbox_dir(snapshot["run_id"])
    times = {}
    for request_id in snapshot.get("clock_ledger", {}).get("waiting_questions", []):
        path = folder / ("answer-" + safe_id(request_id) + ".json")
        try:
            times[request_id] = path.stat().st_mtime
        except FileNotFoundError:
            pass
    return times


def _human_seconds(snapshot, now, store=None):
    ledger = snapshot.get("clock_ledger", {})
    paused = ledger.get("human_seconds", 0.)
    since = ledger.get("paused_since")
    if since is None:
        return paused
    # Once a valid answer is queued, scheduling/dispatch delay belongs to the team.
    queued = _queued_answers(snapshot, store)
    if queued:
        now = min(now, min(queued.values()))
    intervals = []
    if store is not None:
        from .question_dialogue import work_intervals
        intervals = work_intervals(store, snapshot["run_id"], now)
    # Several real questions can overlap, but a working agent consumes the shared clock once.
    cursor = since
    for start, end in sorted(intervals):
        if end <= cursor or start >= now:
            continue
        paused += max(0., start - cursor)
        cursor = max(cursor, min(now, end))
    return paused + max(0., now - cursor)


def _attempt(snapshot, now, store=None):
    start = snapshot.get("started_epoch")
    if start is None:
        return float(snapshot.get("execution_time_s") or 0.), 0.
    end = _epoch(snapshot.get("finished_at")) or now
    wall = max(0., end - start)
    if snapshot.get("status") in TERMINAL_STATUSES and snapshot.get("execution_time_s") is not None:
        wall = snapshot["execution_time_s"]
    return wall, min(wall, _human_seconds(snapshot, end, store))


def remaining_for_action(snapshot, store=None, now=None):
    now = time.time() if now is None else now
    plan = snapshot.get("team_options", {}).get("clock_plan")
    if not plan:
        return max(0., snapshot["deadline_epoch"] - now)
    wall, paused = _attempt(snapshot, now, store)
    work_left = plan["task_work_limit_s"] - plan["previous_work_s"] - (wall - paused)
    return max(0., min(work_left, snapshot["deadline_epoch"] - now))


def allocate(state, entry, snapshot_for):
    """Called under the session lock, before the entry is persisted."""
    policy = state.get("workflow_policy", {})
    runs = state["runs"]
    current = _epoch(entry["assigned_at"])
    first = _epoch(runs[0]["assigned_at"]) if runs else current
    count = policy.get("task_count")
    seconds = policy.get("session_seconds")
    limit = first + seconds if seconds is not None else None
    outside = max(0., limit-current) if limit is not None else None
    revision = entry.get("revision_of") is not None
    index = sum(not row.get("revision_of") for row in runs) + int(not revision)
    if count is not None and index > count:
        raise TimeBudgetExhausted("The announced number of assignments has been reached.")
    if outside == 0:
        raise TimeBudgetExhausted("Session wall time has expired.")
    used = prior_wall = prior_inspection = 0.
    if revision:
        prior = runs[-1]
        prior_clock = prior.get("clock_plan", {})
        old = snapshot_for(state, prior)
        span, waiting = _attempt(old, current)
        used = prior_clock.get("previous_work_s", 0.) + span - waiting
        prior_wall = prior_clock.get("previous_run_seconds", 0.) + span
        prior_inspection = prior_clock.get("previous_inspection_s", 0.)
        decided = _epoch((prior.get("delivery_decision") or {}).get("decided_at"))
        finished = _epoch(old.get("finished_at"))
        if decided and finished:
            prior_inspection += max(0., decided - finished)
        task_limit = prior_clock.get("task_work_limit_s", old.get("budget", {}).get("timeout_s", 1200))
        task_start = prior_clock.get("task_start", _epoch(prior["assigned_at"]))
    else:
        explicit = entry["options"].get("budget", {}).get("timeout_s")
        task_limit = outside/max(1, (count or index) - index + 1) if outside is not None else explicit or 1200
        if explicit is not None:
            task_limit = min(task_limit, explicit)
        task_start = current
    if used >= task_limit:
        raise TimeBudgetExhausted("This assignment has used its working-time allocation.")
    # Keep a single, cumulative reserve per assignment, including across restarts.
    reserve = 0.
    if revision:
        if entry.get("continuation_kind") != "requester_revision":
            reserve = prior_clock.get("requester_reserve_s", 0.)
    elif (state.get("require_delivery_approval") and seconds is not None
          and policy.get("max_revisions", 2) and task_limit >= 120.):
        reserve = min(135., task_limit * .30)
    if reserve and used >= task_limit-reserve:
        raise TimeBudgetExhausted("The remaining assignment time is reserved for a requester revision.")
    entry["clock_plan"] = {
        "session_start":first, "session_deadline":limit, "task_number":index, "task_count":count,
        "task_start":task_start, "task_work_limit_s":task_limit, "previous_work_s":used,
        "previous_run_seconds":prior_wall, "previous_inspection_s":prior_inspection,
        "requester_reserve_s":reserve,
        "prior_completion_window":bool(revision and (old.get("completion_window") or prior_clock.get("prior_completion_window"))),
        "prior_checkpoint_export":bool(revision and (old.get("checkpoint_export") or prior_clock.get("prior_checkpoint_export"))),
    }
    if (outside is not None and state.get("require_delivery_approval") and revision
            and entry.get("continuation_kind") == "requester_revision"):
        # This is time inside the original session wall for projecting and
        # returning the final checkpoint. Task work credit and retries retain
        # their original budgets; earlier tasks normally hit their own cap first.
        entry["clock_plan"]["return_reserve_s"] = min(8., .1 * min(outside, task_limit - used))


def requester_checkpoint_due(snapshot, store, now=None):
    """Check only between steps. Leave the active call and the hard deadline intact."""
    plan = snapshot.get("team_options", {}).get("clock_plan") or {}
    reserve = plan.get("requester_reserve_s", 0.)
    if not reserve:
        return False
    now = time.time() if now is None else now
    wall, paused = _attempt(snapshot, now, store)
    spent = plan["previous_work_s"] + wall - paused
    # Human think time pauses work; it still consumes the presentation wall budget.
    outer = plan["session_deadline"]-now if plan.get("session_deadline") else float("inf")
    return min(plan["task_work_limit_s"]-spent, outer) <= reserve


def sync_clock(snapshot, store, now=None):
    """Persist only human-only wait intervals; an active sibling continues consuming work time."""
    plan = snapshot.get("team_options", {}).get("clock_plan")
    if not plan:
        return
    now = time.time() if now is None else now
    clock = snapshot.setdefault("clock_ledger", {"human_seconds":0.})
    waiting = snapshot["status"] == "WAITING_HUMAN" and not any(
        task["status"] in {"READY","RUNNING","WAITING_TOOL"} or
        (task["status"] == "OFFERED" and not task.get("offer_answered"))
        for task in snapshot["tasks"].values())
    if waiting and "paused_since" not in clock:
        clock["paused_since"] = now
        clock["waiting_questions"] = [key for key, request in snapshot["requests"].items()
                                      if request["type"] == "human" and request["status"] == "PENDING"]
    elif "paused_since" in clock and not waiting:
        clock["human_seconds"] = _human_seconds(snapshot, now, store)
        del clock["paused_since"]
        clock.pop("waiting_questions", None)
    remaining = plan["task_work_limit_s"] - plan["previous_work_s"]
    # Legacy unplanned groups retain the configured hard wall deadline (normally 1200 s).
    outer = plan["session_deadline"] or (snapshot["started_epoch"] + snapshot["budget"]["timeout_s"])
    outer -= plan.get("return_reserve_s", 0.)
    deadline = outer if waiting else min(outer, snapshot["started_epoch"] + remaining + clock["human_seconds"])
    snapshot["deadline_epoch"] = deadline
    for request in snapshot["requests"].values():
        if request["type"] == "human" and request["status"] == "PENDING":
            request["deadline_epoch"] = deadline


def _opened(result, task_id):
    return [r["opened_artifact"] for r in result.get("tool_receipts", [])
            if r["task_id"] == task_id and r["tool_name"] == "files.read" and r.get("ok")
            and r.get("truncated") is False and r.get("opened_artifact")]


def _handoff(result):
    flow = result.get("revision_workflow")
    if not flow:
        return None
    view = {"stage": flow["stage"], "review_round": flow.get("round", 0)}
    review = next((row for row in result.get("tasks", [])
                   if row["task_id"] == flow.get("review_task_id")), None)
    if review and flow["stage"] not in {"scheduled", "writing"}:
        opened = _opened(result, review["task_id"])
        candidates = flow.get("candidate_refs", [])
        sources = flow.get("source_refs", [])
        for group, refs in (("candidates", candidates), ("sources", sources),
                            ("baselines", [r for r in review["inputs"] if r not in candidates and r not in sources])):
            view[group] = {"assigned": len(refs), "opened": sum(ref in opened for ref in refs)}
        view.update(reviewer=review["actor_id"], review_task_id=review["task_id"])
    return view


def _waiting(result, queued):
    review = (result.get("delivery_review") or {}).get("status")
    rows = []
    if review == "AWAITING_HUMAN":
        rows.append({"actor":"human", "activity":"inspect delivery"})
    if (result.get("current_result") or {}).get("status") == "INCOMPLETE":
        rows.append({"actor":"human", "activity":"inspect partial result"})
    for request in result.get("pending_requests", []):
        dialogue = (request.get("dialogue") or {}).get("stage")
        if request["request_id"] in queued:
            rows.append({"actor":request["actor_id"], "activity":"resume with queued reply", "request_id":request["request_id"]})
        elif dialogue == "EXPLAINING":
            rows.append({"actor":request["actor_id"], "activity":"explaining question", "request_id":request["request_id"]})
        else:
            rows.append({"actor":"human", "activity":"confirm answer" if dialogue == "CONFIRM_ANSWER" else "reply",
                         "requested_by":request["actor_id"], "request_id":request["request_id"]})
    for task in result.get("tasks", []):
        if task["status"] not in {"RUNNING","READY","OFFERED","WAITING_TOOL"}:
            continue
        actor = task["actor_id"]
        row = {"actor":actor, "activity":task["status"].lower(), "work_order":task["task_id"]}
        if task.get("inputs") and (task.get("slot")=="reviewer" or task.get("task_kind")=="review"):
            refs = task["inputs"]
            opened = _opened(result,task["task_id"])
            row.update(files_assigned=len(refs), files_opened=sum(ref in opened for ref in refs))
        rows.append(row)
    return rows


def status_line(result):
    progress = result.get("progress")
    if not progress:
        return result["status"]
    def duration(seconds):
        if seconds is None:
            return "unbudgeted"
        minutes, seconds = divmod(int(seconds), 60)
        return f"{minutes}:{seconds:02d}"
    waiting = []
    for row in progress["waiting_on"]:
        detail = f"{row['actor']} ({row['activity']})"
        if row.get("requested_by"):
            detail += f" for {row['requested_by']}"
        if "files_opened" in row:
            detail += f" {row['files_opened']}/{row['files_assigned']} files opened"
        waiting.append(detail)
    handoff = progress.get("handoff")
    if handoff:
        detail = "revision " + handoff["stage"]
        counts = [f"{handoff[k]['opened']}/{handoff[k]['assigned']} {k} opened"
                  for k in ("candidates", "sources", "baselines") if k in handoff and handoff[k]["assigned"]]
        waiting.append(detail + (" · " + ", ".join(counts) if counts else ""))
    if progress["session_deadline_reached"] and not progress["session_complete"]:
        waiting.append("session deadline reached")
    reserve = ""
    if progress.get("requester_reserve_s"):
        reserve = (f", first pass remaining {duration(progress['initial_phase_remaining_s'])}"
                   f", reserved for feedback {duration(progress['requester_reserve_s'])}")
    return (f"Task {progress['task_number'] or '?'}/{progress['task_count'] or '?'} | "
            f"work elapsed {duration(progress['task_work_elapsed_s'])}, "
            f"remaining {duration(progress['task_work_remaining_s'])}{reserve}"
            f"{' (paused)' if progress['work_clock_paused'] else ''} | "
            f"session elapsed {duration(progress['session_elapsed_s'])}, "
            f"remaining {duration(progress['session_remaining_s'])} | "
            f"{', '.join(waiting) or result['status']}")


def project(state, entry, snapshot, result, store=None, now=None):
    now = time.time() if now is None else now
    plan = entry.get("clock_plan", {})
    start = snapshot.get("started_epoch") or _epoch(entry.get("assigned_at")) or now
    wall, paused = _attempt(snapshot, now, store)
    work = plan.get("previous_work_s", 0.) + wall - paused
    limit = plan.get("task_work_limit_s",snapshot.get("budget", {}).get("timeout_s",1200))
    outer = plan.get("session_deadline")
    decision = entry.get("progression_decision") or entry.get("delivery_decision") or {}
    done = result.get("status") in TERMINAL_STATUSES
    finished = _epoch(snapshot.get("finished_at"))
    # For a gated run keep the external clock ticking through inspection.
    historical = bool(state.get("runs") and state["runs"][-1]["run_id"] != entry["run_id"])
    last_task = plan.get("task_count") is None or plan.get("task_number") == plan["task_count"]
    completed = (done and last_task and (not state.get("require_delivery_approval")
                 or decision.get("status") in {"APPROVED","ACCEPTED_CURRENT","CONTINUED_UNSIGNED"}))
    end = ((_epoch(decision.get("decided_at")) or finished or now) if historical or completed else now)
    awaiting_delivery = (result.get("delivery_review") or {}).get("status")=="AWAITING_HUMAN"
    inspecting = not entry.get("progression_decision") and (
        awaiting_delivery or (result.get("current_result") or {}).get("status")=="INCOMPLETE")
    inspection = plan.get("previous_inspection_s", 0.)
    if finished and (inspecting or decision):
        inspection += max(0., (_epoch(decision.get("decided_at")) or end) - finished)
    explaining = any((r.get("dialogue") or {}).get("stage")=="EXPLAINING" for r in result.get("pending_requests",[]))
    queued = _queued_answers(snapshot, store)
    waiting = _waiting(result, queued)
    if entry.get("progression_decision"):
        waiting = []
    if done and not historical and not last_task and decision.get("status") in {"APPROVED", "ACCEPTED_CURRENT", "CONTINUED_UNSIGNED"}:
        waiting.append({"actor":"human", "activity":"provide next task"} if not state.get("task_queue")
                       else {"actor":"coordinator", "activity":"start queued task"})
    result["progress"] = {"task_number":plan.get("task_number"), "task_count":plan.get("task_count"),
        "attempt_elapsed_s":_clip(wall), "task_elapsed_s":_clip(end-plan.get("task_start",start)), "task_work_elapsed_s":_clip(work),
        "task_work_remaining_s":_clip(limit-work), "task_work_limit_s":_clip(limit),
        "task_human_wait_s":_clip(plan.get("previous_run_seconds",0.)-plan.get("previous_work_s",0.)+paused+inspection),
        "session_elapsed_s":_clip(end-plan.get("session_start",start)),
        "session_remaining_s":_clip(outer-end) if outer is not None else None,
        "work_clock_paused":(snapshot.get("clock_ledger",{}).get("paused_since") is not None and not explaining
                             and not queued) or inspecting,
        "session_complete":completed, "session_deadline_reached":outer is not None and end >= outer,
        "waiting_on":waiting}
    if plan.get("requester_reserve_s"):
        result["progress"]["requester_reserve_s"] = _clip(plan["requester_reserve_s"])
        result["progress"]["initial_phase_remaining_s"] = _clip(
            min(limit-work, outer-end if outer is not None else limit-work)-plan["requester_reserve_s"])
    if handoff := _handoff(result):
        result["progress"]["handoff"] = handoff
    from .delivery_progress import metrics
    result["progress"].update(metrics(snapshot))
