"""Route a returned delivery through its owners, an independent reader, and its leader."""
from copy import deepcopy
import re

from evo_ma.agents.requirements import STAMP_KEY, requirement_fingerprint
from evo_ma.agents.reviewer.code_review import CODE_MEDIA
from evo_ma.contracts import TaskInput, TERMINAL_STATUSES, canonical_json
from evo_ma.runtime.dispatcher import Dispatcher
from .output_receipts import latest_writes
from .document_scope import mandatory_release_review, requests_full_review
from .requester_delivery import delivery_review
from .review_ledger import _matching_read, review_rows
from .supplied import reviewed_citations


def _manifest(state, ref, scope):
    row = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
    if row.get("ref") != ref or scope not in row.get("scopes", []):
        raise ValueError("A returned file is unavailable in the original group scope.")
    return row


def interim_target(snapshot, documents, scope, feedback, selector=None):
    """Resolve only a file the requester can open in this particular checkpoint."""
    names = list(dict.fromkeys(doc["name"] for doc in documents))
    name = named_edit_target(feedback, names, single=True)
    matches = [doc for doc in documents if name == doc["name"]]
    if selector:
        matches = [doc for doc in documents if
                   f"{doc['ref']['artifact_id']}@{doc['ref']['version']}" == selector and
                   (not name or doc["name"] == name)]
    elif len(matches) > 1:
        from .customer_products import submission_choices
        choices, _ = submission_choices(snapshot, scope, [doc["ref"] for doc in matches])
        matches = [doc for doc in matches if doc["ref"] in choices]
    if not matches:
        raise ValueError("Choose a displayed file for this revision by name, or use --target-ref ID@VERSION.")
    identities = {(doc["name"], doc["ref"]["sha256"], doc["ref"]["media_type"],
                   _manifest(snapshot, doc["ref"], scope)["owner_agent"]) for doc in matches}
    if len(identities) != 1:
        raise ValueError("Several displayed versions match. Select the exact file with --target-ref ID@VERSION.")
    return matches[-1]["ref"]


