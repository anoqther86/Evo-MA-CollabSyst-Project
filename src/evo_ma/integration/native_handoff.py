"""Separate cross-task publication, authorization, opening and actual execution."""
from .native_exports import explicit_exports


def key(ref):
    return ref.get("artifact_id"),ref.get("version"),ref.get("sha256")


def authorized(run):
    return [*run.get("prior",()),*(run.get("unsigned_inputs") or {}).get("files",())]


def edition_selector(ref):
    return f"{ref['artifact_id']}@{ref['version']}"


def select_drafts(selectors, refs):
    # Every spelling resolves within this order's authorized list. A missing
    # version must not silently select a different revision or the newest export.
    result = []
    unique = {key(ref):ref for ref in refs}
    by_selector = {}
    for ref in unique.values():
        aliases = {edition_selector(ref)}
        for identity in (ref["name"], ref["artifact_id"]):
            aliases.update((identity, f"{identity}@{ref['version']}", f"{identity}@v{ref['version']}"))
        for alias in aliases:
            by_selector.setdefault(alias, []).append(ref)
    for selector in selectors:
        options = by_selector.get(selector.strip(), [])
        if len(options) != 1:
            candidates = options or list(unique.values())
            choices = ", ".join(f"{r['name']} ({edition_selector(r)})" for r in candidates[:12])
            if len(candidates) > 12:
                choices += ", ..."
            reason = "ambiguous" if options else "no matching file"
            raise ValueError(f"Choose one authorized edition for {selector}: {reason}. Available: {choices or 'none'}.")
        if options[0] in result:
            raise ValueError("Choose each authorized edition once.")
        result.append(options[0])
    return result


def brief(snapshot, opened=None):
    if not snapshot:
        return None
    reads={key(f) for f in opened or ()}
    def edition(ref):
        return f"v{ref['version']} sha256:{ref['sha256']}" if ref else None
    rows=[]
    for item in snapshot["files"]:
        admitted=item["authorized"]
        if opened is not None and not any(key(ref) in reads for ref in admitted):
            continue
        rows.append({"file":item["name"],"owner":item["owner"],"latest_explicit_export":edition(item["latest_export"]),
                     "latest_submission":edition(item["latest_submission"]),"signed":edition(item["signed"]),
                     "authorized":[edition(ref) for ref in admitted],
                     "authorized_selectors":[edition_selector(ref) for ref in admitted],
                     **({"opened_here":[edition(ref) for ref in admitted if key(ref) in reads]} if opened is not None else {})})
    return {"from_task":snapshot["source_task"],"from_run":snapshot["source_run_id"],"editions":rows} if rows else None


def source_snapshot(previous, run):
    buckets={}
    def bucket(name,owner):
        return buckets.setdefault((name,owner),{"name":name,"owner":owner,"latest_export":None,
            "latest_submission":None,"signed":None,"authorized":[],"reviews":[]})
    def latest(ref,field):
        row=bucket(ref["name"],ref["owner"])
        if row[field] is None or row[field]["version"] < ref["version"]:
            row[field]=ref
    for ref in explicit_exports(previous):
        latest(ref,"latest_export")
    for ref in previous["staged_files"]:
        latest(ref,"latest_submission")
    votes={}
    for vote in [*(e for e in previous["events"] if e["event"]=="independent_review"),*previous.get("reviews",())]:
        ref=vote.get("ref") or {}
        if ref.get("owner") and vote.get("actor_id") and vote["actor_id"]!=ref["owner"]:
            votes[key(ref),vote["actor_id"],vote.get("order_id")]=(ref,vote)
    for ref,vote in votes.values():
        bucket(ref["name"],ref["owner"])["reviews"].append({"ref":ref,"reviewer":vote["actor_id"],
                                                           "order":vote.get("order_id"),"verdict":vote["verdict"]})
    if previous["status"]=="SIGNED":
        for ref in (previous.get("delivery") or {}).get("files",()):
            bucket(ref["name"],ref["owner"])["signed"]=ref
    for ref in authorized(run):
        row=bucket(ref["name"],ref["owner"])
        if ref not in row["authorized"]:
            row["authorized"].append(ref)
    for name in previous.get("deliverables",()):
        if not any(n==name for n,_ in buckets):
            owners={o["actor_id"] for o in previous["orders"] if name in o.get("outputs",())}
            for owner in owners or {None}:
                bucket(name,owner)
    acceptance=(previous.get("delivery") or {}).get("acceptance_mode","formal") if previous["status"]=="SIGNED" else "unsigned"
    return {"source_task":previous["task_number"],"source_run_id":previous["run_id"],"source_acceptance":acceptance,
            "source_status":previous["status"],"recipient_task":run["task_number"],
            "files":sorted(buckets.values(),key=lambda r:(r["name"],r["owner"] or ""))}


