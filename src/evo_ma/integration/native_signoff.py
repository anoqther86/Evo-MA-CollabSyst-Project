"""Construct a requester's offer from current commissioned outputs and their recorded checks."""
from hashlib import sha256

from evo_ma.contracts import canonical_json
from .public_files import public_name
from .native_delivery_scope import release_manifest


def current_submission(order, name, staged):
    """The last publicly submitted edition remains current while its author revises it."""
    for ref in order.get("files") or order.get("baseline", []):
        if ref["name"] == name and ref["owner"] == order["actor_id"] and ref in staged:
            return ref
    return None


def assigned_reviews(run, producer, ref):
    """For each assigned independent check, keep its latest active vote on this exact edition."""
    expected = {o["id"]:o["actor_id"] for o in run["orders"] if o["capability"] == "review"
                and producer["id"] in o["depends_on"] and o["actor_id"] != ref["owner"]}
    votes = {v["order_id"]:v for v in run["reviews"]
             if v["ref"] == ref and expected.get(v["order_id"]) == v["actor_id"]}
    return expected, votes


def reviewed_scope_files(run, names, bases):
    """Reuse only submitted, independently cleared editions on the current plan."""
    refs = []
    for name in dict.fromkeys([*names, *bases]):
        producer = next((o for o in run["orders"] if name in o["outputs"]), None)
        ref = current_submission(producer,name,run["staged_files"]) if producer else None
        if not ref or ref not in producer.get("files", []) or (name in bases and bases[name] != ref):
            return None
        if name in names:
            expected, votes = assigned_reviews(run,producer,ref)
            if not expected or any(votes.get(i, {}).get("verdict") != "pass" for i in expected):
                return None
            refs.append(ref)
    return refs


def override_offer(run, *, late, pending_updates=()):
    state = run["status"]
    stopped = state in {"BLOCKED", "TIMED_OUT", "CONTINUED_UNSIGNED"}
    if not stopped and not (late and state in {"PLANNING", "WORKING", "WAITING_HUMAN", "AWAITING_HUMAN"}):
        return None

    orders = run["orders"]
    producers = {name:order for order in orders for name in order["outputs"]}
    staged = run["staged_files"]
    refs, missing, warnings = [], [], []
    pending_updates = list(pending_updates)
    public_names, _ = release_manifest(run,pending_updates)
    for name in public_names:
        producer = producers.get(name)
        ref = current_submission(producer, name, staged) if producer else None
        if ref is None:
            missing.append(name)
            continue
        refs.append(ref)
        expected, current_votes = assigned_reviews(run, producer, ref)
        if not expected or any(current_votes.get(ident, {}).get("verdict") != "pass" for ident in expected):
            warnings.append(f"{name} v{ref['version']}: independent clearance is incomplete.")
        pending_revision = not producer.get("files") and name in producer.get("pending_outputs", producer["outputs"])
        if pending_revision:
            warnings.append(f"{name} v{ref['version']}: last submitted version; a newer submission was requested.")
        if pending_revision and producer.get("feedback"):
            warnings.append(f"{name} · Latest author feedback: {producer['feedback']}")
        # Returning a file for rework clears the active votes. Its findings still
        # matter when a requester elects to keep the same previously rejected bytes.
        votes = {}
        for entry in run["events"]:
            if entry["event"] == "independent_review" and entry["ref"] == ref:
                votes[entry["actor_id"],entry["order_id"]] = entry
        for entry in run["reviews"]:
            if entry["ref"] == ref:
                votes[entry["actor_id"],entry["order_id"]] = entry
        for entry in votes.values():
            if entry["verdict"] != "pass":
                warnings.append(f"{name} · {entry['actor_id']} requested a change: {entry['reason']} {entry.get('correction','')}".strip())
        decision = next((e for e in reversed(run["events"]) if e["event"] == "leader_final_check"
                         and ref in e.get("files", [])), None)
        if decision and decision.get("decision") == "revise" and decision.get("target") == name:
            warnings.append(f"{name} · The leader requested a change: {decision['reason']}")
        elif not decision and producer.get("feedback") and any(
                e["event"] == "leader_final_check" and e["reason"] == producer["feedback"] for e in run["events"]):
            # Older leader decisions carried the reason but lacked exact target references.
            warnings.append(f"{name} · Previously recorded leader feedback: {producer['feedback']}")
    if not refs:
        return None
    for row in pending_updates:
        warnings.append(f"Pending requester instruction has not been applied: {row['message']}")
    if run.get("error"):
        warnings.append(f"Task stopped: {run['error']}")
    if not run.get("delivery"):
        warnings.append("The leader has not released this package.")
    if late:
        warnings.append("The task deadline has passed.")
    packet = {
        "files":refs, "missing":missing, "warnings":warnings, "source_status":state,
        "late":late, "task_number":run["task_number"], "run_id":run["run_id"],
        "acceptance_mode":"human_override", "status":"AWAITING_OVERRIDE",
    }
    witness = [packet, run["goal"], run["requirements"], run["revision_count"], run["reviews"]]
    if pending_updates:
        witness.append([row["id"] for row in pending_updates])
    packet["delivery_id"] = sha256(canonical_json(witness).encode()).hexdigest()
    packet["documents"] = [{"name":r["name"], "ref":r, **public_name(r["name"], r)} for r in refs]
    return packet
