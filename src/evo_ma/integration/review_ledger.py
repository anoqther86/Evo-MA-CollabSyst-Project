"""Bind ordinary and formal review decisions to the versions seen by the assigned reviewer."""
import re
from .work_orders import is_author
from .document_scope import edits_only
from hashlib import sha256


_PATH = re.compile(r"(?<![\w/.-])(?:[\w.-]+/)*[\w-][\w.-]*\.(?:md|txt|html?|csv|tsv|json|ya?ml|py|js|css|pdf|docx|xlsx|pptx)\b", re.I)
_OUTCOMES = {"pass", "changes_requested", "unread", "reference"}
_FINAL_REVIEW = re.compile(
    r"\b(?:re[- ]?(?:read|review|check)|independently (?:review|verify|inspect|check|approve))\b"
    r".{0,110}\b(?:corrected|revised|final|both|each|every|before (?:delivery|release|publishing))\b"
    r"|\b(?:corrected|revised|final)\s+(?:version|files?|copies|drafts?)\b.{0,80}"
    r"\b(?:re[- ]?reviewed|re[- ]?read|independently (?:reviewed|checked|verified))\b"
    r"|\b(?:fact[- ]checker|reviewer|second reader)\b.{0,32}\b(?:read|inspect|check|verify|clear)\b"
    r".{0,40}\b(?:revised|corrected|final)\b"
    r"|(?:复核|复审|重新(?:查阅|检查)).{0,35}(?:修订|最终|每份|两份|再交付)"
    r"|(?:修订|修改|交付前).{0,25}(?:复审|复核)", re.I)
_HOLD = re.compile(r"\b(?:not\s+(?:yet\s+)?(?:cleared|approved|reviewed|ready for (?:release|publication))"
                   r"|(?:withhold(?:ing)?|withheld)\s+(?:my\s+)?(?:approval|sign[- ]?off)"
                   r"|(?:re-?review|changes)\s+(?:is\s+|are\s+)?required)\b"
                   r"|尚未(?:复审|批准|通过)|暂不放行|需要返工|仍需复审", re.I)


def release_hold(text):
    for match in _HOLD.finditer(text):
        if not re.search(r"\bno\s+(?:(?:further|additional|mandatory)\s+)?$", text[:match.start()], re.I):
            return True
    return False


def record_export_names(state, receipt, scope):
    """The gateway returns names and immutable references in the same order."""
    data = receipt.get("data") or {}
    refs, paths = receipt.get("artifact_refs", []), data.get("paths", [])
    if (not receipt.get("ok") or data.get("tool_name") != "artifacts.export"
            or len(refs) != len(paths) or not isinstance(data.get("file_sha256"), dict)):
        return
    for ref, name in zip(refs, paths):
        record = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
        if (record.get("ref") == ref and scope in record.get("scopes", [])
                and record.get("artifact_io") == "gateway" and data["file_sha256"].get(name) == ref["sha256"]):
            record["filename"] = name


def _file(state, ref, scope):
    record = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
    if record.get("ref") == ref and scope in record.get("scopes", []):
        if not record.get("filename") and record.get("artifact_io") == "gateway":
            author = state.get("tasks", {}).get(record.get("source_task_id"), {})
            for obs in author.get("observations", []):
                receipt = obs.get("payload", {})
                if ref in receipt.get("artifact_refs", []):
                    record_export_names(state, receipt, scope)
                    if record.get("filename"):
                        break
        return record
    return {}


def _matching_read(task, ref):
    for obs in reversed(task.get("observations", [])):
        receipt = obs.get("payload", {})
        data = receipt.get("data") or {}
        if (obs.get("type") == "tool" and obs.get("status") in {"ok", "success"}
                and receipt.get("ok") and not receipt.get("truncated") and not data.get("truncated")
                and receipt.get("request_id") == obs.get("request_id") and obs.get("evidence_event_ids")
                and data.get("tool_name") == "files.read" and data.get("artifact_ref") == ref
                and data.get("sha256") == ref["sha256"] and isinstance(data.get("text"), str)
                and sha256(data["text"].encode()).hexdigest() == ref["sha256"]):
            return obs
    return None


