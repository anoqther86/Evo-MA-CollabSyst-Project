"""Bind requester-visible products to their commissioned author and exported files."""
from pathlib import PurePosixPath
import re


def needs_product_list(task, reply):
    """Detect concrete group commissions. Legacy runs lack the admission marker."""
    from .output_receipts import _AUTHOR, _OUTPUT, _TANGIBLE, _names, _output_names, _permits_reuse, positive_file_instructions
    if reply["kind"] == "submit" and not reply["payload"].get("artifact_refs"):
        # The existing inline/omitted-file check returns a precise remedy for an empty delivery.
        return False
    goal = positive_file_instructions(task["input"]["goal"])
    incoming = task["input"].get("inputs", [])
    offered = reply["payload"].get("artifact_refs", [])
    if (incoming and all(ref in incoming for ref in offered) and not _AUTHOR.search(goal)
            and any(_permits_reuse(name, goal) for name in _names(goal) | {""})):
        # The requester explicitly wants the existing file reviewed and returned unchanged.
        # The original scope-bound read and independent opinion remain mandatory on this route.
        return False
    items = reply["payload"].get("items", [])
    bound_author = any((i.get("work_order") or {}).get("capability") == "author"
                       and not re.search(r"\b(?:inline|in (?:the )?chat)\b", i["goal"], re.I) for i in items)
    return bool((bound_author or _TANGIBLE.search(goal) or _output_names(goal, _OUTPUT)
                 or reply["kind"] == "submit" and reply["payload"].get("artifact_refs"))
                and not re.search(r"\b(?:inline only|only in (?:the )?chat|no files?)\b", goal, re.I))


def _root(state, task):
    root = state.get("tasks", {}).get(state.get("root_task_id"), task)
    return root if root.get("input", {}).get("scope_id") == task.get("input", {}).get("scope_id") else {}


def declarations(state, task):
    root = _root(state, task)
    if state.get("customer_product_protocol"):
        return root.get("customer_products", [])
    return root.get("customer_products", root.get("resume_state", {}).get("customer_products", []))


def bind_plan(state, task, reply, requirement_version):
    """Keep the manifest in runtime-owned state. A subsequent plan cannot drop an active commission."""
    if task.get("input", {}).get("task_id") != state.get("root_task_id"):
        return
    rows = declarations(state, task)
    proposed = reply["payload"].get("customer_products") if reply["kind"] == "plan" else None
    if proposed is not None:
        old = {r["requested_item"].casefold(): r for r in rows}
        updated = {}
        for row in proposed:
            item, filename = row["requested_item"].strip(), row["filename"].strip()
            parts = PurePosixPath(filename).parts
            if not item or not parts or filename.startswith("/") or ".." in parts or "\\" in filename or ":" in filename:
                raise ValueError("Give each customer product a label and a relative export filename.")
            key = item.casefold()
            if key in updated:
                raise ValueError("Each customer product needs a distinct label: " + item)
            updated[key] = {**row, "requested_item": item, "filename": filename}
        if rows and task.get("customer_product_version", requirement_version) == requirement_version:
            # Recovery may fill in new work; it does not cancel previous customer requirements.
            for key, row in old.items():
                if key in updated and (row["filename"], row["owner"]) != (updated[key]["filename"], updated[key]["owner"]):
                    raise ValueError(f"Keep the commissioned filename and owner for {row['requested_item']}: "
                                     f"{row['filename']} ({row['owner']}).")
                if key in updated and row.get("use_check") and not updated[key].get("use_check"):
                    updated[key]["use_check"] = row["use_check"]
                updated.setdefault(key, row)
        rows = list(updated.values())
        task["customer_products"] = rows
        task["customer_product_version"] = requirement_version
    if rows:
        reply["resume_state"]["customer_products"] = list(rows)
    else:
        reply["resume_state"].pop("customer_products", None)


def _record(state, task, ref):
    rec = state.get("artifacts", {}).get(f"{ref['artifact_id']}:{ref['version']}", {})
    if rec.get("ref") == ref and task["input"]["scope_id"] in rec.get("scopes", []):
        return rec
    return {}


def bind_commissions(plan, products):
    """The producer and final checker use the same delivery name, even when the plan omitted it in prose."""
    for row in products:
        assignments = [i for i in plan["items"] if i["proposed_agent"] == row["owner"]
                       and (i.get("work_order") or {}).get("capability") == "author"]
        def mentions(item):
            order = " ".join([item["goal"], *item["acceptance"]]).casefold()
            return row["requested_item"].casefold() in order or row["filename"].casefold() in order
        matches = [i for i in assignments if mentions(i)]
        if len(matches) == 1:
            chosen = matches[0]
        else:
            continue
        for criterion in ("Deliver: " + row["requested_item"], "Submit the actual product as " + row["filename"]):
            if criterion not in chosen["acceptance"]:
                chosen["acceptance"].append(criterion)


