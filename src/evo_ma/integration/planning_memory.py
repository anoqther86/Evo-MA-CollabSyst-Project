"""Controller validation and idempotent persistence of optional Coordinator feedback."""
import time

from evo_ma.contracts import ExperienceProposal, TERMINAL_STATUSES, canonical_json


LESSON_KEY = "_planning_lesson"


def bound_lesson(state):
    """An optional malformed/oversized lesson cannot invalidate an otherwise valid submission."""
    if not isinstance(state, dict) or LESSON_KEY not in state:
        return state
    clean = {key: value for key, value in state.items() if key != LESSON_KEY}
    try:
        proposal = ExperienceProposal.model_validate(state[LESSON_KEY])
        if not proposal.trigger.strip() or not proposal.lesson.strip():
            return clean
        if len(canonical_json(state).encode("utf-8")) <= 8192:
            return state
    except (TypeError, ValueError):
        pass
    return clean


def pending_learning(state):
    if state["status"] not in TERMINAL_STATUSES or state.get("team_options", {}).get("learn_memory") is not True:
        return False
    return ((state["status"] == "DONE" and any("planning_lesson_candidate" in task for task in state["tasks"].values()))
            or any(_outcome_candidate(state, task) for task in state["tasks"].values()))


def _outcome_candidate(state, task):
    inp = task.get("input")
    if (not inp or task.get("outcome_reflected") or task.get("status") not in TERMINAL_STATUSES
            or inp["scope_id"] != state.get("scenario", {}).get("scope_id")):
        return None
    events = [e for e in state["events"] if e["task_id"] == inp["task_id"] and e["scope_id"] == inp["scope_id"]]
    terminal = next((e for e in reversed(events) if e["type"] == "task_terminal"), None)
    if not terminal:
        return None
    receipts = {e["event_id"]: e for e in events if e["type"] == "tool_receipt"}
    steps = []
    for obs in task["observations"]:
        if obs["type"] != "tool":
            continue
        receipt = next((receipts[eid] for eid in obs["evidence_event_ids"] if eid in receipts), None)
        request = state["requests"].get(obs["request_id"], {})
        if not receipt or receipt["data"].get("request_id") != obs["request_id"] or request.get("task_id") != inp["task_id"]:
            continue
        tool = (request.get("payload") or {}).get("tool_name") or (obs["payload"].get("data") or {}).get("tool_name")
        if tool:
            steps.append((tool, bool(receipt["data"]["ok"]), receipt["event_id"]))
    refs = [r for r in task.get("artifact_refs", []) if state["artifacts"].get(f"{r['artifact_id']}:{r['version']}", {})
            .get("source_task_id") == inp["task_id"]]
    # A group decision can be learned from a real returned work order even if the leader used no tool.
    children = [child for cid in task.get("children", []) if (child := state["tasks"].get(cid))
                and child["input"]["scope_id"] == inp["scope_id"] and child["status"] in TERMINAL_STATUSES]
    if not steps and not children and not task.get("formal_review"):
        return None
    trigger = inp["goal"][:300]
    recent = list(dict.fromkeys(name for name, ok, _ in steps if ok))[-4:]
    failed = list(dict.fromkeys(name for name, ok, _ in steps if not ok))[-3:]
    evidence = list(dict.fromkeys([eid for _, _, eid in steps[-5:]] + [terminal["event_id"]]))
    if children:
        outcomes = ", ".join(f"{s}: {sum(c['status'] == s for c in children)}" for s in sorted({c["status"] for c in children}))
        lesson = f"Child work orders returned {outcomes}. Match their actual outputs to the planned handoffs before delivery."
    elif task.get("formal_review"):
        review = task["formal_review"]
        lesson = (f"Prior review concluded {review['verdict']} after inspecting {len(review['reviewed_artifacts'])} "
                  "versioned inputs. Recheck these conditions against the new version: " + review["summary"][:320])
    elif recent:
        lesson = ("Previously completed tool steps: " + ", ".join(recent) + f". The work order ended {task['status']} "
                  + f"with {len(refs)} own versioned deliveries. Check new receipts before relying on that sequence.")
    else:
        lesson = "The earlier work order produced no successful tool receipt. Revise the inputs or ask the leader for help before repeating it."
    avoid = ("Before repeating " + ", ".join(failed) + ", resolve the earlier tool failure.") if failed else ""
    return ExperienceProposal(trigger=trigger, lesson=lesson, avoid=avoid, evidence_event_ids=evidence)


def _learn_from_outcome(dispatcher, task, proposal):
    inp = task["input"]
    task["outcome_reflected"] = True
    try:
        store = dispatcher.tools.memory_for(inp["assigned_agent"], inp["scope_id"], task_id=inp["task_id"],
            evidence_event_ids=proposal.evidence_event_ids, source_artifacts=task.get("artifact_refs", []), read_only=False)
        entry = store.add_verified(proposal)
    except (OSError, ValueError, PermissionError) as error:
        dispatcher._event("outcome_memory_skipped", inp["task_id"], inp["scope_id"], reason=type(error).__name__)
    else:
        dispatcher._event("memory_formed", inp["task_id"], inp["scope_id"], memory_id=entry.memory_id,
            source_event_id=proposal.evidence_event_ids[-1], source_run_id=dispatcher.state["run_id"],
            evidence_event_ids=proposal.evidence_event_ids, provenance="work-order-outcome")


def finish_lessons(dispatcher):
    """Called under the run lock after its DONE snapshot is durable. The store deduplicates retries."""
    state = dispatcher.state
    for task in state["tasks"].values():
        outcome = _outcome_candidate(state, task)
        if outcome:
            _learn_from_outcome(dispatcher, task, outcome)
        if state["status"] != "DONE":
            continue
        if "planning_lesson_candidate" not in task:
            continue
        candidate = task.pop("planning_lesson_candidate")
        inp = task["input"]
        if inp["assigned_agent"] != "coordinator" or task["status"] != "DONE":
            continue
        observed = {event_id for item in task["observations"] for event_id in item["evidence_event_ids"]}
        visible = {event["event_id"] for event in state["events"] if event["scope_id"] == inp["scope_id"]
                   and event["event_id"] in observed}
        started = time.monotonic()
        try:
            proposal = ExperienceProposal.model_validate(candidate)
            if not set(proposal.evidence_event_ids) <= visible or not proposal.trigger.strip() or not proposal.lesson.strip():
                raise ValueError("Missing evidence")
            store = dispatcher.tools.memory_for("coordinator", inp["scope_id"], task_id=inp["task_id"],
                                                evidence_event_ids=visible, source_artifacts=task["artifact_refs"],
                                                read_only=False)
            entry = store.add_verified(proposal)
        except Exception as error:
            # Learning is ancillary to delivery. Do not leak candidate text or storage paths.
            dispatcher._event("planning_memory_skipped", inp["task_id"], inp["scope_id"],
                              reason=type(error).__name__)
        else:
            dispatcher._event("memory_formed", inp["task_id"], inp["scope_id"], memory_id=entry.memory_id,
                              source_event_id=proposal.evidence_event_ids[0], source_run_id=state["run_id"],
                              evidence_event_ids=proposal.evidence_event_ids, provenance="coordinator-planning",
                              elapsed_ms=(time.monotonic() - started) * 1000)