def missing_inspection(task, state):
    """A reviewer may not clear an available target from another actor's summary."""
    inp = task["input"]
    if inp["assigned_agent"] != "reviewer" or inp["task_kind"] != "work":
        return None
    votes = state.get("file_verdicts", {})
    votes = votes if isinstance(votes, dict) else {}
    evaluating = any(isinstance(row, dict) and row.get("verdict") in {"pass", "changes_requested"}
                     for row in votes.values())
    for i, ref in enumerate(inp["inputs"],1):
        alias = f"ref{i}"
        row = votes.get(alias)
        inspecting = (ref in task.get("exact_review_targets", []) or
                      evaluating and ref in task.get("review_support_refs", []) or
                      isinstance(row, dict) and row.get("verdict") in ("pass", "changes_requested", "unread"))
        if not inspecting or ref in task.get("requested_review_reads", []):
            continue
        if _matching_read(task,ref) is None:
            return alias,ref
    return None


def unanchored_decision(task, state):
    rows = state.get("file_verdicts", {})
    if not isinstance(rows, dict):
        return None
    for i, ref in enumerate(task["input"]["inputs"],1):
        row = rows.get(f"ref{i}")
        if ref in task.get("requested_review_reads",[]) and isinstance(row,dict) and row.get("verdict") in {"pass", "changes_requested"}:
            read = _matching_read(task,ref)
            if read and not _anchor_matches(row, read):
                return f"ref{i}"
    return None


def _anchor_matches(row, read):
    body = " ".join(read["payload"]["data"]["text"].split())
    excerpt = row.get("excerpt")
    if not isinstance(excerpt,str) or len(excerpt)>300:
        return False
    quote = " ".join(excerpt.split())
    return bool(quote) and len(quote) >= min(8, len(body)) and quote in body


def review_rows(state, task, payload):
    inp = task["input"]
    if inp["assigned_agent"] != "reviewer" or is_author(task.get("work_order")) or task.get("assessment_assignment"):
        return []
    raw = task["resume_state"].get("file_verdicts")
    raw = raw if isinstance(raw, dict) else {}
    missing_sources = [ref for ref in task.get("review_support_refs", []) if not _matching_read(task, ref)]
    output = []
    for i, ref in enumerate(inp["inputs"], 1):
        record = _file(state, ref, inp["scope_id"])
        if not record:
            continue
        formal = inp["task_kind"] == "review"
        row = raw.get(f"ref{i}", {})
        row = row if isinstance(row, dict) else {}
        verdict = payload.get("verdict") if formal else row.get("verdict")
        reason = payload["summary"] if formal else row.get("reason")
        read = _matching_read(task, ref)
        event = read["evidence_event_ids"][0] if read else None
        if not isinstance(verdict, str) or verdict not in _OUTCOMES or not isinstance(reason, str) or not reason.strip():
            verdict, reason = "unread", "No individual decision was recorded for this version."
        if verdict in {"pass", "changes_requested"} and not event:
            verdict, reason = "unread", "Read the complete immutable file before deciding on this version."
        if verdict == "pass" and record.get("owner_agent") == inp["assigned_agent"]:
            verdict, reason = "unread", "Independent acceptance requires a different author and examiner."
        if verdict in {"pass", "changes_requested"} and missing_sources and ref in task.get("exact_review_targets", []):
            names = [_file(state, source, inp["scope_id"]).get("filename") or source["artifact_id"] for source in missing_sources]
            verdict, reason = "unread", "The supporting material for this decision still needs inspection: " + ", ".join(names)
        if verdict in {"pass", "changes_requested"} and ref in task.get("requested_review_reads",[]) and not _anchor_matches(row,read):
            verdict, reason = "unread", "The fresh review decision did not identify any inspected text from this version."
        if verdict in {"pass", "reference"} and not formal:
            path = record.get("filename") or ""
            statements = re.split(r"\n|[.;!?](?=\s|$)|[,，；。]|\b(?:but|however)\b", payload["summary"], flags=re.I)
            hold = next((part for part in statements if release_hold(part) and
                         (len(inp["inputs"]) == 1 or path and path in part or ref["artifact_id"] in part)), "")
            if release_hold(reason):
                verdict = "changes_requested"
            elif hold:
                verdict, reason = "changes_requested", hold.strip()
        output.append({"ref":ref, "path":record.get("filename"), "owner":record.get("owner_agent"),
                       "verdict":verdict, "reason":reason[:2400], "read_event":event})
        if verdict == "changes_requested" and read and _anchor_matches(row, read):
            output[-1]["excerpt"] = row["excerpt"].strip()
        if verdict == "pass" and isinstance(row.get("reservation"), str) and row["reservation"].strip():
            output[-1]["reservation"] = row["reservation"].strip()[:2400]
    known = {r["path"] for r in output}
    # A reference can be absent from a flawed assignment. Remember the named review target
    # so a later export under that name cannot silently escape its commissioned check.
    for name in dict.fromkeys(_PATH.findall(inp["goal"])):
        if name not in known:
            output.append({"ref":None, "path":name, "verdict":"unread",
                           "reason":"Named in the review assignment, but no matching version was supplied."})
    if inp["task_kind"]=="work" and edits_only(inp["goal"]):
        for row in output:
            row["review_scope"] = "requested_edits"
    return output


