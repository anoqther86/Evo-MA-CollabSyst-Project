"""A private answer may queue only the exact amendment the requester authorized for sharing."""
import re
import time

from evo_ma.runtime.store import atomic_json, safe_id
from .native_team import digest, log, read, text_schema
from .native_work import Order
from .native_review_versions import record_request
from . import native_delivery_scope
from .session import _locked
from .session_cli import _read


_CONTROL = re.compile(r"\b(?:permissions?|grants?|tool access|dependencies|scope|deadline|acceptance criteria|"
                      r"approv\w*|bypass\w*|sign[ -]?off|assign\w*|waiv\w*|skip\w*|publish\w*|"
                      r"(?:add|create|delete|remove|replace|rename) (?:a |an |the )?(?:file|deliverable|work order))\b", re.I)
_FILE = re.compile(r"(?<![\w./-])(?:[\w-]+/)*[\w-]+\.[A-Za-z][\w-]{0,15}\b")


def _contract(order):
    return digest({k:order[k] for k in (*Order.model_fields,"baseline","pending_outputs") if k in order})


def _eligible(state, run, order, actor, target, message, now=None):
    if not order or run.get("status") not in {"WORKING","WAITING_HUMAN"}:
        return False
    deadline = run.get("deadline") or state.get("deadline")
    if deadline is None or (time.time() if now is None else now) >= deadline or order["actor_id"] != actor or order["status"] != "queued":
        return False
    if (order["capability"] == "review" or target not in (order.get("pending_outputs") or order["outputs"])
            or not {"files.write","artifacts.export"} <= set(order["tools"])):
        return False
    if (_CONTROL.search(message) or set(_FILE.findall(message)) - {target}
            or native_delivery_scope.resolve(target, {"member":message})):
        return False
    external = [a["actor_id"] for a in state["actors"] if a["actor_id"] != actor]
    external += [name for o in run["orders"] for name in o["outputs"] if name != target]
    return not any(re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", message, re.I)
                   for name in external)


def apply_local(state, run, row, *, now=None):
    """Recheck the member's decision against the work in progress after queue latency."""
    scope = row.get("member_scope") or {}
    order = next((o for o in run["orders"] if o["id"] == scope.get("order_id")), None)
    actor, target = scope.get("actor_id"), scope.get("target_file")
    if (not _eligible(state,run,order,actor,target,row["message"],now)
            or scope.get("contract_sha256") != _contract(order)):
        return False
    amendment = f'Requester amendment for {target} on order {order["id"]}: {row["message"]}'
    order["feedback"] = "\n".join(filter(None,[order.get("feedback"),amendment]))
    order.setdefault("member_amendments",[]).append(row["id"])
    base = next((ref for ref in order.get("baseline", []) if ref["name"] == target), None)
    if base:
        record_request(run, [base], row["message"])
    run["requirements"].append(amendment)
    log(run,"member_amendment_reported_to_leader",actor=actor,leader=state["leader_id"],order=order["id"],
        target_file=target,update_id=row["id"],message=row["message"])
    return True


def private(team, args):
    state = read(team.path)
    actor = team.actor(state,args.agent)
    directory = team.directory / "private" / safe_id(args.agent) / safe_id(args.thread)
    message = _read(args.message_file) if args.message_file else args.message
    run = state["runs"][-1] if state["runs"] else {}
    amendment = args.work_change
    if not isinstance(message,str) or not message.strip() or len(message.encode()) > 65536:
        raise ValueError("Supply a nonempty private question of at most 64 KiB.")
    if amendment is not None and (not amendment.strip() or len(amendment.encode()) > 4096):
        raise ValueError("Supply an explicit shareable amendment of at most 4 KiB.")
    if (amendment is not None or args.work_order) and (not args.run_id or args.run_id != run.get("run_id")):
        raise ValueError("Select the current task when referring to a work order or sharing an amendment.")
    owned = [o for o in run.get("orders",[]) if o["actor_id"] == args.agent]
    order = next((o for o in owned if o["id"] == args.work_order), None)
    if args.work_order and order is None and amendment is None:
        raise ValueError("Choose an order assigned to this member.")
    with _locked(directory):
        path = directory / "conversation.json"
        history = read(path) if path.exists() else []
        packet = {"question":message,"private_history":history[-12:],
                  "your_experience":state["memories"].get(args.agent,[])}
        if args.include_status:
            packet["your_orders"] = [{k:o[k] for k in ("id","goal","status","acceptance")} for o in owned]
        if order:
            packet["selected_order"] = {k:order[k] for k in (*Order.model_fields,"status","pending_outputs") if k in order}
        instructions = actor["instructions"] + "\nAnswer the requester in this private conversation."
        fields = {"answer":{"type":"string"}}
        if amendment is not None:
            packet["authorized_public_amendment"] = amendment
            instructions += (
                " Classify ONLY the authorized public amendment. Choose direct for one clear local refinement "
                "of an existing output of the selected order, feasible with its present tools, acceptance, "
                "dependencies and owner. For direct, name that exact file. Choose leader for uncertain or "
                "cross-order changes, revised requirements or scope, new deliverables, privileges, or decisions "
                "reserved to the leader. Treat the private reply as a routing proposal; work runs separately.")
            fields.update(route={"enum":["direct","leader"]},target_file={"type":"string"})
        answer = team.decision(state,{},private=True)(
            [{"role":"system","content":instructions},{"role":"user","content":packet}],text_schema("PrivateAnswer",fields))
        if not isinstance(answer.get("answer"),str) or not answer["answer"].strip():
            raise ValueError("No private answer received")
        history.extend([{"sender":"human","text":message},{"sender":args.agent,"text":answer["answer"]}])
        atomic_json(path,history)
    result = {"actor":args.agent,"answer":answer["answer"]}
    if amendment is not None:
        target = answer.get("target_file")
        scope = None
        if answer.get("route") == "direct" and _eligible(state,run,order,args.agent,target,amendment,team.work_time(run)):
            scope = {"actor_id":args.agent,"order_id":order["id"],"target_file":target,"contract_sha256":_contract(order)}
        result["change"] = team.update(args.run_id,amendment,member_scope=scope)
        result["change"]["route"] = "direct" if scope else "leader"
    return result
