"""Controller validation and idempotent persistence of optional Coordinator feedback."""
import time

from evo_ma.contracts import ExperienceProposal, canonical_json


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
    return (state["status"] == "DONE" and state.get("team_options", {}).get("learn_memory") is True
            and any("planning_lesson_candidate" in task for task in state["tasks"].values()))


def finish_lessons(dispatcher):
    """Called under the run lock after its DONE snapshot is durable. The store deduplicates retries."""
    state = dispatcher.state
    for task in state["tasks"].values():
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