def latest_product_reviews(state, scope, refs):
    """The most recent target decision and receipt for each exact proposed file."""
    latest = {}
    for event in state["events"]:
        if event["scope_id"] != scope:
            continue
        if event["type"] == "human_update_applied":
            latest.clear()
        if event["type"] != "artifact_review_recorded":
            continue
        for row in event["data"]["items"]:
            if row.get("ref") in refs and row["verdict"] != "reference":
                ref = row["ref"]
                key = (ref["artifact_id"], ref["version"])
                root = state["tasks"][state["root_task_id"]]
                version = root.get("requirement_version")
                criteria = event["data"].get("root_acceptance")
                if ((version is not None and event["data"].get("requirement_version") != version)
                        or criteria is not None and criteria != root["input"].get("acceptance", [])):
                    latest.pop(key, None)
                else:
                    latest[key] = (event.get("task_id"), row)
    return latest


def reviewed_product_bodies(state, task, refs):
    """A whole-file review can identify one commissioned body in its own immutable file."""
    from collections import Counter
    from .customer_products import product_status
    products, _ = product_status(state, task, refs)
    # A shared file (including a copy of the same bytes) needs separate evidence for each obligation.
    uses = Counter(ref["sha256"] for versions in products.values() for ref in versions)
    scope = task["input"]["scope_id"]
    decisions = latest_product_reviews(state, scope, refs)
    verified = {}
    for label, versions in products.items():
        if len(versions) != 1 or uses[versions[0]["sha256"]] != 1:
            continue
        ref = versions[0]
        reviewer_id, row = decisions.get((ref["artifact_id"], ref["version"]), (None, {}))
        reviewer = state["tasks"].get(reviewer_id, {})
        record = _file(state, ref, scope)
        if (row.get("verdict") != "pass" or row.get("review_scope") == "requested_edits"
                or reviewer.get("status") != "DONE" or reviewer["input"]["assigned_agent"] != "reviewer"
                or reviewer["input"]["scope_id"] != scope or ref not in reviewer["input"]["inputs"]
                or is_author(reviewer.get("work_order")) or reviewer.get("assessment_assignment")
                or record.get("owner_agent") == "reviewer" or row.get("path") != record.get("filename")):
            continue
        read = _matching_read(reviewer, ref)
        if read and row.get("read_event") in read["evidence_event_ids"]:
            verified[label] = {"filename":row["path"], "ref":ref, "review_task":reviewer_id,
                               "read_event":row["read_event"], "finding":row["reason"],
                               "reservation":row.get("reservation")}
    return verified


