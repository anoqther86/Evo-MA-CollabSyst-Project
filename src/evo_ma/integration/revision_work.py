"""Keep a requester's accepted edits on the same assignment across a retry."""
from .member_dialogue import PRESENTATION_EDITS
from hashlib import sha256
from pathlib import PurePosixPath
import re
from evo_ma.contracts import canonical_json
from .review_ledger import _matching_read


def continued_edits(snapshot, scope):
    items = {c["id"]: c for c in snapshot.get("team_options", {}).get("continued_member_edits", [])}
    for task in snapshot["tasks"].values():
        order = task["input"]
        if order["scope_id"] != scope:
            continue
        for change in task.get("member_changes", []):
            if change["decision"] == "direct" and change.get("operation") in PRESENTATION_EDITS:
                items.setdefault(change["id"], {"id": change["id"], "operation": change["operation"],
                    "instruction": PRESENTATION_EDITS[change["operation"]], "slot": order["assigned_agent"],
                    "previous_goal": order["goal"], "previous_run": snapshot["run_id"],
                    "previous_order": order["task_id"]})
    return list(items.values())


def bind_continued_edits(state):
    edits = state["team_options"].get("continued_member_edits", [])
    changed = False
    for row in edits:
        for task in state["tasks"].values():
            order = task["input"]
            if (order["scope_id"] != state["scenario"]["scope_id"] or order["task_kind"] != "work"
                    or order["assigned_agent"] != row["slot"] or task["status"] not in {"OFFERED", "READY", "WAITING_DEPENDENCY"}
                    or (order["goal"] != row["previous_goal"] and row["instruction"] not in order["acceptance"])):
                continue
            changes = task.setdefault("member_changes", [])
            if not any(c["id"] == row["id"] for c in changes):
                changes.append({"id": row["id"], "operation": row["operation"], "decision": "direct",
                                "content": row["instruction"], "continued_from": row["previous_run"]})
                if row["instruction"] not in order["acceptance"]:
                    order["acceptance"].append(row["instruction"])
                changed = True
    return changed


def outstanding_edits(state):
    edits = state["team_options"].get("continued_member_edits", [])
    if not edits:
        return []
    done = {change["id"] for task in state["tasks"].values() if task["status"] == "DONE"
            for change in task.get("member_changes", []) if change.get("verification")}
    return [edit for edit in edits if edit["id"] not in done]


def repair_receipt(task_id, refs, reason, decision):
    return sha256(canonical_json([task_id, [refs, reason, decision]]).encode()).hexdigest()


def _submitted_refs(prior, task):
    if task.get("artifact_refs") or task.get("proposed_artifact_refs"):
        return task.get("artifact_refs") or task["proposed_artifact_refs"]
    # Older runs kept a hash of the proposed submission, including its order,
    # the rejection, and the requester decision. An export on its own is private.
    receipts = set(task.get("rejected_delivery_receipts", []))
    if not receipts:
        return []
    inp = task["input"]
    decisions = [None] + [msg["message_id"] for msg in prior["messages"]
                          if msg["sender"] == "human" and msg["scope_id"] == inp["scope_id"]]
    reasons = {o["payload"]["message"] for o in task["observations"]
               if o["type"] == "error" and o["payload"].get("code") == "MISSING_DELIVERY"}
    for o in reversed(task["observations"]):
        p = o["payload"]
        if (o["type"] != "tool" or o["status"] != "success" or not p.get("ok")
                or p.get("data", {}).get("tool_name") != "artifacts.export"):
            continue
        refs = p.get("artifact_refs", [])
        if refs and any(repair_receipt(inp["task_id"], refs, reason, decision) in receipts
                        for reason in reasons for decision in decisions):
            return refs
    return []


def _basis(prior, task):
    """Own assigned source bytes actually opened by this writer, restricted to the same group."""
    source = task["input"]
    imports = [o["payload"]["data"]["artifact_ref"] for o in task["observations"]
               if o["type"]=="tool" and o["status"]=="success" and o.get("evidence_event_ids")
               and o["payload"].get("ok") and o["payload"].get("request_id")==o.get("request_id")
               and o["payload"].get("data",{}).get("tool_name")=="artifacts.import"
               and o["payload"]["data"].get("artifact_ref")]
    result = []
    for ref in source["inputs"]:
        item = prior["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}",{})
        if (item.get("ref")==ref and item.get("owner_agent")==source["assigned_agent"]
                and source["scope_id"] in item.get("scopes",[])
                and item.get("filename") and (ref in imports or _matching_read(task,ref))):
            owner = item.get("source_task_id") or ""
            origin = item.get("revision_origin") or (owner[6:] if owner.startswith("prior-") else
                sha256((prior["run_id"]+":"+owner).encode()).hexdigest() if owner else None)
            result.append({"ref":ref,"filename":item["filename"],"origin":origin})
    return result


