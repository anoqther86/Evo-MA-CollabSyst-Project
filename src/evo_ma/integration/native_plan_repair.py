"""Bounded repairs to an unissued plan. The Leader alone can change a review assignment."""


def numeric_review(plan,goal,feedback,select):
    """Allow the commissioning leader to repair an impossible process check before dispatch."""
    import re
    from .native_scenario_flow import eligible
    if (plan.question or plan.signed_edits or len(plan.orders)!=2 or len(plan.deliverables)!=1
            or any(o.prior_drafts for o in plan.orders)):
        return plan,[]
    author,review=plan.orders
    if (review.capability!="review" or review.depends_on!=[author.id]
            or review.required_checks!=["code.run"] or "code.run" not in review.tools
            or author.outputs!=plan.deliverables or author.actor_id==review.actor_id
            or not eligible(author,goal)):
        return plan,[]
    if re.search(r"(?i)\b(?:python\w*|code|scripts?|software|program|executable|application|app|cli)\b|\.py\b",
                 goal+" "+str(feedback)):
        return plan,[]
    decision=select(dict(plan=plan.model_dump(),request=goal,updates=feedback),
        dict(title="NumericReviewRoute",type="object",additionalProperties=False,required=["route"],
             properties={"route":{"enum":["execute_tables","replan"]}}))
    if decision!={"route":"execute_tables"}:
        return plan,[]
    work=plan.model_copy(deep=True)
    inspector=work.orders[1]
    inspector.required_checks=[]
    inspector.tools.remove("code.run")
    inspector.acceptance.append("Independently execute the numerical checks for every table cell "
                                "on the exact submitted version. A prose opinion alone cannot pass.")
    return work,[dict(order_id=review.id,require_numeric_verification=author.outputs[0],
                      replaces_unavailable="code.run")]


def verify_numeric_review(item,ref,actor,checks,text):
    if item["verdict"]!="pass" or ref["name"] not in checks:
        return
    proof=item.get("numeric_verification",{})
    target=proof.get("target",{})
    if (proof.get("reviewer")==actor and actor!=ref["owner"] and proof.get("total_cells",0)>0
            and proof["total_cells"]==proof.get("checked_cells") and proof.get("calculations")
            and all(target.get(k)==ref[k] for k in ("name","owner","artifact_id","version","sha256"))):
        return
    reason="Provide executable tables with complete independent recomputation on this exact version."
    item.update(verdict="revise",reason=reason,correction=reason,current_excerpt=text[:120])


def connect_executable(plan, choose):
    """Invite the leader to pin an already upstream entry to a disconnected code review."""
    if (plan.question or plan.signed_edits or not plan.orders or len(plan.orders)>48
            or any(o.prior_drafts or o.capability=="publish" for o in plan.orders)):
        return plan,[]
    work = plan.model_copy(deep=True)
    seen, upstream, changes = {},{},[]
    for o in work.orders:
        if o.id in seen or any(d not in seen for d in o.depends_on):
            return plan,[]
        upstream[o.id] = set(o.depends_on).union(*(upstream[d] for d in o.depends_on))
        seen[o.id] = o
    for review in work.orders:
        if review.capability!="review" or "code.run" not in review.required_checks:
            continue
        entries = {k:[n for n in seen[k].outputs if n.endswith(".py")]
                   for k in sorted(upstream[review.id]) if any(n.endswith(".py") for n in seen[k].outputs)}
        if not entries or set(entries).intersection(review.depends_on):
            continue
        schema = {"title":"ExecutableReviewInput","type":"object","additionalProperties":False,
                  "required":["producer"],"properties":{"producer":{"enum":["",*entries]}}}
        answer = choose({"review":review.model_dump(),"upstream_entries":entries,
                         "products":{k:seen[k].outputs for k in entries}},schema)
        producer = answer.get("producer") if isinstance(answer,dict) else None
        if not isinstance(producer,str) or producer not in entries:
            raise ValueError(f"{review.id}: no executable producer selected. Directly include a Python producer.")
        review.depends_on.append(producer)
        changes.append({"order_id":review.id,"direct_input":producer,"entries":entries[producer]})
    return work,changes


def arrange(plan, roster, choose):
    if (plan.question or plan.signed_edits or not plan.orders or len(plan.orders)>48
            or any(o.prior_drafts or o.capability=="publish" for o in plan.orders)):
        return plan, []
    work = plan.model_copy(deep=True)
    orders = {o.id:o for o in work.orders}
    people = {m["actor_id"] for m in roster}
    if len(orders)!=len(work.orders) or any(o.actor_id not in people for o in work.orders):
        return plan, []
    # Keep explicit edges and original order among ready nodes. Never guess a missing edge.
    pending = list(work.orders)
    ready, sorted_orders = set(), []
    while pending:
        node = next((o for o in pending if set(o.depends_on)<=ready), None)
        if node is None:
            return plan, []
        sorted_orders.append(node)
        ready.add(node.id)
        pending.remove(node)
    changes = []
    if sorted_orders!=work.orders:
        changes.append({"topological_order":[o.id for o in sorted_orders]})
        work.orders = sorted_orders
    conflicts = {}
    for review in work.orders:
        if review.capability!="review":
            continue
        dependencies = [orders[k] for k in review.depends_on if orders[k].outputs]
        targets = [o for o in dependencies if set(o.outputs).intersection(plan.deliverables)] or dependencies
        authors = {o.actor_id for o in targets}
        if review.actor_id not in authors:
            continue
        candidates = sorted(people-authors)
        if not candidates:
            raise ValueError(f"{review.id}: all members own targets. Split the review by producer "
                             "and commission independent checks with the necessary inputs for each.")
        conflicts[f"review_{len(conflicts)+1}"] = {
            "order":review.id, "target_owners":{o.id:o.actor_id for o in targets},
            "activity":review.goal[:400], "tools":review.tools, "eligible":candidates}
    if not conflicts:
        return work,changes
    schema = {"title":"ReviewerAssignmentRepair","type":"object","additionalProperties":False,
              "required":list(conflicts),"properties":{
                  k:{"type":"string","enum":["",*r["eligible"]]} for k,r in conflicts.items()}}
    selection = choose(conflicts, schema)
    if not isinstance(selection,dict) or set(selection)!=set(conflicts) or any(
            selection[k] not in v["eligible"] for k,v in conflicts.items()):
        raise ValueError("Repair all conflicting reviews together. Choose a reviewer outside the full "
                         f"set of target owners or split the reviews. Conflicts: {conflicts}")
    for key,row in conflicts.items():
        order = orders[row["order"]]
        changes.append({"order_id":order.id, "previous_actor":order.actor_id,
                        "reviewer":selection[key],"target_owners":row["target_owners"]})
        order.actor_id = selection[key]
    return work, changes