def complete_file_delivery(state, task, products, receipts, files, offered):
    """An explicit Leader submission may use intact, distinct whole-product decisions."""
    if not products or set(receipts) != {p["requested_item"] for p in products}:
        return False
    if any(state["tasks"][child]["status"] != "DONE" for child in task.get("children", [])):
        return False
    instructions = " ".join([task["input"]["goal"], *task["input"].get("acceptance", [])])
    if re.search(r"\binline\b|\bin (?:the |your |a |this )?(?:chat|reply|message|response)\b", instructions, re.I):
        return False  # The Leader must also check the separately requested inline content.
    if len(offered) != len(receipts) or any(row["ref"] not in offered for row in receipts.values()):
        return False
    opened = {(f["ref"], f["version"], f["sha256"], f["name"]) for f in files if f.get("length", 0) > 0}
    scope = task["input"]["scope_id"]
    from .customer_products import submission_choices
    selected, conflicts = submission_choices(state, scope, offered)
    if conflicts or selected != offered:
        return False
    for row in receipts.values():
        ref = row["ref"]
        if (ref["artifact_id"], ref["version"], ref["sha256"], row["filename"]) not in opened:
            return False
    return True


def reviewed_leader_handoff(state, task, proposed):
    """A bounded Leader order may offer an unchanged, independently cleared final product for delivery checking."""
    inp = task["input"]
    if (inp["assigned_agent"] != "coordinator" or not inp.get("parent_task_id") or not proposed["artifact_refs"]
            or not is_author(task.get("work_order")) or proposed.get("result_type") != "answer"):
        return []
    scope = inp["scope_id"]
    refs = []
    for offered in proposed["artifact_refs"]:
        if offered in inp["inputs"]:
            refs.append(offered)
            continue
        copy = _file(state, offered, scope)
        if (not copy.get("filename") or copy.get("artifact_io") != "gateway" or copy.get("owner_agent") != "coordinator"
                or copy.get("source_task_id") != inp["task_id"]):
            return []
        originals = [ref for ref in inp["inputs"] if ref["sha256"] == offered["sha256"]
                     and ref["media_type"] == offered["media_type"]
                     and _file(state, ref, scope).get("filename") == copy["filename"]]
        if len(originals) != 1 or originals[0] in refs:
            return []
        refs.append(originals[0])
    reviews = latest_product_reviews(state, scope, refs)
    checked = []
    for ref in refs:
        manifest = _file(state, ref, scope)
        owner = state["tasks"].get(manifest.get("source_task_id"), {})
        check_id, row = reviews.get((ref["artifact_id"], ref["version"]), (None, {}))
        examiner = state["tasks"].get(check_id, {})
        if (manifest.get("artifact_io") != "gateway" or owner.get("status") != "DONE"
                or ref not in owner.get("accepted_writer_products", [])
                or examiner.get("status") != "DONE" or examiner["input"]["assigned_agent"] != "reviewer"
                or examiner["input"]["scope_id"] != scope or examiner["input"]["assigned_agent"] == manifest["owner_agent"]
                or row.get("verdict") != "pass" or row.get("review_scope") == "requested_edits"
                or not row.get("read_event") or not _matching_read(examiner, ref)):
            return []
        checked.append(row)
    root = state["tasks"][state["root_task_id"]]
    return [] if pending_file_reviews(state, root, {**proposed,"artifact_refs":refs}) else checked


def repair_check(row):
    ref = row["ref"]
    label = row.get("path") or ref["artifact_id"]
    excerpt = row.get("excerpt")
    detail = row["reason"]
    if excerpt and excerpt not in detail:
        detail += f' Observed passage: “{excerpt}”.'
    return f"Repeat the check from {label} v{ref['version']} ({ref['sha256'][:12]}): {detail}"


def prior_repair_check(state, ref, scope):
    """Carry the most recent specific defect of this product into normal and recovered reviews."""
    manifest = _file(state, ref, scope)
    if not manifest:
        return None
    for event in reversed(state.get("events", [])):
        if event["type"] != "artifact_review_recorded" or event["scope_id"] != scope:
            continue
        for row in event["data"]["items"]:
            other = row.get("ref")
            if not other or (other != ref and (not manifest.get("filename") or row.get("path") != manifest["filename"]
                                               or row.get("owner") != manifest.get("owner_agent"))):
                continue
            if row["verdict"] == "changes_requested" and row.get("read_event"):
                return repair_check(row)
            if row["verdict"] == "pass" and row.get("read_event"):
                return None
    return None