_REWORK = re.compile(r"\b(?:revis\w*|rework\w*|correct\w*|update\w*|amend\w*|re[- ]?export|repair\w*|"
                     r"modify|modification|edit|reformat|fix|continue|rename\w*)\b|修订|修改|续写|返工|原稿|改名",re.I)
_KEEP_NAMES = re.compile(r"\b(?:exact|same|original|specified|required|unchanged)\s+(?:output\s+)?file\s*names?\b"
                         r"|\b(?:save|export|deliver|submit)\s+(?:the\s+)?(?:files?\s+)?(?:as|under)\b"
                         r"|保留.{0,6}(?:原名|文件名)|(?:按|使用|保持).{0,6}(?:原名|文件名)",re.I)


def _identity(ref):
    return (ref["artifact_id"],ref["version"],ref["sha256"])


def _mentions(name,text):
    return bool(re.search(r"(?<![\w./-])"+re.escape(name)+r"(?![\w/-]|\.\w)",text,re.I))


def _retained_names(description, prior_names):
    matches = list(_KEEP_NAMES.finditer(description))
    if not matches:
        return set()
    directive = matches[-1]
    # A source path mentioned before "export as ..." supplies evidence only.
    # Keep stable names explicitly requested in the output clause.
    clause = re.split(r"[.!?](?=\s|$)|[;；。\n]",description[directive.end():],maxsplit=1)[0]
    named = {name for name in prior_names if _mentions(name,clause)}
    if named:
        return named
    if re.search(r"\b[\w-]+\.[a-z][a-z0-9]{0,8}\b",clause,re.I):
        return set()
    return set(prior_names) if re.search(r"same|original|unchanged|原名|文件名",directive[0],re.I) else set()

def _path_pairs(older, newer):
    pairs = {}
    unused = set(newer)
    # Bind a destination only when the mapping is unique in both directions.
    # Unrelated new filenames may still form a package, without guessed aliases.
    for method in ("path","bytes","stem","single"):
        options = {}
        for old,ref in older.items():
            if old in pairs:
                continue
            oldpath = PurePosixPath(old)
            stem = re.split(r"[^\w]+|_",oldpath.stem.casefold())
            def matches(new):
                path = PurePosixPath(new)
                if method=="path":
                    return new==old
                if newer[new]["media_type"]!=ref["media_type"] or path.suffix.lower()!=oldpath.suffix.lower():
                    return False
                if method=="bytes":
                    return newer[new]["sha256"]==ref["sha256"]
                if method=="single":
                    return len(older)==len(newer)==1
                terms = re.split(r"[^\w]+|_",path.stem.casefold())
                return (len(terms)>len(stem) and
                        any(terms[i:i+len(stem)]==stem for i in range(len(terms)-len(stem)+1)))
            options[old] = {new for new in unused if matches(new)}
        for old, choices in options.items():
            if len(choices)==1:
                name = next(iter(choices))
                if sum(name in x for x in options.values())==1:
                    pairs[old] = name
                    unused.remove(name)
    return pairs


def _inherits(earlier, later):
    basis = later.get("basis", [])
    if not basis or earlier["slot"]!=later["slot"]:
        return False
    def opened(name,ref):
        return any(src["ref"]==ref or (src.get("origin") and src["origin"]==earlier.get("origin")
                   and src["filename"]==name and src["ref"]["media_type"]==ref["media_type"]
                   and src["ref"]["sha256"]==ref["sha256"]) for src in basis)
    if not all(opened(name,ref) for name,ref in earlier["files"].items()):
        return False
    paired = _path_pairs(earlier["files"],later["files"])
    return bool((len(paired)==len(earlier["files"]) and (earlier["goal"]==later["goal"] or
             set(earlier["files"]).issubset(later["files"]) or _REWORK.search(later["goal"])))
            or (len(earlier["files"])==len(later["files"]) and _REWORK.search(later["goal"])))


def _parallel_revisions(left,right):
    def ancestry(c):
        return {(row["origin"],row["filename"],row["ref"]["sha256"],row["ref"]["media_type"])
                if row.get("origin") else _identity(row["ref"]) for row in c.get("basis",[])}
    common = ancestry(left)
    return (bool(common) and common==ancestry(right) and len(left["files"])==len(right["files"])
            and (left["goal"]==right["goal"] or (bool(_REWORK.search(left["goal"])) and
                 bool(_REWORK.search(right["goal"])) and len(_path_pairs(left["files"],right["files"]))==len(left["files"]))))