def current_submissions(state, scope):
    """Current authored submissions by commission. Parallel unrelated submissions remain alternatives."""
    root = state.get("tasks", {}).get(state.get("root_task_id"), {})
    groups = {(p["owner"], p["filename"]): [] for p in declarations(state, root)}
    for record in state.get("artifacts", {}).values():
        key = (record.get("owner_agent"), record.get("filename"))
        if key not in groups or record.get("artifact_io") != "gateway" or scope not in record.get("scopes", []):
            continue
        author = state["tasks"].get(record.get("source_task_id"), {})
        inp = author.get("input", {})
        ref = record["ref"]
        if (author.get("status") == "DONE" and inp.get("scope_id") == scope and inp.get("assigned_agent") == key[0]
                and ref in author.get("artifact_refs", [])):
            groups[key].append((ref, inp.get("inputs", [])))
    current = {}
    for key, submissions in groups.items():
        if not submissions:
            continue
        current[key] = [ref for ref, _ in submissions if not any(
            other != ref and (ref in inputs or other["artifact_id"] == ref["artifact_id"]
                              and other["version"] > ref["version"]) for other, inputs in submissions)]
    return current


def submission_choices(state, scope, refs):
    """Filter offers to current author submissions without making a hidden replacement."""
    current = current_submissions(state, scope)
    kept, problems = [], {}
    for ref in refs:
        record = state.get("artifacts", {}).get(f"{ref['artifact_id']}:{ref['version']}", {})
        key = (record.get("owner_agent"), record.get("filename"))
        choices = current.get(key)
        if choices is None:
            kept.append(ref)
            continue
        if ref in choices:
            kept.append(ref)
        if len(choices) != 1 or choices[0] not in refs:
            problems[key[1]] = choices
    return kept, problems


def product_status(state, task, refs):
    """A name from the wrong author or an unsubmitted private export cannot cover a product."""
    rows = declarations(state, task)
    items = {row["requested_item"]: [] for row in rows}
    for ref in refs:
        rec = _record(state, task, ref)
        producer = state.get("tasks", {}).get(rec.get("source_task_id"), {})
        origin = rec.get("artifact_io")
        retained = any(row.get("ref") == ref and row.get("name") == rec.get("filename") and row.get("source_run_id")
                       and row.get("owner_submitted") is not False
                       for row in state.get("revision_workflow", {}).get("retained_documents", []))
        prior_input = origin == "revision_input" and not state.get("missing_product_replan")
        if not prior_input and not (origin == "gateway" and retained) and not (
            origin == "gateway" and producer.get("status") == "DONE" and ref in producer.get("artifact_refs", [])
            and producer["input"]["assigned_agent"] == rec.get("owner_agent")
        ):
            continue
        for row in rows:
            if (row["filename"] == rec.get("filename") and row["owner"] == rec.get("owner_agent")
                    and ref not in items[row["requested_item"]]):
                items[row["requested_item"]].append(ref)
    return items, [label for label, found in items.items() if not found]


def customer_refs(state, task, refs):
    refs = list(refs)
    if not declarations(state, task):
        return refs
    items, _ = product_status(state, task, refs)
    return [ref for ref in refs if any(ref in matches for matches in items.values())]


def file_purposes(state, task, refs):
    """Classify files visible to this task without promoting ancillary exports into obligations."""
    products = declarations(state, task)
    actual = customer_refs(state, task, refs)
    source_refs = []
    for ref in actual:
        producer = state.get("tasks", {}).get(_record(state, task, ref).get("source_task_id"), {})
        source_refs.extend(producer.get("input", {}).get("inputs", []))
    source_names = {name for row in products for name in row["sources"]}
    result = {}
    for ref in refs:
        rec = _record(state, task, ref)
        if not rec:
            continue
        use = "working_draft"
        if ref in actual:
            use = "customer_product"
        elif ref in source_refs or rec.get("filename") in source_names or rec.get("artifact_io") == "requester":
            use = "supporting_material"
        result[(ref["artifact_id"], ref["version"], ref["sha256"])] = use
    return result


def inventory_gap(state, task, refs):
    _, missing = product_status(state, task, refs)
    if missing:
        names = [f"{row['requested_item']} ({row['filename']}, owner {row['owner']})"
                 for row in declarations(state, task) if row["requested_item"] in missing]
        return "Missing customer product(s): " + "; ".join(names) + ". Return the actual submitted files."
    return None
