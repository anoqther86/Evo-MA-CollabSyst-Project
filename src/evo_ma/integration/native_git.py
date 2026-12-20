"""Git release orders. The controller owns destinations, credentials and approval.

The publishing member queues a request on reviewed inputs. Rendering a diff and
publishing it are separate requester commands against the current signed delivery.
"""
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from evo_ma.contracts import ArtifactRef, PreparedAction
from evo_ma.runtime.store import atomic_json
from evo_ma.tools.git_publish import GitPublisher
from .native_io import filename
from .native_signoff import reviewed_scope_files
from .publication import GitReleaseTarget


TOOLS = ("git.prepare", "git.publish")
GRANTS = {"files.read", *TOOLS}


def deployment(team, state):
    """Only host configuration can enable the tools. Never read task attachments here."""
    target = team.publication_target
    if target is None:
        root = Path(team.settings.data_dir)
        path = root / "git-targets" / (team.session_id + ".json")
        if not path.exists():
            return None
        config = json.loads(path.read_bytes())
        required = {"repository", "branch", "base_sha", "base_mirror", "destinations",
                    "author_name", "author_email", "message"}
        if (not isinstance(config, dict) or set(config) - required - {"allow_new_files"}
                or required - config.keys() or not isinstance(config["destinations"], dict)
                or any(not isinstance(config[k], str) or not config[k].isprintable()
                       for k in required - {"destinations"})
                or any(not isinstance(p, str) for p in config["destinations"].values())
                or not Path(config["base_mirror"]).is_absolute()
                or type(config.get("allow_new_files", False)) is not bool):
            raise ValueError("Invalid controller Git target configuration.")
        publisher = GitPublisher(root / "git-staging", author_name=config.pop("author_name"),
                                 author_email=config.pop("author_email"))
        target = GitReleaseTarget(publisher=publisher, **config)
    if not isinstance(target, GitReleaseTarget):
        raise ValueError("Expected a trusted Git release target.")
    if state["mode"] != "live" and not Path(target.repository).is_absolute():
        raise ValueError("Offline Git rehearsals require a local repository.")
    for name in target.destinations:
        filename(name)
    return target


def validate_order(order, previous, names, finals):
    if (not names or set(order.tools) != GRANTS or order.outputs or order.prior_drafts
            or order.required_checks or order.public_evidence_order):
        raise ValueError("Use a configured publish order with only files.read, git.prepare, git.publish "
                         "and no outputs, checks, drafts or searches.")
    reviewers = [previous[k] for k in order.depends_on if previous[k].capability == "review"]
    covered = {name for review in reviewers for key in review.depends_on for name in previous[key].outputs}
    if not set(names) <= (covered & finals):
        raise ValueError("The publication must depend on independent review of every configured deliverable.")


def select(run, target):
    names = sorted(target.destinations)
    refs = reviewed_scope_files(run, names, {})
    if not refs or not set(names) <= set(run["deliverables"]):
        raise ValueError("Git requires current independently approved customer files.")
    return refs


def queue(team, state, run, order, space, decide, log, checked):
    from . import native_skills, native_work

    target = deployment(team, state)
    if not target or target.binding_hash() != order.get("git_binding") or set(order["tools"]) != GRANTS:
        raise PermissionError("Git deployment or work order changed. Replan before publishing.")
    refs = select(run, target)
    actor = order["actor_id"]
    inputs = team._workspace_call(run, space.open_files, actor, refs, grants=order["tools"])
    advice = native_skills.retrieve(actor, run["goal"], state["memories"].get(actor, []),
                                    order=order, inputs=inputs, signed_receipts=state["receipts"])
    packet = {"your_teacher_role":team.actor(state, actor), "requester_task":run["goal"],
              "requester_updates":run["requirements"], "leader_order":order["goal"],
              "reviewed_files":refs, "your_experience":advice.memories}
    schema = {"title":"GitPreparation", "type":"object", "additionalProperties":False,
              "required":["tool"], "properties":{"tool":{"enum":["git.prepare", "decline"]}}}
    action = checked(native_work._decide, decide,
        "Queue git.prepare only for a requested Git release of these reviewed versions. Otherwise decline. "
        "This queues a preview after sign-off. Only the human can authorize the exact diff for git.publish.",
        packet, schema)
    if team._updates(state, run):
        return
    if action != {"tool":"git.prepare"}:
        raise ValueError("The assigned member did not request the authorized Git preparation.")
    order["git_request"] = {"actor_id":actor, "order_id":order["id"], "files":refs,
                            "depends_on":list(order["depends_on"]), "binding":target.binding_hash()}
    order.update(status="done", summary="Git preview requested after sign-off. No push authorized.")
    log(run, "member_action", actor=actor, order=order["id"], capability="publish", action="git.prepare",
        activity=order["activity"], opened=[r["sha256"] for r in refs], **advice.log_fields())