def pending_file_reviews(state, task, proposed):
    inp = task["input"]
    if inp["task_id"] != state["root_task_id"] or inp["assigned_agent"] != "coordinator":
        return []
    scope = inp["scope_id"]
    from .customer_products import customer_refs, declarations
    contracted = declarations(state, task)
    refs = customer_refs(state, task, proposed.get("artifact_refs", []))
    latest = {}
    edit_reviews = {}
    antecedents = {}
    for ref in refs:
        author = state.get("tasks", {}).get(_file(state,ref,scope).get("source_task_id"), {})
        if author.get("input", {}).get("scope_id") == scope:
            antecedents[(ref["artifact_id"],ref["version"])] = [
                original for original in author["input"]["inputs"] if _matching_read(author,original)]
    requirements = " ".join([inp.get("goal", ""), *inp.get("acceptance", [])])
    for ref in refs:
        manifest = _file(state, ref, scope)
        author = state.get("tasks", {}).get(manifest.get("source_task_id"), {})
        if contracted or (author.get("status") == "DONE" and author.get("input", {}).get("scope_id") == scope
                and ref in author.get("accepted_writer_products", [])):
            latest[(ref["artifact_id"], ref["version"])] = {
                "ref":ref, "name":manifest.get("filename"), "status":"reread", "origin":None,
                "detail":"The assigned reviewer must check this commissioned deliverable before it reaches the requester."}
    if _FINAL_REVIEW.search(requirements):
        named = set(_PATH.findall(requirements))
        for ref in refs:
            manifest = _file(state, ref, scope)
            path = manifest.get("filename")
            if not manifest or (named and path not in named) or manifest.get("owner_agent") == "human" and not named:
                continue
            latest[(ref["artifact_id"],ref["version"])] = {"ref":ref, "name":path, "status":"reread",
                "detail":"The requester asked for independent final review.", "origin":None}
    # The event sequence also covers reopened tasks and repeated reviews of the same version.
    recorded = {e.get("task_id") for e in state["events"] if e["type"] == "artifact_review_recorded"}
    for event in state["events"]:
        if event["scope_id"] != scope:
            continue
        if event["type"] == "human_update_applied":
            for decision in (*latest.values(), *edit_reviews.values()):
                if decision["status"] == "pass":
                    decision.update(status="reread",detail="The requester amended this assignment after the previous review.")
            continue
        if event["type"] == "artifact_review_recorded":
            items = event["data"]["items"]
        elif event["type"] == "task_terminal" and event.get("task_id") not in recorded:
            prior = state.get("tasks", {}).get(event["task_id"], {})
            if (prior.get("input", {}).get("assigned_agent") != "reviewer"
                    or prior["input"]["scope_id"] != scope or not prior["input"]["inputs"]):
                continue
            items = review_rows(state, prior, prior.get("formal_review") or {"summary":prior.get("summary") or ""})
        else:
            continue
        for ref in refs:
            manifest = _file(state, ref, scope)
            if not manifest:
                continue
            related = []
            for row in items:
                checked = row.get("ref")
                if checked == ref:
                    related.insert(0, row)
                elif (checked and checked["artifact_id"] == ref["artifact_id"]
                      or row.get("path") and row["path"] == manifest.get("filename")
                      and (not checked or manifest.get("owner_agent") == row.get("owner"))):
                    related.append(row)
                elif (not contracted and row["verdict"] == "changes_requested" and checked and
                      checked in antecedents.get((ref["artifact_id"],ref["version"]), [])):
                    related.append(row)
            if not related or related[0]["verdict"] == "reference":
                continue
            row = related[0]
            name = manifest.get("filename") or ref["artifact_id"]
            good = row["verdict"] == "pass" and row["ref"] == ref and row.get("read_event")
            detail = row["reason"] if row["ref"] == ref else "The review does not cover these exact exported bytes."
            if row["verdict"] == "changes_requested" and row.get("ref") and row.get("read_event"):
                if row["ref"] != ref:
                    detail = repair_check(row)
                elif row.get("excerpt") and row["excerpt"] not in detail:
                    detail += f' Observed passage: “{row["excerpt"]}”.'
            disposition = "revise" if row["ref"] == ref and row["verdict"] == "changes_requested" else "reread"
            ledger = edit_reviews if row.get("review_scope")=="requested_edits" else latest
            key = (ref["artifact_id"], ref["version"])
            previous = ledger.get(key, {})
            if (previous.get("status") == "revise" and previous.get("read_event") and not good
                    and (disposition != "revise" or not row.get("read_event"))):
                # An unfinished reinspection cannot clear a verified defect on these exact bytes.
                continue
            ledger[key] = {"ref":ref, "name":name, "status":"pass" if good else disposition,
                "detail":detail, "origin":event.get("task_id")}
            if disposition == "revise" and row.get("read_event"):
                ledger[key]["read_event"] = row["read_event"]
            if ledger is edit_reviews:
                ledger[(ref["artifact_id"],ref["version"])]["review_scope"] = "requested_edits"
    return [row for ledger in (edit_reviews,latest) for row in ledger.values() if row["status"] != "pass"]


