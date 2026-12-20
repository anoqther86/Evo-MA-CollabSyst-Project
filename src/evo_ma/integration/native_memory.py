"""Private experience for an instructor-defined team, scoped to one session."""
from hashlib import sha256

from evo_ma.contracts import canonical_json


def remember(state, actor, memory):
    entries = state["memories"].setdefault(actor, [])
    if memory in entries:
        return
    # A later exceptional signature may retract a single source. Keep distinct
    # sources in history even when their advice is identical.
    entries.append(memory)
    del entries[:-8]


def _digest(value):
    return sha256(canonical_json(value).encode()).hexdigest()


def _source(state, run):
    # Disjoint from the hexadecimal IDs of actual signed packages.
    return "failure-" + _digest([state["session_id"], run["run_id"]])


# Only operator-defined procedures can enter memory from an unapproved task.
# Never copy a model proposal, question, review text, file or raw error.
_CAUTIONS = {
    "planning": "Check each deliverable has a producer, a different reviewer, and sufficient tool grants.",
    "deadline": "Budget time for independent checks and a revision. Stage completed outputs early.",
    "declined": "Recheck the current request against each user-facing deliverable before offering it for approval.",
    "submission": "Compare the commissioned outputs with ready exports. Supply every pending file exactly once.",
    "verdicts": "Give one verdict per assigned edition. Match each opened name, version and hash before returning.",
    "scope": "Reopen the selected version and check that reversing the requested edit restores the original bytes.",
    "revision": "Reproduce the reported finding, change only the affected work and retest the revised edition.",
    "review": "Open each assigned edition and verify its acceptance checks before returning independent verdicts.",
    "handoff": "Check which versions were actually submitted and authorized before relying on earlier work.",
    "release": "Confirm that every current deliverable has independent approval for the same edition.",
    "publish": "Check the authorized target and reviewed versions. Request separate human approval for each diff.",
    "production": "Stage the requested outputs and verify them against the current order before submitting.",
}


_PLANNING = {
    "submission": "Assign a clear output list per producer and schedule a completeness check before review.",
    "verdicts": "Specify which reviewer must independently check each exact edition and allow for reinspection.",
    "scope": "Bind the edit to one version and specify which outputs must remain unchanged.",
    "deadline": "Budget work orders to leave time for independent checks and revisions.",
    "declined": "Reconcile the commissioned deliverables against the latest request before assigning work.",
    "revision": "Include a correction and independent retest path in the plan.",
    "release": _CAUTIONS["release"],
    "publish": "Assign the publication order after independent checks and leave approval to the requester.",
}


def _reason(run, current):
    if run["status"] == "TIMED_OUT":
        return "deadline"
    if run["status"] == "REJECTED":
        return "declined"
    error = run.get("error") or ""
    if error.startswith("Submit precisely"):
        return "submission"
    if error.startswith("Give a decision on each"):
        return "verdicts"
    if error.startswith(("The proposal changes additional content", "Add the requested text exactly once")):
        return "scope"
    if not run["orders"]:
        return "planning"
    if any(r["verdict"] == "revise" for r in run["reviews"]):
        return "revision"
    if current is None:
        return "release"
    return current["capability"] if current["capability"] in {"review", "publish"} else "production"


def stage_failure(state, run):
    """Record a reversible diagnosis. It cannot be retrieved while the task is open."""
    if not run.get("learn_memory", True):
        return
    current = next((o for o in run["orders"] if o["status"] != "done"), None)
    lead = state["leader_id"]
    reason = _reason(run, current)
    # A failed model call may stop before a member_action can be recorded.
    participants = {(lead, "planning")}
    for event in run["events"]:
        if event["event"] == "member_action" and event.get("capability"):
            participants.add((event["actor"], event["capability"]))
    active = (current["actor_id"], current["capability"]) if current else None
    if active:
        participants.add(active)
    source = _source(state, run)
    count = len(run["events"])
    proof = _digest([source, run["status"], run["events"][-1:]])
    pending = {}
    for actor, capability in sorted(participants):
        hint = reason
        if capability == "planning":
            procedure = _PLANNING.get(reason, _CAUTIONS["planning"])
        elif active and (actor, capability) != active and reason not in ("deadline", "revision"):
            hint = "handoff"
            procedure = _CAUTIONS[hint]
        else:
            procedure = _CAUTIONS[hint]
        pending.setdefault(actor, []).append({
            "kind": "failure", "actor_id": actor, "source": source, "capability": capability,
            "outcome": run["status"], "evidence": [proof], "event_count": count, "category": hint,
            "lesson": "An earlier task ended without sign-off. " + procedure,
        })
    run["pending_failure_lessons"] = pending


def close_failure(state, run):
    """Promote only a stopped task the requester closes or explicitly rejects."""
    if not run.get("learn_memory", True) or run["status"] not in ("BLOCKED", "TIMED_OUT", "REJECTED"):
        return
    if "pending_failure_lessons" not in run:
        stage_failure(state, run)
    for actor, cautions in run.pop("pending_failure_lessons").items():
        for caution in cautions:
            remember(state, actor, caution)


def override(state, run):
    """An exceptional signature supplies neither success nor failure training."""
    run.pop("pending_failure_lessons", None)
    source = _source(state, run)
    for actor, entries in list(state["memories"].items()):
        entries[:] = [row for row in entries if row["source"] != source]
        if not entries:
            del state["memories"][actor]
