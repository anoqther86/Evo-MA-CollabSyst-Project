"""Recover a missing delivery from the group's actual submitted work."""
from copy import deepcopy
from hashlib import sha256

from .acceptance_recovery import _decisions
from .assignment_sequence import checkpoint
from .requester_delivery import delivery_review
from .review_ledger import _matching_read
from .revision_work import _mentions


def build(store, state, request, goal):
    scope = state["scenario"]["scope_id"]
    runs = state["team_options"]["retry_candidate_runs"]
    if request["source_run_id"] != runs[0] or not scope.startswith("group:"):
        raise ValueError("A missing-product correction must refer to this group's latest attempt.")
    previous = store.load(runs[0])
    root = previous["tasks"][previous["root_task_id"]]
    entry = {"run_id": runs[0], "goal": goal}
    offer = (delivery_review(state["scenario"]["session_id"], entry, root, previous["artifacts"],
                             [{"ref": ref} for ref in root["artifact_refs"]])
             if previous["status"] == "DONE" else checkpoint(entry, previous, scope))
    if offer["delivery_id"] != request["delivery_id"] or not request["feedback"].strip():
        raise ValueError("The missing-product correction must identify the displayed delivery.")
    products = deepcopy(root.get("customer_products", []))
    files = []
    seen_refs = set()
    for candidate in state["retry_candidates"]:
        for name, ref in candidate["files"].items():
            identity = (ref["artifact_id"], ref["version"])
            if identity in seen_refs:
                continue
            seen_refs.add(identity)
            files.append({"name": name, "ref": ref, "owner": candidate["slot"], "source_run_id": candidate["run_id"]})

    findings = []
    for run in runs:
        prior = previous if run == runs[0] else store.load(run)
        known = [f["ref"] for f in files if f["source_run_id"] == run]
        latest = {}
        for _, row in _decisions(prior, scope):
            if row["ref"] in known and row.get("read_event"):
                latest[(row["ref"]["artifact_id"], row["ref"]["version"])] = row
        for item in files:
            ref = item["ref"]
            if item["source_run_id"] != run:
                continue
            man = prior["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]
            author = prior["tasks"].get(man.get("source_task_id"), {})
            item["owner_submitted"] = author.get("status") == "DONE" and ref in author.get("artifact_refs", [])
            public = next((d for d in offer["documents"] if d["ref"] == ref and d["name"] == item["name"]), None)
            if public:
                decision = latest.get((ref["artifact_id"], ref["version"]), {})
                item["displayed_verdict"] = decision.get("verdict") or public.get("review_verdict") or "unverified"
            item["superseded"] = any(c["slot"] == item["owner"] and (new := c["files"].get(item["name"]))
                and new != ref and (new["artifact_id"] == ref["artifact_id"] and new["version"] > ref["version"]
                                     or new["sha256"] != ref["sha256"] and any(b["ref"] == ref for b in c.get("basis", [])))
                for c in state["retry_candidates"])
        for row in latest.values():
            if row["verdict"] in {"changes_requested", "fail", "blocked", "pass_with_notes"}:
                findings.append({"refs": [row["ref"]], "kind": "prior review", "verdict": row["verdict"],
                                 "reason": row["reason"], "source_run_id": run})
        for assessment in prior["tasks"].values():
            if (assessment.get("assessment_assignment") and assessment["status"] == "DONE"
                    and assessment["input"]["scope_id"] == scope and assessment.get("summary")):
                refs = [ref for ref in known if ref in assessment["input"]["inputs"] and _matching_read(assessment, ref)]
                if refs:
                    findings.append({"refs": refs, "kind": "prior advisory findings", "reason": assessment["summary"],
                                     "source_run_id": run, "assessor": assessment["input"]["assigned_agent"],
                                     "source_task_id": assessment["input"]["task_id"]})
    return {"feedback": request["feedback"], "previous_products": products, "files": files, "findings": findings,
            "prior_requirement_version": (previous.get("requirement_sheet") or {}).get("version", 1)}


def attach_advice(engine, packet, scope):
    """Keep lengthy prior assessments readable without repeating their full text on every model call."""
    refs = []
    for finding in packet["findings"]:
        body = finding["reason"]
        if finding["kind"] != "prior advisory findings" or len(body) <= 1200:
            continue
        origin = sha256((finding["source_run_id"] + ":" + finding["source_task_id"]).encode()).hexdigest()
        name = "previous-assessment-" + origin[:14] + ".txt"
        ref = engine._register_input(scope, name, body, "recovery-advice")
        engine.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"].update(
            artifact_io="revision_input", owner_agent=finding["assessor"], source_task_id="prior-" + origin)
        finding.update(reason=body[:650] + "… Open the attached complete prior assessment.",
                       full_text=ref, filename=name)
        refs.append(ref)
    return refs


