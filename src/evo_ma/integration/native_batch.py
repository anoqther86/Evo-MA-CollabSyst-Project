"""Track partial receipts within one commissioned order. Only a complete order can advance."""
from hashlib import sha256

from evo_ma.contracts import canonical_json
from . import native_evidence


def _digest(parts):
    return sha256(canonical_json(parts).encode()).hexdigest()


def _commission(order):
    # Revision access to the author's own baseline can be granted between inspections.
    return {k:order.get(k) for k in ("id", "actor_id", "capability", "activity", "goal",
            "acceptance", "outputs", "depends_on", "delivery_uses", "required_checks",
            "public_evidence_order", "shared_check", "shared_outputs", "dependency_rechecks")}


def author_scope(run, order, refs):
    return _digest([run["run_id"], run["goal"], run["requirements"], _commission(order),
                    order.get("pending_outputs"), order["tools"], refs])


def received(order, scope, required, space):
    """A previous correction's baseline or an arbitrary workspace draft never fills a gap."""
    files = order.get("received_files", {})
    if not files:
        return {}
    if order.get("received_scope") != scope:
        order.pop("received_scope", None)
        order.pop("received_files")
        return {}
    if not files.keys() < set(required):
        raise ValueError("Incomplete receipts must belong to this outstanding order.")
    for name, ref in files.items():
        if ref["name"] != name or ref["owner"] != order["actor_id"] or not space.inspect(ref)["text"].strip():
            raise ValueError(f"Invalid partial submission for {name}.")
    return dict(files)


def reopen_crashed_entry(order, scope, snapshot, args, result):
    """Reopen only the original producer's exact, partially received, crashing entry."""
    name=args.get("entry")
    held=order.get("received_files",{})
    receipt=held.get(name)
    if (not receipt or order.get("received_scope")!=scope or order["capability"]!="produce"
            or name not in (order.get("pending_outputs") or order["outputs"])
            or not {"code.run","files.write","artifacts.export"}<=set(order["tools"])
            or receipt.get("name")!=name or receipt.get("owner")!=order["actor_id"]
            or snapshot.get(name)!=receipt or not receipt.get("sha256")
            or result.get("actor_id")!=order["actor_id"] or result.get("ok") is not True
            or type(result.get("exit_code")) is not int or result["exit_code"]==0
            or "Traceback (most recent call last):" not in (result.get("output") or "")):
        return None
    # Reopen a commission only. The archived failed version and run receipt are immutable.
    order["received_files"]={k:v for k,v in held.items() if k!=name}
    if not order["received_files"]:
        order.pop("received_scope")
        order.pop("received_files")
    order["feedback"]=(order.get("feedback","")+f"\nThe partial entry {name} crashed. "
        "It is due again. Correct it on this order, test it, and include it in the completed submission. "
        "Use only the new execution for the remainder of your work.")
    return receipt


def still_due(run):
    order = next((o for o in run["orders"] if o["status"] != "done"), None)
    if not order:
        return ""
    if order.get("votes_due"):
        return " Independent votes still due: " + ", ".join(order["votes_due"]) + "."
    required = order.get("pending_outputs") or order["outputs"]
    if len(required) > 1:
        pending = [n for n in required if n not in order.get("received_files", {})]
        return " Files still due: " + ", ".join(pending) + "."
    return ""


def review_scopes(run, order, targets, direct, inputs, manifests):
    """Bind each vote to the reader, owner, actual inputs, current terms and exact edition."""
    assignment = _commission(order)
    related = [r for r in direct if r not in targets]
    # Executables and their instructions are checked together on one pinned snapshot.
    joint = (("source_advisers" in run and not run.get("named_amendment")) or
             order.get("required_checks") or order.get("shared_check") or order.get("dependency_rechecks")
             or any(not r["name"].lower().endswith((".md", ".txt", ".rst")) for r in targets))
    checks = [obs["result"] for obs in order["observations"]
              if obs["tool"] in {"code.test", "code.run", "workflow.check", "search.fetch"}]
    sources = {native_evidence.key(r):r["text"] for r in inputs}
    amendments = run.get("review_revision_requests", {})
    keys = {}
    for ref in targets:
        name = ref["name"]
        producer = next(o for o in run["orders"] if ref in o["files"] and o["id"] in order["depends_on"])
        # A targeted requester correction can leave unrelated text editions unchanged.
        excluded = {f"Requester revision for {other}: {row['request']}"
                    for other, row in amendments.items() if other != name}
        terms = [line for line in run["requirements"] if line not in excluded]
        dependencies, _ = native_evidence.lineage(manifests, [ref])
        upstream = {r["artifact_id"] for r in dependencies}
        siblings = [r for r in targets if r != ref and
                    (joint or r["artifact_id"] in upstream or r["name"] in sources[native_evidence.key(ref)])]
        support, receipts = native_evidence.lineage(manifests, [ref, *related, *siblings])
        keys[name] = _digest([run["run_id"], run["goal"], terms, amendments.get(name), assignment,
                              order["tools"], _commission(producer), ref, related, siblings,
                              support, receipts, checks])
    return keys


def reusable(run, order, targets, keys):
    """Prior verdicts are dormant during repair. Re-admit a pass only after reopening its inputs."""
    saved = order.pop("prior_passes", [])
    current = [v for v in run["reviews"] if v["order_id"] == order["id"]]
    retained = {v["name"]:v for v in [*saved, *current]
                if v["verdict"] == "pass" and v["actor_id"] == order["actor_id"]
                and v["order_id"] == order["id"] and v["ref"] in targets
                and v["name"] == v["ref"]["name"] and v["sha256"] == v["ref"]["sha256"]
                and v.get("clearance_key") == keys[v["name"]]}
    # A reset without a single changed identity still requires fresh independent action.
    if len(retained) == len(targets):
        retained.clear()
    run["reviews"] = [v for v in run["reviews"] if v["order_id"] != order["id"]] + list(retained.values())
    return list(retained)