def _unchanged_clearances(prior, root, delivered, target, feedback):
    """Carry only whole-file receipts whose declared and actual inputs remain unchanged."""
    from .customer_products import declarations
    from .review_ledger import reviewed_product_bodies
    from .revision_work import _mentions

    if not target or requests_full_review(feedback) or mandatory_release_review([root["input"]["goal"], *root["input"]["acceptance"]]):
        return []
    scope = root["input"]["scope_id"]
    products = declarations(prior, root)
    records = [r for r in prior["artifacts"].values() if scope in r.get("scopes", ()) and r.get("filename")]
    known = {r["filename"] for r in records}
    dependencies = {name: set() for name in known}
    for record in records:
        author = prior["tasks"].get(record.get("source_task_id"), {})
        for ref in author.get("input", {}).get("inputs", []):
            source = prior["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
            if source.get("ref") == ref and scope in source.get("scopes", []):
                dependencies[record["filename"]].add(source.get("filename"))
    affected = {target}
    for product in products:
        name = product["filename"]
        for text in product.get("sources", []):
            matched = {source for source in known if _mentions(source, text)}
            if not matched:
                affected.add(name)  # There is no file binding for this dependency.
            dependencies.setdefault(name, set()).update(matched)
    while more := {name for name, deps in dependencies.items() if name not in affected and deps & affected}:
        affected.update(more)
    return [r["ref"] for r in reviewed_product_bodies(prior, root, delivered).values()
            if r["filename"] not in affected and not _mentions(r["filename"], feedback)]


def _checkpoint_baselines(store, prior, scope, refs):
    from .customer_products import submission_choices
    current, _ = submission_choices(prior, scope, refs)
    # Earlier saved revisions can already contain stale retained drafts. Their producer
    # IDs belong to the source run, not to the local run that inherited the file.
    by_run = {}
    for row in (prior.get("revision_workflow") or {}).get("retained_documents", []):
        if row.get("source_run_id") and row["ref"] in current:
            by_run.setdefault(row["source_run_id"], []).append(row["ref"])
    for run_id, group in by_run.items():
        if len({_manifest(prior, ref, scope)["filename"] for ref in group}) == len(group):
            continue
        source = store.load(run_id)
        if source.get("scenario") != prior.get("scenario") or source.get("mode") != prior.get("mode"):
            raise ValueError("The retained publication belongs to a different group or execution mode.")
        authoritative, _ = submission_choices(source, scope, group)
        current = [r for r in current if r not in group or r in authoritative]
    return current


def initialize(engine, scope, request):
    from .assignment_sequence import checkpoint
    from .requirement_sheet import original_goal
    prior = engine.store.load(request["source_run_id"])
    state = engine.state
    root = prior["tasks"][prior["root_task_id"]]
    if (not scope.startswith("group:") or prior["scenario"] != state["scenario"] or prior["mode"] != state["mode"]
            or prior["status"] not in TERMINAL_STATUSES or original_goal(prior) != engine.seed["goal"]
            or root["input"]["scope_id"] != scope):
        raise ValueError("Requester rework requires the same group's exact stopped assignment.")
    entry = {"run_id":prior["run_id"],"goal":original_goal(prior)}
    interim = prior["status"] != "DONE"
    if interim:
        decision = checkpoint(entry, prior, scope)
        selected = request.get("target")
        if not selected or not any(d["ref"] == selected for d in decision["documents"]):
            raise ValueError("The revision target must be a public version from this exact checkpoint.")
        selected_name = _manifest(prior, selected, scope)["filename"]
        # Preserve the original public packet. Only authoritative sibling versions enter this new commission.
        eligible = _checkpoint_baselines(engine.store, prior, scope, [doc["ref"] for doc in decision["documents"]])
        siblings = {}
        for doc in decision["documents"]:
            if doc["name"] != selected_name and doc["ref"] in eligible:
                ref = doc["ref"]
                key = (ref["artifact_id"], ref["version"])
                siblings[key] = ref
        delivered = [selected, *siblings.values()]
    else:
        delivered = root["artifact_refs"]
        decision = delivery_review(state["scenario"]["session_id"], entry, root, prior["artifacts"],
                                   [{"ref":r} for r in delivered])
        if request.get("target") and request["target"] not in delivered:
            raise ValueError("The selected file is not in this delivery.")
    if decision["delivery_id"] != request["delivery_id"] or not request["feedback"].strip():
        raise ValueError("The rework request does not identify this exact delivery and amendment.")
    owners, sources, evidence = {}, [], []
    prior_flow = prior.get("revision_workflow")
    limit = request.get("max_review_rounds", 2)
    if type(limit) is not int or limit < 1:
        raise ValueError("At least one independent review round is required.")
    names = [_manifest(prior, ref, scope).get("filename") for ref in delivered]
    target = selected_name if interim else named_edit_target(request["feedback"], names)
    if request.get("target"):
        target = _manifest(prior, request["target"], scope)["filename"]
    elif not interim and (any(r["media_type"] in CODE_MEDIA for r in delivered) or requests_full_review(request["feedback"])
                        or mandatory_release_review([root["input"]["goal"], *root["input"]["acceptance"]])):
        target = None
    retained = []
    from .replan_materials import retained_replan_documents
    carried_refs = [d["ref"] for d in retained_replan_documents(prior, scope)] if interim else []
    for ref in delivered:
        man = _manifest(prior, ref, scope)
        if man.get("artifact_io") != "gateway" and ref not in carried_refs:
            raise ValueError("A revision baseline must be an actual delivered export.")
        engine.tools.inspect(ref, scope)
        key = f"{ref['artifact_id']}:{ref['version']}"
        state["artifacts"][key] = {**deepcopy(man), "artifact_io":"revision_baseline", "source_task_id":None}
        owner = man["owner_agent"]
        if target and man["filename"] != target:
            # This exact export was inspected in its source run above. Do not attribute authorship
            # to a current task with a colliding short ID. The original published ref remains readable.
            state["artifacts"][key].update(artifact_io="gateway", scopes=[scope])
            entry = next((r for r in (prior_flow or {}).get("retained_documents", []) if r["ref"] == ref), None)
            if not entry:
                previous = next((r for r in root.get("accepted_review_record", []) if r["ref"] == ref), None)
                entry = {"name":man["filename"],"ref":ref,"source_run_id":prior["run_id"],
                         "previous_review":previous}
                if interim:
                    doc = next(d for d in decision["documents"] if d["ref"] == ref)
                    entry["prior_status"] = doc["review_verdict"]
                    writer = prior["tasks"].get(man.get("source_task_id"), {})
                    entry["owner_submitted"] = (writer.get("status") == "DONE"
                        and writer["input"]["assigned_agent"] == owner and writer["input"]["scope_id"] == scope
                        and ref in writer.get("artifact_refs", [])) or ref in carried_refs
                    if doc.get("file_review"):
                        entry["previous_review"] = deepcopy(doc["file_review"])
            retained.append(deepcopy(entry))
        else:
            owners.setdefault(owner, []).append(ref)
        # Artifacts from older runs can reuse short task IDs. Only the true
        # submitting producer and previous exact target reviews confer sources.
        writer = prior["tasks"].get(man.get("source_task_id"), {})
        authored = writer.get("artifact_refs", []) + (writer.get("proposed_artifact_refs", []) if interim else [])
        if (not prior_flow and ref in authored
                and writer["input"]["scope_id"] == scope and writer["input"]["assigned_agent"] == owner):
            sources.extend(writer["input"]["inputs"])
    if prior_flow:
        sources.extend(prior_flow["source_refs"])
    else:
        for review in prior["tasks"].values():
            if (review["input"]["scope_id"] == scope and review["input"]["assigned_agent"] == "reviewer"
                    and any(ref in review.get("exact_review_targets", []) for ref in delivered)):
                sources.extend(review.get("review_support_refs", []))
                for receipt in reviewed_citations(prior, TaskInput.model_validate(review["input"])):
                    name = receipt.message_id + ".txt"
                    ref = engine._register_input(scope, name, receipt.content, "revision-source")
                    if ref not in evidence:
                        evidence.append(ref)
    if not delivered:
        # An inline result still has an identifiable author and exact baseline bytes.
        owner = root["input"]["assigned_agent"]
        owners[owner] = [engine._register_input(scope, "previous-answer.md", root["summary"], "revision-baseline")]
        sources.extend(root["input"]["inputs"])
    # Original requester-supplied documents remain evidence even when the
    # first writer received them through a researcher's intermediate report.
    if not prior_flow:
        sources.extend(prior.get("supplied_refs", []))
    sources.extend(prior.get("update_sources", []))
    for ref in sources:
        if ref in delivered or ref in evidence:
            continue
        man = _manifest(prior, ref, scope)
        engine.tools.inspect(ref, scope)
        key = f"{ref['artifact_id']}:{ref['version']}"
        state["artifacts"][key] = {**deepcopy(man), "artifact_io":"revision_support", "source_task_id":None}
        evidence.append(ref)
    state["revision_workflow"] = {"stage":"scheduled", "source_run_id":prior["run_id"],
        "delivery_id":request["delivery_id"], "feedback":request["feedback"], "round":0,
        "max_review_rounds":limit, "owners":owners,
        "source_refs":evidence, "retained_documents":retained, "writer_ids":[], "review_task_id":None, "candidate_refs":[],
        "inline_baseline":not bool(delivered), "coverage":{}, "latest_decisions":[], "history":[],
        "customer_products":deepcopy(root.get("customer_products", (root.get("resume_state") or {}).get("customer_products", [])))}
    from .repair_evidence import capture_shared_checks
    checks = capture_shared_checks(prior, scope, retained, request["feedback"], target, delivered)
    if checks:
        state["revision_workflow"]["retained_shared_checks"] = checks
    if prior_flow and re.search(r"\b(?:keep|preserve|retain|carry forward|maintain)\s+(?:(?:all|the|our|my|those|"
                                r"these|earlier|prior|preceding|previous|first|last|three|two|four|\d+)\s+){1,6}"
                                r"(?:changes|edits|amendments|requests?)\b", request["feedback"], re.I):
        prior_names = {_manifest(prior, r, scope).get("filename") for old in prior_flow["owners"].values() for r in old}
        # An amendment to a single displayed product cannot be transferred to its siblings.
        if len(prior_names) == 1 and (previous_name := prior_names.pop()) in names and target in {None,previous_name}:
            previous = prior_flow.get("preserved_amendments", {}).get(previous_name, [])
            state["revision_workflow"]["preserved_amendments"] = {previous_name:[*previous, prior_flow["feedback"]]}
    if request.get("target"):
        state["revision_workflow"]["target"] = request["target"]
    if interim:
        state["revision_workflow"]["from_checkpoint"] = True
        cleared = _unchanged_clearances(prior, root, delivered, target, request["feedback"])
        for doc in retained:
            prior_review = doc.get("previous_review") or {}
            if doc["ref"] in cleared and prior_review.get("verdict") == "pass" and prior_review.get("read_event"):
                doc["clearance_for_this_edit"] = request["delivery_id"]


def named_edit_target(feedback, names, *, single=False):
    """Recognize an explicitly scoped edit instruction. Ambiguous requests retain package-wide handling."""
    if len(names) < (1 if single else 2) or not all(names) or len({n.casefold() for n in names}) != len(names):
        return None
    # Match the instruction header, not a file mentioned incidentally in a comparison or as a source.
    header = (r"^\s*(?:please\s+)?(?:make\s+(?:[\w-]+\s+){0,5}(?:edits?|changes?|corrections?|adjustments?)\s+"
              r"(?:in|to|on)\s+|(?:edit|revise|amend|update)\s+(?:only\s+)?)")
    selected = [n for n in names if re.match(header + _named(n) + r"(?=\s*[:.,;]|\s+only\b)",feedback,re.I)]
    if len(selected) != 1:
        return None
    name = selected[0]
    if any(re.search(re.escape(n),feedback,re.I) for n in names if n != name):
        return None
    if re.search(r"\b[\w-]+\.(?:md|txt|html?|csv|tsv|json|pdf|docx?|xlsx?|pptx?|js|py)\b",
                 feedback.replace(name,""),re.I):
        return None
    if re.search(r"\b(?:other|remaining|both|each|all|accompanying|attached|every|separate|another)\s+"
                 r"(?:(?:delivered|returned|supporting|research)\s+)?(?:files?|attachments?|briefs?|reports?|documents?|"
                 r"guides?|deliverables?|slideshows?|decks?|memos?)\b|\b(?:whole|entire) (?:package|bundle)\b|"
                 r"\b(?:also|and|then)\s+(?:edit|revise|update|shorten|rewrite|change)\s+(?:the\s+)?"
                 r"(?:brief|report|document|guide|attachment|appendix|memo)\b|"
                 r"\b(?:rename|withdraw|delete file|create (?:a |an )?(?:new )?file)\b",feedback,re.I):
        return None
    return name


def _named(path):
    # Names are case-sensitive inside the execution filesystem. Quotes are optional.
    return r"""[`"'“‘《]?""" + "(?-i:" + re.escape(path) + ")" + r"""[`"'”’》]?"""


def _file_actions(feedback, old):
    """Recognize explicit changes to whole files. An edit inside a file never removes the file."""
    name = _named(old)
    article = r"(?:(?:the\s+)?(?:file\s+)?|(?:文件\s*)?)"
    for clause in reversed(re.split(r"[\n;,；，。!?！？]|\.(?=\s|$)|\s+(?:and then|then|and)\s+", feedback.strip(), flags=re.I)):
        clause = re.sub(r"^(?:(?:please|also)\s+|请(?:你|把)?\s*|把\s*)+", "", clause.strip(), flags=re.I)
        if re.fullmatch(r"(?:keep|retain|do not (?:delete|remove|rename)|don't (?:delete|remove|rename)|"
                        r"保留|不要(?:删除|移除|改名))\s*" + article + name, clause, re.I):
            return None, None
        if re.fullmatch(r"(?:delete|drop|remove|remove-file|omit|撤下|移除|删除|去掉)\s*" + article + name
                        + r"(?:\s*(?:文件|这份文件|from (?:the )?(?:delivery|package|bundle)))?", clause, re.I):
            return "removed", None
        if re.fullmatch(name + r"\s*(?:这份文件|文件)?\s*(?:删除|撤下|移除|去掉)",clause):
            return "removed", None
        destination = r"""(?:[`"'“‘《](?P<quoted>[^`"'“”‘’《》]+)[`"'”’》]|(?P<new>[^\s`"'“”‘’《》]+))"""
        match = (re.fullmatch(r"(?:rename-file|rename|move|convert|将|把|重命名)\s*" + article + name
                    + r"\s*(?:to|as|->|→|重命名为|改名为|改为|另存为|转换为)\s*" + destination, clause, re.I)
                 or re.fullmatch(name + r"\s*(?:重命名为|改名为|改为|另存为|转换为)\s*" + destination, clause))
        if match:
            return "renamed", match["quoted"] or match["new"]
    return None, None


def coverage(state, task, refs):
    from .requirement_sheet import requester_messages
    scope = task["input"]["scope_id"]
    owner = task["input"]["assigned_agent"]
    flow = state["revision_workflow"]
    submitted = {}
    for ref in refs:
        filename = _manifest(state, ref, scope).get("filename")
        if not filename or filename in submitted:
            raise ValueError("Submit a single current export for each named deliverable.")
        submitted[filename] = ref
    if flow.get("retained_documents") or flow.get("target"):
        allowed = {_manifest(state, ref, scope)["filename"] for ref in flow["owners"][owner]}
        unexpected = set(submitted) - allowed
        if unexpected:
            raise ValueError("Only the named edit target may be exported in this order. The controller retains "
                             "the other delivered versions unchanged. Unexpected: " + ", ".join(sorted(unexpected)))
    instructions = [flow["feedback"], *(msg["content"] for msg in requester_messages(state, scope)[1:])]
    entries = []
    for before in flow["owners"][owner]:
        old = _manifest(state,before,scope)["filename"]
        if flow.get("inline_baseline") and submitted:
            entries.append({"before":before,"action":"inline_to_files","after":list(submitted.values())})
            continue
        action, new = _file_actions("\n".join(instructions),old)
        if action == "renamed" and new not in submitted:
            raise ValueError(f"Return the requested new filename {new} for the original {old}.")
        if action and old in submitted:
            raise ValueError(f"The amended delivery still contains {old}. Apply the requested whole-file change.")
        if not action and old in submitted:
            action, new = "retained", old
        if not action:
            raise ValueError(f"The previous delivery's {old} is missing. Return its current export. A change of "
                f"filename or withdrawal needs an explicit requester instruction, e.g. 'rename {old} to NEW' or 'remove file {old}'.")
        entries.append({"before":before,"action":action,"after":[submitted[new]] if new is not None else []})
    return entries


def record_stop(engine, flow, detail):
    if flow["stage"] == "writing":
        # Preserve the actually returned portion for the human at the stop,
        # including partial submissions from a writer with a missing sibling.
        current = dict(flow.get("current_by_owner", {}))
        for key in flow["writer_ids"]:
            writer = engine.state["tasks"][key]
            owner = writer["input"]["assigned_agent"]
            offered = writer.get("artifact_refs") or writer.get("proposed_artifact_refs") or []
            previous = current.get(owner, [])
            current[owner] = []
            expected = {_manifest(engine.state,r,writer["input"]["scope_id"]).get("filename")
                        for r in flow["owners"][owner]} if flow.get("retained_documents") else None
            for ref in offered:
                record = engine.state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
                if record.get("source_task_id") == key and (expected is None or record.get("filename") in expected):
                    current[owner].append(ref)
            returned_names = {_manifest(engine.state, ref, writer["input"]["scope_id"])["filename"]
                              for ref in current[owner]}
            for ref in previous:
                record = _manifest(engine.state, ref, writer["input"]["scope_id"])
                name = record["filename"]
                producer = engine.state["tasks"].get(record.get("source_task_id"), {})
                # A failed later revision must not hide the last submitted version
                # that the independent reader actually assessed. Retain its real verdict.
                if (name in returned_names or ref not in writer.get("revision_base_refs", [])
                        or record.get("artifact_io") != "gateway" or record.get("owner_agent") != owner
                        or ref not in producer.get("artifact_refs", []) or _file_actions(flow["feedback"], name)[0]):
                    continue
                decision = next((r for r in flow.get("latest_decisions", []) if r["ref"] == ref), None)
                if not decision or decision.get("verdict") not in {"pass", "changes_requested"}:
                    continue
                for check in reversed(flow.get("history", [])):
                    reader = engine.state["tasks"].get(check["review_task_id"], {})
                    if (decision in check["decisions"] and reader.get("input", {}).get("assigned_agent") == "reviewer"
                            and reader["input"]["scope_id"] == writer["input"]["scope_id"]
                            and (read := _matching_read(reader, ref)) and decision.get("read_event") in read["evidence_event_ids"]):
                        current[owner].append(ref)
                        break
        flow["candidate_refs"] = _unique([*(r for refs in current.values() for r in refs),
                                           *(d["ref"] for d in flow.get("retained_documents", []))])
    flow.update(stage="blocked", reason=detail)


def _block(engine, root, flow, detail):
    record_stop(engine, flow, detail)
    root["summary"] = detail
    engine._finish(root, "BLOCKED", detail)
    return True


def _wait(root, ids):
    root.update(wait_for=ids, status="WAITING_CHILD")


def _unique(refs):
    result = []
    for ref in refs:
        if ref not in result:
            result.append(ref)
    return result


def repeated_target_export(engine, task, paths):
    """Resolve a duplicate export of one amended document to its actual current receipt."""
    bases = task.get("revision_base_refs") or []
    flow = engine.state.get("revision_workflow") or {}
    targeted = flow.get("target") or flow.get("retained_documents") or sum(map(len, flow.get("owners", {}).values())) == 1
    if not task.get("revision_author") or not targeted or len(bases) != 1:
        return None, None
    base = bases[0]
    if base["media_type"] in CODE_MEDIA or not base["media_type"].startswith("text/"):
        return None, None  # An executable has additional tool and test obligations.
    inp = task["input"]
    name = _manifest(engine.state, base, inp["scope_id"])["filename"]
    if paths != [name]:
        return None, None
    # Only a successful export from THIS work order is a usable receipt. Reads and
    # validation errors do not change a file; another tool call might have done so.
    exported = None
    for obs in reversed(task["observations"]):
        if obs["type"] != "tool":
            continue
        receipt = obs["payload"]
        data = receipt.get("data") or {}
        if data.get("tool_name") == "files.read":
            continue
        if not (receipt.get("ok") and not receipt.get("truncated") and data.get("tool_name") == "artifacts.export"
                and data.get("paths") == paths and len(data.get("artifact_refs", [])) == 1 and obs["evidence_event_ids"]):
            return None, None
        exported = data, obs["evidence_event_ids"][0]
        break
    if exported is None:
        return None, None
    data, event = exported
    ref = data["artifact_refs"][0]
    record = _manifest(engine.state, ref, inp["scope_id"])
    if (record.get("filename") != name or record.get("artifact_io") != "gateway"
            or record.get("source_task_id") != inp["task_id"] or record.get("owner_agent") != inp["assigned_agent"]
            or data.get("file_sha256", {}).get(name) != ref["sha256"]):
        return None, None
    writes = latest_writes(task)
    if ref["sha256"] == base["sha256"]:
        others = sorted({d["name"] for d in flow.get("retained_documents", [])}.intersection(writes))
        wrong = " You edited a retained file: " + ", ".join(others) + "." if others else ""
        if name in writes and writes[name] != ref["sha256"]:
            wrong += f" Your last saved edit to {name} had SHA-256 {writes[name]}; check which version is staged."
        return None, (f"The last export of {name} is byte-identical to the rejected version.{wrong} "
                      f"Apply the requested edit to {name}, then export the changed file. "
                      "If the document named by the requester conflicts with the authorized target, report the conflict to the Leader.")
    fingerprint = requirement_fingerprint(TaskInput.model_validate(inp), engine._context(task))
    write = next((o for o in reversed(task["observations"]) if o["type"] == "tool" and o["payload"].get("ok")
                  and o["payload"].get("data", {}).get("tool_name") == "files.write"
                  and o["payload"]["data"].get("path") == name), None)
    if (not write or writes.get(name) != ref["sha256"] or not write["evidence_event_ids"]
            or write["payload"]["data"].get(STAMP_KEY) != fingerprint or data.get(STAMP_KEY) != fingerprint):
        return None, (f"The current export of {name} has no matching edit under the current instructions. "
                      "Read the actual draft and apply the outstanding changes or explain the conflict to the Leader.")
    return {"result_type": "answer", "summary": f"Submitted amended {name} for independent review.",
            "artifact_refs": [ref], "evidence_event_ids": [write["evidence_event_ids"][0], event]}, None


def _writers(engine, root, flow, previous, *, reassign_all=False):
    scope = root["input"]["scope_id"]
    rows = flow["latest_decisions"]
    flow["round"] += 1
    flow["writer_ids"] = []
    retained_files = flow.get("retained_documents", [])
    if retained_files or flow.get("target"):
        flow.setdefault("target_contract", [list(root["input"]["acceptance"]),list(flow["source_refs"])])
    for owner, original in flow["owners"].items():
        if owner not in engine.state["scopes"][scope] or owner == "reviewer":
            return _block(engine, root, flow, "An independently qualified examiner is required for the previous "
                          "author's work. The assigned Reviewer cannot clear their own product.")
        current = previous.get(owner, original)
        corrections = [row["reason"] for row in rows if row["ref"] in current and row["verdict"] != "pass"]
        if previous and not corrections and not reassign_all:
            continue  # Other owners' successfully reviewed versions remain part of the package.
        refs = _unique([*current, *original, *flow["source_refs"], *(d["ref"] for d in retained_files)])
        goal = ("Revise your part of the returned delivery in accordance with the requester's amendment. "
                "Read the assigned versions and sources. Preserve unaffected content and deliverables. "
                "Export the complete current files for your part, including unchanged products as needed. "
                "Use the original paths unless the requester wants a different format or name.")
        if any(r["media_type"] == "text/html" for r in current):
            goal += (" For page-specific edits, inspect the actual HTML slide containers in order, including "
                     "references and appendices. Apply visible text in the requested container. Verify its "
                     "position in the edited file before export.")
        if retained_files or flow.get("target"):
            names = [_manifest(engine.state, r, scope)["filename"] for r in original]
            goal += (" Your only export targets are " + ", ".join(names) + ". Read the accompanying files "
                     "as evidence. Their exact delivered versions are already retained by the controller.")
        retained = [edit["instruction"] for edit in engine.state["team_options"].get("continued_member_edits", [])
                    if edit["slot"] == owner]
        for ref in original:
            name = _manifest(engine.state, ref, scope).get("filename")
            retained.extend("Earlier requester edit explicitly retained for " + name + ": " + edit
                            for edit in flow.get("preserved_amendments", {}).get(name, []))
        criteria = [root["input"]["goal"], *root["input"]["acceptance"], flow["feedback"], *retained, *corrections]
        writer = engine._new_task(owner, goal, scope, root["input"]["task_id"], refs, list(dict.fromkeys(criteria)))
        if not any(ref["media_type"] in CODE_MEDIA for ref in current):
            extras = sorted({"files.write","artifacts.export"} - set(engine.tools.catalog(owner)))
            writer["work_order"] = engine._work_order(root, owner, {"capability":"author","extra_tools":extras})
        writer["revision_author"] = True
        writer["revision_base_refs"] = current
        flow["writer_ids"].append(writer["input"]["task_id"])
    flow["stage"] = "writing"
    _wait(root, flow["writer_ids"])
    engine._event("requester_rework_assigned", root["input"]["task_id"], scope,
                  round=flow["round"], writers=flow["writer_ids"], delivery_id=flow["delivery_id"])
    return True


def _expand_updated_scope(engine, root, flow):
    retained = flow.get("retained_documents", [])
    if not retained or flow.get("target_contract") == [root["input"]["acceptance"],flow["source_refs"]]:
        return False
    if flow["round"] >= flow["max_review_rounds"]:
        return _block(engine,root,flow,"The requirements changed after a file-scoped edit. The expanded package "
                      "still needs work and independent review.")
    current = {owner:list(refs) for owner,refs in flow.get("current_by_owner", {}).items()}
    for entry in retained:
        ref = entry["ref"]
        manifest = _manifest(engine.state,ref,root["input"]["scope_id"])
        manifest["artifact_io"] = "revision_baseline"
        owner = manifest["owner_agent"]
        originals = flow["owners"].setdefault(owner, [])
        current.setdefault(owner,list(originals)).append(ref)
        originals.append(ref)
    flow.update(retained_documents=[], latest_decisions=[], current_by_owner={})
    return _writers(engine,root,flow,current,reassign_all=True)


def _review(engine, root, flow):
    state = engine.state
    outputs = flow.setdefault("current_by_owner", {})
    writers = [state["tasks"][key] for key in flow["writer_ids"]]
    for writer in writers:
        key = writer["input"]["task_id"]
        if writer["status"] == "OFFERED" and writer["offer_answered"]:
            return _block(engine, root, flow, f"The previous author declined work order {key}; their revision remains outstanding.")
        if writer["status"] in TERMINAL_STATUSES and writer["status"] != "DONE":
            failure = next((o["payload"]["message"] for o in reversed(writer["observations"])
                            if o["payload"].get("code")=="MISSING_DELIVERY"),None)
            return _block(engine, root, flow, f"Author {key} did not deliver their revision: "
                          + str(failure or writer.get("error") or writer["status"]))
    for writer in writers:
        if writer["status"] == "READY" and writer["accepted"]:
            outcome = _open_next(engine, root, flow, writer)
            if outcome:
                return True
    if any(writer["status"] != "DONE" for writer in writers):
        return False
    for writer in writers:
        outputs[writer["input"]["assigned_agent"]] = writer["artifact_refs"]
    if _expand_updated_scope(engine,root,flow):
        return True
    targets = _unique([r for refs in outputs.values() for r in refs])
    carried = [d["ref"] for d in flow.get("retained_documents", [])]
    flow["candidate_refs"] = [*targets,*carried]
    pending_package = False
    if flow.get("from_checkpoint") and flow.get("customer_products"):
        from .customer_products import product_status
        matches, missing = product_status(state, root, flow["candidate_refs"])
        pending_package = bool(flow.get("target") and (missing or any(len(rows) > 1 for rows in matches.values())))
        deliverable_refs = [ref for refs in matches.values() for ref in refs]
        # Unchanged commissioned siblings still need a publication review. Internal evidence
        # remains readable. If the package cannot be released yet, first let the
        # requester see the actual verdict on the amendment they commissioned.
        if not pending_package:
            cleared = [d["ref"] for d in flow.get("retained_documents", [])
                       if d.get("clearance_for_this_edit") == flow["delivery_id"]]
            targets = _unique([*targets, *(r for r in carried if r in deliverable_refs and r not in cleared)])
    if not targets:
        # A genuine withdrawal can leave no customer file. The examiner still inspects the
        # recorded authorization, old versions, and sources before the leader reports it.
        body = "No files remain in this revised package.\n" + flow["feedback"] + "\n" + canonical_json(flow["coverage"])
        targets = [engine._register_input(root["input"]["scope_id"], "withdrawal-record.txt", body, "revision-check")]
        flow["withdrawal_receipt"] = targets[0]
    baselines = [r for refs in flow["owners"].values() for r in refs]
    support = [r for r in _unique([*flow["source_refs"], *baselines, *carried]) if r not in targets]
    scope = root["input"]["scope_id"]
    broad = ((flow.get("from_checkpoint") and not pending_package) or requests_full_review(flow["feedback"])
             or mandatory_release_review([root["input"]["goal"], *root["input"]["acceptance"]])
             or any(r["media_type"] in CODE_MEDIA for r in targets))
    goal = ("Independently review the entire revised delivery against the current assignment and evidence. "
            if broad else "Check the requested edits only. Verify every current amendment and any substantive "
            "regression introduced since the baseline. Record unrelated pre-existing concerns as reservations. ")
    goal += ("Inspect every exact target. Compare it with its previous version. Preserve all required products. "
             "Distinguish previous drafts from factual evidence. Return a grounded decision per target.")
    criteria = [root["input"]["goal"], *root["input"]["acceptance"], flow["feedback"]]
    if question := flow.pop("reviewer_question", None):
        criteria.append("The Leader requests clarification of your previous finding: " + question
                        + " Identify the current requirement and exact new regression or unmet amendment. "
                          "If the concern is optional or unrelated to this change, record it as a reservation.")
    reviewer = engine._new_task("reviewer", goal, scope, root["input"]["task_id"], targets+support,
                                list(dict.fromkeys(criteria)))
    reviewer.update(revision_review=True, exact_review_targets=targets, review_support_refs=support)
    flow.update(stage="reviewing", review_task_id=reviewer["input"]["task_id"],
                checked_requirements=list(root["input"]["acceptance"]), checked_sources=list(flow["source_refs"]))
    _wait(root, [flow["review_task_id"]])
    engine._event("requester_revision_review_assigned", root["input"]["task_id"], scope,
                  round=flow["round"], reviewer=flow["review_task_id"], targets=targets, sources=support)
    return True


def _open_next(engine, root, flow, member, refs=None):
    for ref in member["input"]["inputs"] if refs is None else refs:
        if _matching_read(member, ref):
            continue
        field = "requested_review_reads" if member.get("revision_review") else "requested_delivery_reads"
        requested = member.setdefault(field, [])
        if ref in requested:
            name = _manifest(engine.state, ref, member["input"]["scope_id"]).get("filename") or ref["artifact_id"]
            return _block(engine, root, flow, f"{member['input']['assigned_agent']} could not fully open "
                          f"{name} at the bound version {ref['version']}.")
        requested.append(ref)
        # Actual role-scoped reads go through the ordinary tool gateway, producing
        # durable evidence before a model is asked for a substantive decision.
        Dispatcher._apply(engine, member, {"kind":"tool", "resume_state":member["resume_state"],
            "payload":{"tool_name":"files.read", "arguments":{"artifact_ref":ref, "limit":262144}}})
        return True
    return False


def _check(engine, root, flow):
    reviewer = engine.state["tasks"][flow["review_task_id"]]
    if reviewer["status"] == "OFFERED" and reviewer["offer_answered"]:
        return _block(engine, root, flow, "The independent examiner declined this order. The revised files remain unapproved.")
    if reviewer["status"] not in TERMINAL_STATUSES:
        return reviewer["status"] == "READY" and reviewer["accepted"] and _open_next(engine, root, flow, reviewer)
    if reviewer["status"] != "DONE":
        return _block(engine, root, flow, "The revised files are available; independent review did not complete. "
                      + str(reviewer.get("error") or reviewer["status"]))
    if _expand_updated_scope(engine,root,flow):
        return True
    rows = review_rows(engine.state, reviewer, {"summary":reviewer.get("summary") or ""})
    rows = [r for r in rows if r["ref"] in reviewer["exact_review_targets"]]
    flow["latest_decisions"] = rows
    flow["history"].append({"round":flow["round"], "review_task_id":flow["review_task_id"],
                            "decisions":deepcopy(rows)})
    # Fail closed on missing receipts or missing products. Baseline/source reads
    # are bound to this Reviewer work order in addition to the current draft reads.
    if (len(rows) != len(reviewer["exact_review_targets"]) or any(not _matching_read(reviewer,r)
        for r in reviewer["input"]["inputs"]) or any(r["verdict"] not in {"pass","changes_requested"} for r in rows)):
        return _block(engine, root, flow, "The independent review is incomplete for the exact returned bundle or its evidence.")
    if any(r["verdict"] == "changes_requested" for r in rows):
        engine._event("requester_revision_changes_requested", root["input"]["task_id"], root["input"]["scope_id"],
                      reviewer=flow["review_task_id"], round=flow["round"], decisions=rows)
        if not flow["candidate_refs"]:
            return _block(engine,root,flow,"The independent examiner could not confirm withdrawal of the entire package.")
        held = [r["path"] for r in rows if r["verdict"] == "changes_requested" and
                any(d["ref"] == r["ref"] for d in flow.get("retained_documents", []))]
        if held:
            return _block(engine,root,flow,"Independent review requested changes to other commissioned files "
                          "outside this edit: " + ", ".join(held))
        if engine.mode == "real":
            # Stop automatic returns while the Leader weighs the actual finding and remaining budget.
            flow["stage"] = "adjudicating"
            root.update(status="READY", wait_for=[])
            return True
        if flow["round"] >= flow["max_review_rounds"]:
            return _block(engine, root, flow, "Review round limit reached. The current files and outstanding "
                          "corrections are available for the requester.")
        return _writers(engine, root, flow, flow["current_by_owner"])
    if flow.get("from_checkpoint"):
        outcome = ", ".join(r["path"] for r in rows if r["verdict"] == "pass")
        if not flow.get("customer_products"):
            return _block(engine,root,flow,"The selected file has been reviewed. The original delivery "
                          "requirements have not been recorded, so the package remains interim.")
        from .customer_products import customer_refs, product_status
        products = customer_refs(engine.state, root, flow["candidate_refs"])
        matched, missing = product_status(engine.state, root, products)
        if missing:
            return _block(engine,root,flow,"Independent review passed for " + outcome + ". Missing customer products: "
                          + ", ".join(missing))
        ambiguous = [label for label, refs in matched.items() if len(refs) > 1]
        if ambiguous:
            return _block(engine,root,flow,"Independent review passed for " + outcome
                          + ". Several current versions still match these commissioned products: "
                          + ", ".join(ambiguous) + ". Select the intended version before signing the package.")
        carried_passes = [doc["ref"] for doc in flow.get("retained_documents", [])
                          if doc.get("clearance_for_this_edit") == flow["delivery_id"]]
        if not all(ref in carried_passes or any(row["ref"] == ref and row["verdict"] == "pass" for row in rows)
                   for ref in products):
            return _block(engine,root,flow,"A commissioned version still requires an independent review.")
        if any(ref not in products for refs in flow["current_by_owner"].values() for ref in refs):
            return _block(engine,root,flow,"The selected supporting file was reviewed and is available "
                          "in the checkpoint. The Leader must confirm its effects on the commissioned products.")
        # Include evidence in the next edit's handoff while publishing only the cleared customer products.
        for file in flow.get("retained_documents", []):
            if file["ref"] not in products and file["ref"] not in flow["source_refs"]:
                flow["source_refs"].append(file["ref"])
        flow["checked_sources"] = list(flow["source_refs"])
        flow["target_contract"] = [list(root["input"]["acceptance"]), list(flow["source_refs"])]
        flow["candidate_refs"] = products
    flow["stage"] = "leader"
    event = engine._event("requester_revision_reviewed", root["input"]["task_id"], root["input"]["scope_id"],
                          decisions=rows)
    engine._observation(root, event, "child", "success", {"task_id":flow["review_task_id"], "status":"DONE",
        "artifact_refs":flow["candidate_refs"], "summary":"The independent Reviewer reported on these exact files. "
        "Check the scope and reservations in each decision. Decide whether to offer this version to the "
        "requester or identify the specific outstanding requirement. Include reservations in your delivery.",
        "decisions":rows}, [event])
    root.update(status="READY", wait_for=[])
    return True


def ruling_request(flow):
    options = ["stop"]
    if flow["round"] < flow["max_review_rounds"]:
        options.append("repair")
    if not flow.get("clarification_used"):
        options.append("clarify")
    return {"review_task_id":flow["review_task_id"], "round":flow["round"],
            "requester_amendment":flow["feedback"], "current_requirements":flow["checked_requirements"],
            "decisions":flow["latest_decisions"], "actions":options}


def adjudicate(engine, root, reply):
    flow = engine.state["revision_workflow"]
    request = ruling_request(flow)
    ruling = (reply.get("resume_state") or {}).get("leader_review_ruling") or {}
    reason = str(ruling.get("reason") or "").strip()[:700]
    action = ruling.get("action")
    if (reply["kind"] != "submit" or not reason or ruling.get("review_task_id") != request["review_task_id"]
            or action not in request["actions"]):
        return _block(engine, root, flow, "The Leader could not resolve the outstanding review: " +
                      (reply.get("payload", {}).get("message") or "no valid decision on the current findings."))
    decision = {"action":action,"reason":reason,"review_task_id":request["review_task_id"],
                "round":flow["round"],"files":deepcopy(flow["candidate_refs"])}
    flow.setdefault("leader_decisions", []).append(decision)
    engine._event("leader_review_disposition", root["input"]["task_id"], root["input"]["scope_id"], **decision)
    if action == "stop":
        return _block(engine, root, flow, "The Leader stopped this version with outstanding corrections. " + reason)
    if action == "clarify":
        flow.update(clarification_used=True, reviewer_question=reason + " Previous findings: " +
                    " | ".join(row["reason"] for row in flow["latest_decisions"] if row["verdict"] == "changes_requested"))
        return _review(engine, root, flow)
    return _writers(engine, root, flow, flow["current_by_owner"])


def reconcile(engine):
    state = engine.state
    flow = state.get("revision_workflow")
    if not flow:
        return False
    root = state["tasks"][state["root_task_id"]]
    if not root["accepted"] or root["status"] in TERMINAL_STATUSES:
        return False
    try:
        for ref in state.get("update_sources", []):
            if ref not in flow["source_refs"]:
                _manifest(state, ref, root["input"]["scope_id"])
                flow["source_refs"].append(ref)
        if flow["stage"] == "scheduled":
            if flow.get("customer_products"):
                root["customer_products"] = deepcopy(flow["customer_products"])
                root["resume_state"]["customer_products"] = list(root["customer_products"])
            return _writers(engine, root, flow, {})
        if flow["stage"] == "writing":
            return _review(engine, root, flow)
        if flow["stage"] == "reviewing":
            return _check(engine, root, flow)
        if flow["stage"] in {"leader","adjudicating"} and _expand_updated_scope(engine,root,flow):
            return True
        if flow["stage"] in {"leader", "adjudicating"} and (flow["checked_requirements"] != root["input"]["acceptance"]
                                          or flow.get("checked_sources", flow["source_refs"]) != flow["source_refs"]):
            if flow["round"] >= flow["max_review_rounds"]:
                return _block(engine, root, flow, "The requester amended the requirements after the last review.")
            flow["round"] += 1
            return _review(engine, root, flow)
        if flow["stage"] == "leader" and root["status"] == "READY":
            return _open_next(engine,root,flow,root,flow["candidate_refs"])
    except ValueError as exc:
        return _block(engine, root, flow, str(exc))
    return False


def verify_submission(state, task, payload):
    scope = task["input"]["scope_id"]
    if task.get("revision_author"):
        refs = payload["artifact_refs"]
        writes = latest_writes(task)
        for ref in refs:
            name = _manifest(state,ref,scope).get("filename")
            if name in writes and writes[name] != ref["sha256"]:
                raise ValueError(f"Export and submit the latest revision of {name}.")
        if any((_manifest(state, r, scope).get("artifact_io") != "gateway"
                            or _manifest(state, r, scope).get("owner_agent") != task["input"]["assigned_agent"]
                            or _manifest(state, r, scope).get("source_task_id") != task["input"]["task_id"]) for r in refs):
            raise ValueError("Return your current work order's exported products for independent inspection.")
        state["revision_workflow"]["coverage"][task["input"]["assigned_agent"]] = coverage(state,task,refs)
    elif task["input"]["task_id"] == state["root_task_id"] and (flow := state.get("revision_workflow")):
        expected = sorted(canonical_json(r) for r in flow["candidate_refs"])
        if flow["stage"] != "leader" or sorted(canonical_json(r) for r in payload["artifact_refs"]) != expected:
            raise ValueError("Only the exact package returned by this revision's independent reviewer may be delivered.")