def matched_inputs(state, task_owner, goal, acceptance, inputs):
    """Bind an unambiguous commissioned source to its consumer, including across authors."""
    packet = state["missing_product_replan"]
    text = " ".join([goal, *acceptance]).casefold()
    needed = set()
    for product in packet["previous_products"]:
        if product["owner"] == task_owner and (_mentions(product["filename"], text)
                                               or product["requested_item"].casefold() in text):
            needed.update(product["sources"])
            needed.add(product["filename"])
    choices = {}
    for item in packet["files"]:
        name = item["name"]
        if name in needed or _mentions(name, text):
            choices.setdefault(name, []).append(item["ref"])
    occupied = {state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {}).get("filename") for ref in inputs}
    selected = [refs[0] for name, refs in choices.items() if name not in occupied
                and len({(r["sha256"], r["media_type"]) for r in refs}) == 1]
    for finding in packet.get("findings", []):
        full = finding.get("full_text")
        if full and full not in inputs and full not in selected and all(r in inputs or r in selected for r in finding["refs"]):
            selected.append(full)
    return selected


def bind_products(task, packet, sheet):
    """Preserve commissions through additive corrections; changed scope lets the Leader redefine them."""
    from .requester_rework import _file_actions
    products = packet["previous_products"]
    if not products:
        return
    changes = [c for c in sheet["changes"] if c["version"] > packet["prior_requirement_version"]]
    if (any(op["operation"] != "add" for c in changes for op in c["operations"])
            or any(_file_actions(packet["feedback"], p["filename"])[0] for p in products)):
        return
    task["customer_products"] = deepcopy(products)
    task["customer_product_version"] = sheet["version"]


def _current_submission(state, ref, name, owner, scope):
    record = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
    author = state["tasks"].get(record.get("source_task_id"), {})
    return (record.get("artifact_io") == "gateway" and record.get("ref") == ref and record.get("filename") == name
            and record.get("owner_agent") == owner and scope in record.get("scopes", [])
            and author.get("status") == "DONE" and author["input"]["assigned_agent"] == owner
            and author["input"]["scope_id"] == scope and ref in author["artifact_refs"])


def can_retain(packet, item):
    return item.get("owner_submitted") and not item.get("superseded") and not any(f.get("verdict") in {"changes_requested", "fail", "blocked"}
                                                  and item["ref"] in f["refs"] for f in packet["findings"])