def describe_review_gaps(gaps):
    descriptions = [f"{g['name'] or g['ref']['artifact_id']} v{g['ref']['version']} "
                    f"({g['ref']['artifact_id']}, {g['ref']['sha256'][:12]}): {g['detail']}" for g in gaps]
    if gaps:
        return ("Review outstanding. Repair any rejected file; have the reviewer inspect each current target before "
                "final delivery. " + " | ".join(descriptions))[:2500]
    return None


def review_delivery_gap(state, task, proposed):
    return describe_review_gaps(pending_file_reviews(state,task,proposed))


def dispatch_reread(engine, task, gaps, decision_id):
    """Resume a previously commissioned check of specific files using the ordinary scoped dispatcher."""
    state, scope = engine.state, task["input"]["scope_id"]
    if (not gaps or any(g["status"] != "reread" for g in gaps) or "reviewer" not in state["scopes"][scope]
            or len(state["tasks"]) >= state["budget"]["max_tasks"] + 1
            or task["step_seq"] >= state["budget"]["max_steps"] - 1):
        return False
    limited = gaps[0].get("review_scope")=="requested_edits"
    gaps = [g for g in gaps if (g.get("review_scope")=="requested_edits")==limited]
    targets = [g["ref"] for g in gaps]
    target_paths = {g["name"] for g in gaps if g["name"]}
    refs = list(targets)
    notes = []
    for gap in gaps:
        old = state["tasks"].get(gap["origin"], {})
        if old and old["input"]["scope_id"] == scope:
            for ref in old["input"]["inputs"]:
                record = _file(state, ref, scope)
                if ref not in refs and record and record.get("filename") not in target_paths and ref["artifact_id"] not in {
                        t["artifact_id"] for t in targets}:
                    refs.append(ref)
            if old["input"]["goal"] not in notes:
                notes.append(old["input"]["goal"])
    if len(refs) > 16:
        return False
    attempts = task.setdefault("dispatched_file_reviews", [])
    binding = [targets,decision_id]
    if limited:
        binding.append("requested_edits")
    if binding in attempts:
        return False
    labels = [f"ref{i} ({g['name'] or g['ref']['artifact_id']})" for i,g in enumerate(gaps,1)]
    goal = ("Independently re-read and review these immutable targets: " + ", ".join(labels)
            + ". Any additional refs are supporting materials. Issue a pass, unread or changes_requested "
              "decision with a specific reason for EACH target. Only pass a file after reading its full bytes. "
            + " Earlier findings: " + " | ".join(g["detail"] for g in gaps)[:1600])
    if limited:
        goal = "Check the requested edits only against the original work product and amendment. "+goal
    criteria = [task["input"]["goal"][:1600], *[note[:1100] for note in notes[:3]]]
    for ref in targets:
        if earlier := prior_repair_check(state, ref, scope):
            criteria.append(earlier)
    engine._delegate(task, {"target_agent":"reviewer","goal":goal,"input_refs":refs,"acceptance":criteria,
                            "reason":"Complete the outstanding check on the actual files."})
    if task.get("wait_for"):
        state["tasks"][task["wait_for"][0]]["exact_review_targets"] = targets
    attempts.append(binding)
    engine._event("exact_review_dispatched",task["input"]["task_id"],scope,targets=targets)
    return True