def opened(run, actor, order, files, log, *, eligible=None):
    """Capture the exact physical opening even if the next model action fails."""
    admitted={key(ref):ref for ref in authorized(run)}
    if eligible is not None:
        allowed={key(ref) for ref in eligible}
        admitted={identity:ref for identity,ref in admitted.items() if identity in allowed}
    if not admitted:
        return
    seen={key(ref) for ev in run["events"] if ev["event"]=="upstream_files_opened"
          and ev["actor"]==actor and ev["order"]==order for ref in ev["files"]}
    matches=[]
    for file in files:
        identity=key(file)
        if file.get("opened_by")==actor and identity in admitted and identity not in seen:
            matches.append(admitted[identity])
            seen.add(identity)
    if matches:
        log(run,"upstream_files_opened",actor=actor,order=order,files=matches,
            source_task=(run.get("upstream_handoff") or {}).get("source_task",run["task_number"]-1))


def public(previous,run):
    snapshot=run.get("upstream_handoff")
    legacy=snapshot is None
    if snapshot is None and previous:
        snapshot=source_snapshot(previous,run)
    if snapshot is None:
        return None
    rows=[dict(r,opened=[],execution=[]) for r in snapshot["files"]]
    indexed={key(ref):(row,ref) for row in rows for ref in row["authorized"]}
    def evidence(ref,field,value):
        if match:=indexed.get(key(ref)):
            row,actual=match
            entry={"ref":actual,**value}
            if entry not in row[field]:
                row[field].append(entry)
    def execution(phases,source_refs,verification_id,request_id,actor,order):
        if not verification_id or not request_id:
            return
        for phase in phases:
            if phase.get("package")!="earlier" or type(phase.get("exit_code")) is not int:
                continue
            refs=[r for r in source_refs if r["name"]==phase.get("entry")]
            if len(refs)==1:
                evidence(refs[0],"execution",{"actor":actor,"order":order,"phase":phase["action"],
                         "exit_code":phase["exit_code"],"request_id":request_id,"verification_id":verification_id})
    current_editions=set()
    for ev in run["events"]:
        if ev["event"]=="upstream_files_opened":
            for ref in ev["files"]:
                evidence(ref,"opened",{"actor":ev["actor"],"order":ev["order"]})
        elif legacy and ev["event"]=="author_submitted":
            current_editions.update(key(ref) for ref in ev.get("files",()))
        elif legacy and ev["event"]=="member_action":
            # Historical exact reviewer reads are recoverable. A content hash
            # alone cannot distinguish same-content files or editions.
            for ref in ev.get("read_versions",()):
                if key(ref) not in current_editions:
                    evidence(ref,"opened",{"actor":ev["actor"],"order":ev["order"]})
        elif ev["event"]=="cross_task_workflow_checked":
            execution(ev.get("phases",()),ev.get("prior",()),ev.get("verification_id"),ev.get("request_id"),ev["actor"],ev["order"])
    for order in run["orders"]:
        for obs in order.get("observations",()):
            result=obs.get("result") or {}
            if obs.get("tool")=="workflow.check":
                execution((result.get("proof") or {}).get("phases",()),result.get("prior",()),result.get("verification_id"),
                          result.get("request_id"),order["actor_id"],order["id"])
    return {**snapshot,"files":rows}