def select_working_drafts(candidates, role, goal, acceptance, inputs):
    """Resolve named or assigned predecessors forward to the latest handed-in work, keeping originals readable."""
    description = " ".join([goal,*acceptance]).casefold()
    role_sets = [c for c in candidates if c["slot"]==role]
    working, references = {}, []
    for i, base in enumerate(role_sets):
        if not (base["goal"]==goal or any(_mentions(n,description) for n in base["files"])
                or any(ref in inputs for ref in base["files"].values())):
            continue
        lineage = [(base,{name:name for name in base["files"]})]
        for successor in reversed(role_sets[:i]):
            for earlier, earlier_paths in reversed(lineage):
                if _inherits(earlier,successor) or _parallel_revisions(earlier,successor):
                    pairs = _path_pairs(earlier["files"],successor["files"])
                    lineage.append((successor,{old:pairs[new] for old,new in earlier_paths.items() if new in pairs}))
                    break
        newest,aliases = lineage[-1]
        keep = _retained_names(description,aliases)
        destinations = {new:old for old,new in aliases.items() if old in keep}
        for name,ref in newest["files"].items():
            path = destinations.get(name,name)
            row = working.setdefault(_identity(ref), {"ref":ref,"source":name,"path":name})
            ancestors = [old for old,new in aliases.items() if new==name and old!=name]
            if ancestors:
                row["predecessor_paths"] = list(dict.fromkeys([*row.get("predecessor_paths",[]),*ancestors]))
            if path!=name:
                row["path"] = path
        references.extend(ref for ref in base["files"].values() if ref not in references)
    paths = [row["path"] for row in working.values()]
    # Independent returned drafts can share an output name. Keep both inspectable;
    # the member must select explicitly before writing to the ambiguous path.
    rows = [row for row in working.values() if paths.count(row["path"])==1]
    for row in working.values():
        if row["ref"] not in references:
            references.append(row["ref"])
    return rows,references


def recover_submissions(store, tools, state, run_ids, goal):
    """Only a submitted, owned group file can be recovered. A working draft confers no pass."""
    from evo_ma.contracts import TERMINAL_STATUSES
    from .requirement_sheet import original_goal

    scope = state["scenario"]["scope_id"]
    found = []
    seen = set()
    for run_id in run_ids:  # latest attempts first
        prior = store.load(run_id)
        if (prior["scenario"] != state["scenario"] or prior["status"] not in TERMINAL_STATUSES
                or original_goal(prior) != goal):
            raise ValueError("A recovered draft must belong to this group's original assignment.")
        # All submitted versions remain available for tracing later authorized revisions.
        candidates = []
        for task in prior["tasks"].values():
            order = task["input"]
            if (order["scope_id"] != scope or order["task_kind"] != "work" or not order["parent_task_id"]
                    or task["status"] not in TERMINAL_STATUSES):
                continue
            files = []
            for ref in _submitted_refs(prior, task):
                key = f"{ref['artifact_id']}:{ref['version']}"
                manifest = prior["artifacts"].get(key, {})
                if (manifest.get("artifact_io") == "gateway" and manifest.get("source_task_id") == order["task_id"]
                        and manifest.get("owner_agent") == order["assigned_agent"] and manifest.get("ref") == ref
                        and scope in manifest["scopes"] and manifest.get("filename")):
                    files.append((key, manifest))
            if files:
                candidates.append((task, files))
        receipts = {e.get("data",{}).get("writer",e["task_id"]):e["seq"] for e in prior.get("events",[]) if
                    e["type"] in {"delivery_revision_requested","writer_checkpoint_requested"} or
                    e["type"]=="action" and e.get("data",{}).get("kind")=="submit"}
        for task, files in sorted(reversed(candidates), key=lambda c:receipts.get(c[0]["input"]["task_id"],0),reverse=True):
            order = task["input"]
            versions = tuple(_identity(m["ref"]) for _,m in files)
            if versions in seen:
                continue
            for _, manifest in files:
                tools.inspect(manifest["ref"], scope)
            seen.add(versions)
            token = sha256((run_id + ":" + order["task_id"]).encode()).hexdigest()
            for key, manifest in files:
                state["artifacts"][key] = {**manifest, "artifact_io": "revision_input", "source_task_id": "prior-" + token,
                                           "revision_origin":token}
            previous_review = prior["tasks"].get(task.get("review_task_id"), {})
            found.append({"slot": order["assigned_agent"], "goal": order["goal"], "run_id": run_id,
                          "origin":token,"basis":_basis(prior,task),
                          "files": {m["filename"]: m["ref"] for _, m in files},
                          "last_result": (previous_review.get("summary") or task.get("error") or task["status"])[:1200]})
    return found
