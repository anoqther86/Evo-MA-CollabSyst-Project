"""Ground the Leader's author and final handoff receipts against unchanged file versions."""
from hashlib import sha256
import re
from .work_orders import is_author


def _tools(state, scope, events):
    for event in events:
        if event["type"] != "tool_receipt" or event["data"].get("ok") is not True:
            continue
        rid = event["data"].get("request_id")
        req = state.get("requests", {}).get(rid, {})
        receipt = req.get("result") or {}
        if (not rid or req.get("scope_id") != scope or req.get("task_id") != event["task_id"]
                or req.get("type") != "tool" or req.get("status") != "DONE"
                or req.get("request_id") != rid or receipt.get("request_id") != rid or receipt.get("ok") is not True):
            continue
        data = receipt.get("data") or {}
        tool = req["payload"]["tool_name"]
        if tool == data.get("tool_name"):
            yield event["event_id"], req, receipt, data, tool


def _artifact_receipts(state, scope, refs, events, tools, author_task=None):
    from .review_ledger import _matching_read
    from .supplied import receipt_digest
    by_ref = {}
    inputs = refs if author_task is None else author_task["input"].get("inputs", [])
    bound_reads = {e["event_id"]:e for e in events if e["type"] == "bound_input_receipt"}
    if bound_reads:
        for task in state["tasks"].values():
            if task["input"]["scope_id"] != scope:
                continue
            for ref in refs:
                if ref not in inputs:
                    continue
                obs = _matching_read(task, ref)
                if obs:
                    for eid in obs["evidence_event_ids"]:
                        event = bound_reads.get(eid)
                        if (event and event["task_id"] == task["input"]["task_id"]
                                and event["data"].get("receipt_sha256") == receipt_digest(obs)):
                            by_ref[(ref["artifact_id"], ref["version"])] = eid
    for event_id, req, receipt, data, tool in tools:
        if tool == "artifacts.export":
            if author_task is not None and req["task_id"] != author_task["input"]["task_id"]:
                continue
            for ref in data.get("artifact_refs", []):
                if ref in refs and ref["sha256"] in data.get("file_sha256", {}).values():
                    by_ref[(ref["artifact_id"],ref["version"])] = event_id
        elif tool == "files.read" and (ref := data.get("artifact_ref")) in refs and ref in inputs:
            if (req["payload"].get("arguments", {}).get("artifact_ref") == ref
                    and not data.get("truncated") and not receipt.get("truncated")
                    and isinstance(data.get("text"), str) and sha256(data["text"].encode()).hexdigest() == ref["sha256"]):
                by_ref[(ref["artifact_id"],ref["version"])] = event_id
    return by_ref