def retained_replan_documents(snapshot, scope):
    """Expose the requester's earlier visible versions while a missing sibling is being produced."""
    from .requester_rework import _file_actions
    packet = snapshot.get("missing_product_replan") or {}
    if not packet or snapshot["scenario"]["scope_id"] != scope:
        return []
    root = snapshot["tasks"][snapshot["root_task_id"]]
    retained = []
    for product in root.get("customer_products", packet["previous_products"]):
        name, owner = product["filename"], product["owner"]
        if _file_actions(packet["feedback"], name)[0]:
            continue
        candidates = [f for f in packet["files"] if f["name"] == name and f["owner"] == owner
                      and not f.get("superseded") and f.get("owner_submitted")]
        if len(candidates) != 1 or not candidates[0].get("displayed_verdict"):
            continue
        item = candidates[0]
        ref = item["ref"]
        man = snapshot["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
        if (man.get("ref") == ref and man.get("filename") == name and man.get("owner_agent") == owner
                and man.get("artifact_io") == "revision_input" and scope in man.get("scopes", [])):
            retained.append({"name":name, "ref":ref, "review_verdict":item["displayed_verdict"]})
    return retained


def recovery_steps(packet, owner=None):
    """Name the commissioned baseline and the smallest outstanding production or verification step."""
    steps = []
    for product in packet["previous_products"]:
        name = product["filename"]
        if owner and product["owner"] != owner:
            continue
        rows = [r for r in packet["files"] if r["owner"] == product["owner"] and r["name"] == name
                and not r.get("superseded")]
        baselines = [r["ref"] for r in rows]
        if not baselines:
            action = "Create and submit this missing commissioned product."
        elif len(rows) != 1:
            action = "Resolve competing versions before selecting a baseline."
        elif not can_retain(packet, rows[0]):
            action = "Use the identified version, correct its outstanding findings, then verify the correction."
        else:
            action = "Keep this version if it meets the updated instructions. Open it, then export and submit it from the current author order."
        steps.append({"filename":name, "owner":product["owner"], "baseline_refs":baselines, "next_step":action})
    return steps


def bind_review_orders(state, parent, plan):
    """A review of a prior commissioned product needs an actual current submission from its owner."""
    packet = state.get("missing_product_replan")
    if not packet or parent["input"]["task_id"] != state.get("root_task_id") or not plan["items"]:
        return
    scope = parent["input"]["scope_id"]
    products = plan.get("customer_products") or parent.get("customer_products", [])
    selectors = {row["local_key"] for row in plan["items"]}
    for p in products:
        name, owner = p["filename"], p["owner"]
        if owner == "reviewer":
            continue  # The fixed independent reader cannot clear their own earlier work.
        candidates = [f for f in packet["files"] if (f["name"], f["owner"]) == (name, owner)]
        checks = [r for r in plan["items"] if r["proposed_agent"] == "reviewer"
                  and (r.get("work_order") or {}).get("capability") not in {"assess","author"}
                  and (_mentions(name, r["goal"].casefold()) or any(f["ref"] in r["input_refs"] for f in candidates))]
        if not candidates or not checks:
            continue
        available = [r for t in state["tasks"].values() for r in t.get("artifact_refs", [])
                     if _current_submission(state, r, name, owner, scope)]
        if available:
            # Only an unambiguous currently submitted version may replace an old review target.
            if len({r["sha256"] for r in available}) == 1:
                for check in checks:
                    if available[-1] not in check["input_refs"]:
                        check["input_refs"].append(available[-1])
            continue
        authors = [r for r in plan["items"] if r["proposed_agent"] == owner
                   and (r.get("work_order") or {}).get("capability") != "assess"
                   and r not in checks and _mentions(name,r["goal"].casefold())]
        if len(authors) == 1:
            selector = {"local_key":authors[0]["local_key"]}
        elif authors:
            continue  # The Leader must choose between competing producer orders.
        else:
            existing = [t for t in state["tasks"].values() if t["input"].get("parent_task_id") == parent["input"]["task_id"]
                        and t["input"]["assigned_agent"] == owner and _mentions(name,t["input"]["goal"].casefold())
                        and t["status"] not in {"DONE","FAILED","BLOCKED","TIMED_OUT"}]
            if len(existing) == 1:
                selector = {"task_id":existing[0]["input"]["task_id"]}
            else:
                explicit = [f for f in candidates if any(f["ref"] in c["input_refs"] for c in checks)]
                selected = explicit or candidates
                if existing or len({(f["ref"]["sha256"], f["ref"]["media_type"]) for f in selected}) != 1:
                    continue
                source = selected[0]
                short_key = "verify-" + sha256((name+owner).encode()).hexdigest()[:12]
                if short_key in selectors:
                    continue
                selectors.add(short_key)
                selector = {"local_key": short_key}
                how = ("You may return the file unchanged only if it already meets every current requirement."
                       if can_retain(packet, source) else "Correct the outstanding defects before submitting a new version.")
                plan["items"].append({"local_key":short_key, "proposed_agent":owner, "work_order":{"capability":"author","extra_tools":[]},
                    "goal":f"Read the assigned immutable {name} with files.read and verify its contents against the latest requester instructions. {how} "
                           f"Export {name} from this work order and submit its current receipt for independent review.",
                    "input_refs":[source["ref"]], "depends_on":[],
                    "acceptance":[f"Deliver: {p['requested_item']}", p.get("use_check") or f"Verify the current contents of {name}."]})
        for check in checks:
            pending = [selector]
            visited = set()
            cyclic = False
            while pending:
                dep = pending.pop()
                node = dep.get("task_id") or dep.get("local_key")
                if node == check["local_key"]:
                    cyclic = True
                    break
                if node in visited:
                    continue
                visited.add(node)
                if dep.get("local_key"):
                    pending.extend(d for row in plan["items"] if row["local_key"] == node for d in row["depends_on"])
            if cyclic:
                continue  # A specifically commissioned inspection before correction retains that ordering.
            if not any((d.get("task_id") or d.get("local_key")) == next(iter(selector.values())) for d in check["depends_on"]):
                check["depends_on"].append(selector)


def validate_unchanged(engine, task, ref, manifest):
    state = engine.state
    packet = state.get("missing_product_replan")
    if not packet or manifest.get("source_task_id") != task["input"]["task_id"]:
        return
    name, owner = manifest.get("filename"), manifest.get("owner_agent")
    if not any((p["filename"],p["owner"]) == (name,owner) for p in packet["previous_products"]):
        return
    working = [w["ref"] for w in task.get("revision_working_files", []) if w["path"] == name]
    for item in packet["files"]:
        if ((item["name"], item["owner"]) != (name,owner) or ref["sha256"] != item["ref"]["sha256"]
                or item["ref"] not in task["input"]["inputs"] or working and item["ref"] not in working):
            continue
        if not can_retain(packet, item):
            raise ValueError(f"The prior {name} was superseded, incomplete or returned for changes. Inspect "
                             "the latest source, resolve its outstanding findings and export the corrected version.")
        if not _matching_read(task, item["ref"]):
            raise ValueError(f"Open the assigned {name} with files.read using its artifact_ref, verify it against "
                             "the current requirements, then submit the actual export.")
        from evo_ma.agents.requirements import STAMP_KEY, requirement_fingerprint
        from evo_ma.contracts import TaskInput
        fingerprint = requirement_fingerprint(TaskInput.model_validate(task["input"]), engine._context(task))
        for ob in reversed(task["observations"]):
            receipt = ob["payload"]
            data = receipt.get("data") or {}
            request = state["requests"].get(ob["request_id"], {})
            if (ob["type"] == "tool" and ob.get("evidence_event_ids") and receipt.get("ok")
                    and ref in receipt.get("artifact_refs", []) and data.get("tool_name") == "artifacts.export"
                    and request.get("result") == receipt and request.get("task_id") == task["input"]["task_id"]
                    and request.get("scope_id") == task["input"]["scope_id"]
                    and data.get("file_sha256", {}).get(name) == ref["sha256"] and data.get(STAMP_KEY) == fingerprint):
                return
        raise ValueError(f"Export {name} under the latest instructions before submitting the unchanged version.")


def prior_reference_read(state, task, ref):
    from .work_orders import is_author
    inp = task["input"]
    packet = state.get("missing_product_replan") or {}
    if (inp["assigned_agent"] != "reviewer" or inp.get("task_kind") != "work" or not inp.get("parent_task_id")
            or is_author(task.get("work_order")) or ref not in inp["inputs"]
            or inp["scope_id"] != state["scenario"]["scope_id"]):
        return False
    known = [f["ref"] for f in packet.get("files", [])] + [f.get("full_text") for f in packet.get("findings", [])]
    record = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
    read = _matching_read(task,ref)
    if ref not in known or record.get("ref") != ref or inp["scope_id"] not in record.get("scopes", []) or not read:
        return False
    req = state.get("requests", {}).get(read["request_id"], {})
    return (req.get("status") == "DONE" and req.get("task_id") == inp["task_id"] and req.get("scope_id") == inp["scope_id"]
            and req.get("result") == read["payload"])