def summary(run):
    delivery = run.get("delivery") or {}
    if run["status"] != "SIGNED" or delivery.get("acceptance_mode") == "human_override":
        return None
    for order in run["orders"]:
        request = order.get("git_request")
        if (request and order["status"] == "done" and order["capability"] == "publish"
                and all(ref in delivery["files"] for ref in request["files"])):
            return {"status":"READY", "actor_id":order["actor_id"], "order_id":order["id"],
                    "run_id":run["run_id"], "delivery_id":delivery["delivery_id"],
                    **run.get("git_receipt", {})}


def expire(run, log):
    """Advancing to a new task closes any unexercised publication authority."""
    info = summary(run)
    if info and info["status"] in {"READY", "WAITING_HUMAN"}:
        run.setdefault("git_receipt", {})["status"] = "EXPIRED"
        log(run, "git_expired", order=info["order_id"], delivery_id=info["delivery_id"],
            action_hash=info.get("action_hash"))


def _preview(info, action):
    prepared = action.details["prepared"]
    return {**info, "target":action.details["target"], "diff":prepared["diff"],
            "file_sha256":prepared["file_sha256"]}


def release(team, state, rid, decision, action_hash, log):
    """Called under the session lock. No actor-supplied checkout, path or approval."""
    run = state["runs"][-1] if state["runs"] else None
    info = summary(run) if run and run["run_id"] == rid else None
    if not info or state["receipts"].get(info["delivery_id"]) != run["delivery"]:
        raise ValueError("Select the current normally signed delivery with a Git work order.")
    if info["status"] not in ("READY", "WAITING_HUMAN"):
        raise ValueError("This Git release already has a decision. Reconcile uncertain attempts manually.")
    if decision == "prepare":
        if action_hash is not None:
            raise ValueError("No action hash is accepted during preparation.")
    elif (decision not in ("approve", "deny") or info["status"] != "WAITING_HUMAN"
          or not action_hash or action_hash != info.get("action_hash")):
        raise ValueError("Review the prepared action and provide its exact hash.")
    order = next(o for o in run["orders"] if o["id"] == info["order_id"])
    request = order["git_request"]
    actor = info["actor_id"]
    team.actor(state, actor)
    scope = {"session":team.session_id, "run":rid, "delivery":info["delivery_id"], **request}
    if decision == "deny":
        run["git_receipt"]["status"] = "DENIED"
        log(run, "git_denied", actor="human", order=order["id"], action_hash=action_hash)
        atomic_json(team.path, state)
        return summary(run)

    target = deployment(team, state)
    if (not target or set(order["tools"]) != GRANTS or request["actor_id"] != actor
            or request["order_id"] != order["id"] or request["depends_on"] != order["depends_on"]
            or order.get("git_binding") != request["binding"]
            or target.binding_hash() != request["binding"] or select(run, target) != request["files"]):
        raise PermissionError("Publication grants, target or files changed.")
    inputs = []
    for ref in request["files"]:
        row = team.archived_file(ref)
        key = ArtifactRef(artifact_id=ref["artifact_id"], version=ref["version"],
                          sha256=ref["sha256"], media_type="text/plain")
        inputs.append((key, {ref["name"]: row["text"]}))
    if info["status"] == "READY":
        job = SimpleNamespace(request_id=uuid4().hex, run_id=rid, scope_id=team.session_id,
                              task_id=order["id"])
        action = target.prepare(job, inputs, seconds=60)
        bound = action.model_dump(mode="json", exclude={"action_hash"})
        bound["details"]["work_order"] = scope
        action = PreparedAction.model_validate(bound)
        run["git_action"] = action.model_dump(mode="json")
        run["git_receipt"] = {"status":"WAITING_HUMAN", "action_hash":action.action_hash}
        log(run, "git_prepared", actor=actor, order=order["id"], action_hash=action.action_hash,
            delivery_id=info["delivery_id"], files=request["files"])
        atomic_json(team.path, state)
        return _preview(summary(run), action)

    action = PreparedAction.model_validate(run["git_action"])
    if (action.action_hash != info["action_hash"] or action.details.get("work_order") != scope
            or action.artifact_refs != [key for key, _ in inputs]):
        raise PermissionError("The approved Git action no longer matches this work order.")
    if decision == "prepare":
        return _preview(info, action)

    # Persist approval before crossing the remote boundary. A process interruption
    # must never trigger a second push on resume or a repeated approval.
    receipt = run["git_receipt"]
    receipt["status"] = "PUBLISHING"
    log(run, "git_approved", actor="human", order=order["id"], action_hash=action_hash)
    atomic_json(team.path, state)
    try:
        result = target.publish(run["git_action"], seconds=60)
    except (OSError, RuntimeError, ValueError, KeyError):
        receipt["status"] = "UNKNOWN"
        log(run, "git_publish_result", actor=actor, order=order["id"], **receipt)
        atomic_json(team.path, state)
        raise
    receipt.update(status=result["status"], commit_sha=result["commit_sha"])
    log(run, "git_publish_result", actor=actor, order=order["id"], **receipt)
    atomic_json(team.path, state)
    return summary(run)