def reconcile(engine, task, reply):
    state, inp = engine.state, task["input"]
    if inp["assigned_agent"] != "coordinator" or not inp["scope_id"].startswith("group:"):
        return False
    author = inp["task_id"] != state["root_task_id"]
    parent = state["tasks"].get(inp.get("parent_task_id"), {})
    if author and not (inp.get("task_kind") == "work" and is_author(task.get("work_order"))
                       and parent.get("input", {}).get("scope_id") == inp["scope_id"]
                       and parent["input"]["assigned_agent"] == "coordinator"
                       and inp["task_id"] in parent.get("children", [])):
        return False
    pending = task.get("submission_evidence_repair")
    version = [task.get("requirement_version"), inp.get("acceptance", [])]
    if pending and pending["requirements"] != version:
        task.pop("submission_evidence_repair")
        pending = None
    if not pending and reply["kind"] != "submit":
        return False
    scope = inp["scope_id"]
    events = [event for event in state["events"] if event["scope_id"] == scope]
    visible = {event["event_id"] for event in events}
    if author:
        # Work orders can use their own receipts and observations deliberately passed
        # to them. Do not disclose or offer unrelated teammates' events as replacements.
        received = {eid for row in task["observations"] for eid in row.get("evidence_event_ids", [])}
        events = [e for e in events if e["task_id"] == inp["task_id"] or e["event_id"] in received]
    payload = reply["payload"]
    if pending:
        # Only the submitting Leader may correct its cover note/receipt list. A new human decision
        # invalidates this pin; no work order for another author is needed to fix an event ID.
        same_packet = (reply["kind"] == "submit" and all(payload.get(k) == v for k,v in pending["packet"].items()))
        ids = payload.get("evidence_event_ids", [])
        if (same_packet and set(ids) & set(pending["eligible_ids"])
                and set(ids) <= set(pending["eligible_ids"]) | set(pending["retained_ids"])
                and set(re.findall(r"\bevt-\d+\b", payload["summary"])) <= set(pending["eligible_ids"] + pending["retained_ids"]) and
                all(ref_id not in payload["summary"] for ref_id in pending["invalid_ids"])):
            del task["submission_evidence_repair"]
            engine._event("submission_evidence_corrected", inp["task_id"], scope, method="leader",
                          invalid_ids=pending["invalid_ids"], corrected_ids=ids)
            return False
        message = "Cannot ground the submission evidence for the unchanged delivery: " + ", ".join(pending["invalid_ids"])
        task["summary"] = message
        engine._finish(task, "BLOCKED", message)
        return True
    ids = payload.get("evidence_event_ids", [])
    note_ids = re.findall(r"\bevt-\d+\b", payload["summary"])
    invalid = list(dict.fromkeys(i for i in [*ids, *note_ids] if i not in visible))
    if not invalid:
        return False
    refs = payload["artifact_refs"]
    engine._check_refs(refs, scope)
    tools = list(_tools(state, scope, events))
    anchors = _artifact_receipts(state, scope, refs, events, tools, task if author else None)
    cited_in_note = any(re.search(r"(?<![\w-])" + re.escape(i) + r"(?![\w-])", payload["summary"]) for i in invalid)
    if refs and all((ref["artifact_id"],ref["version"]) in anchors for ref in refs) and not cited_in_note:
        # These IDs establish handoff of the returned bytes only. Review and source
        # acceptance remain independent, and factual citations in a document are untouched.
        corrected = list(dict.fromkeys([i for i in ids if i in visible] + list(anchors.values())))
        payload["evidence_event_ids"] = corrected
        engine._event("submission_evidence_corrected", inp["task_id"], scope, method="exact_file_receipts",
                      invalid_ids=invalid, corrected_ids=corrected, artifact_refs=refs)
        return False
    eligible = set(anchors.values())
    eligible.update(e["event_id"] for e in events if e["type"] in {"human_update_applied", "human_reply"})
    eligible.update(eid for eid,_,_,data,tool in tools if tool == "search.fetch" and data.get("body_fetched")
                    and isinstance(data.get("text"), str) and data["text"].strip())
    retained = [i for i in [*ids, *note_ids] if i in visible]
    task["submission_evidence_repair"] = {
        "packet":{k:v for k,v in payload.items() if k not in {"summary","evidence_event_ids"}},
        "requirements":version,"invalid_ids":invalid,"eligible_ids":sorted(eligible),"retained_ids":retained}
    ev = engine._event("submission_evidence_requested", inp["task_id"], scope, invalid_ids=invalid)
    tail = [e["event_id"] for e in events if e["event_id"] in eligible][-24:]
    engine._observation(task, ev, "error", "error", {"code":"CORRECT_SUBMISSION_EVIDENCE",
        "message":"Correct only the receipt IDs in your submission and any corresponding references in its cover "
                  "note. Keep the same files. Use visible events supporting the stated claims. If no evidence "
                  "exists, report the blocker. Do not delegate the correction.",
        "invalid_ids":invalid, "visible_receipts":tail, "candidate":payload}, [ev])
    task["status"] = "READY"
    return True
