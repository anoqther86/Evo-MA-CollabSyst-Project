"""Separate an explicitly handed-off working draft from its later customer edition."""
from collections import defaultdict
from pathlib import PurePosixPath
from .native_io import filename


def separate(plan):
    """Work on a copy. Never add a dependency, grant, author or review."""
    if plan.question or plan.signed_edits or any(o.prior_drafts or o.capability=="publish" for o in plan.orders):
        return plan, []
    proposed=plan.model_copy(deep=True)
    paths=defaultdict(list)
    for i,o in enumerate(proposed.orders):
        for name in o.outputs:
            paths[name].append(i)
    reserved={p.casefold() for p in [*paths,*proposed.deliverables]}
    edits=[]
    for name,owners in paths.items():
        if len(owners)==1:
            continue
        if len(owners)!=2 or name not in proposed.deliverables:
            return plan,[]
        start,finish=owners
        draft,final=proposed.orders[start],proposed.orders[finish]
        if (draft.actor_id==final.actor_id or draft.capability!="produce" or final.capability!="produce"
                or "files.read" not in final.tools or draft.delivery_uses
                or not name.lower().endswith((".md",".txt",".rst",".csv",".tsv",".markdown"))):
            return plan,[]
        checks=[o for o in proposed.orders[start+1:finish] if o.capability=="review"
                and o.depends_on==[draft.id] and o.actor_id!=draft.actor_id]
        if not (draft.id in final.depends_on or any(o.id in final.depends_on for o in checks)):
            return plan,[]
        if not any(o.capability=="review" and final.id in o.depends_on and o.actor_id!=final.actor_id
                   for o in proposed.orders[finish+1:]):
            return plan,[]
        if any(o is not final and o not in checks and draft.id in o.depends_on for o in proposed.orders):
            return plan,[]
        path=PurePosixPath(filename(name))
        internal=filename(str(path.with_name("working-"+path.name)))
        if internal.casefold() in reserved:
            return plan,[]
        reserved.add(internal.casefold())
        draft.outputs[draft.outputs.index(name)]=internal
        for o in (draft,*checks):
            for field in ("activity","goal"):
                setattr(o,field,getattr(o,field).replace(name,internal))
            o.acceptance=[s.replace(name,internal) for s in o.acceptance]
        draft.goal+=f" Hand off {internal} as an internal draft. The later producer owns {name}."
        final.goal+=f" Use the assigned input {internal} to create {name} as a separate file."
        edits.append(dict(order_id=draft.id,name=name,internal_name=internal,final_order_id=final.id))
    return proposed,edits
