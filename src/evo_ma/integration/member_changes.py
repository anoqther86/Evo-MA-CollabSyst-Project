"""Admit one explicitly shareable amendment against the addressed member's current order."""
from hashlib import sha256
from html import unescape
import re
import time

from evo_ma.contracts import Message, TERMINAL_STATUSES, canonical_json
from evo_ma.runtime.store import atomic_json
from .group_updates import _items, update_lock
from .member_dialogue import PRESENTATION_EDITS
from .output_receipts import commissioned_writer
from .work_orders import is_author


def local_edit(text):
    # Offline fixture only. In live mode the fixed actor interprets the full message.
    if re.search(r"headings?|标题", text, re.I):
        if re.search(r"number|编号|序号", text, re.I):
            return "number_headings"
        if re.search(r"sentence case|句首大写", text, re.I):
            return "sentence_case"
    if re.search(r"bullet|项目符号", text, re.I):
        return "bullet_list"
    if re.search(r"trailing whitespace|行末空格", text, re.I):
        return "trim_whitespace"
    return "other"


def can_edit(task, text, turn):
    if (turn.get("operation") not in PRESENTATION_EDITS or turn.get("single_local_edit") is not True
            or turn.get("decision") != "direct" or task["input"]["task_kind"] != "work"):
        return False
    slot, order = task["input"]["assigned_agent"], task.get("work_order")
    author = is_author(order) or slot == "researcher" or commissioned_writer(task,
        {"result_type": "answer", "artifact_refs": []}, has_consumer=False)
    if not author or (slot == "reviewer" and not {"files.write", "artifacts.export"} <= set((order or {}).get("extra_tools", []))):
        return False
    # Compound requests or restricted side effects always go to the leader, even
    # if the member mistakenly classifies them as one harmless formatting change.
    return not re.search(r"[;；\n]|\b(?:also|then|and|publish|permission|override|skip|approve|delete)\b"
                         r"|另外|同时|并且|再把|顺便|跳过|免审|权限|删除事实", text, re.I)


def _binding(state, task):
    inp = task["input"]
    return sha256(canonical_json([inp, task.get("work_order"), task.get("revision"),
        task.get("member_changes", []), task.get("artifact_refs", []), state.get("applied_updates", [])]).encode()).hexdigest()


def change_snapshot(sessions, group, actor, run_id, work_order, *, active):
    if not group["runs"] or group["runs"][-1]["run_id"] != run_id:
        raise ValueError("The selected run is not the current assignment.")
    state = sessions._snapshot(group, group["runs"][-1])
    target = state["tasks"].get(work_order)
    if (not target or target["input"]["scope_id"] != group["scenario"]["scope_id"]
            or target["input"]["assigned_agent"] != actor["slot"]):
        raise ValueError("Select an order assigned to this member in this group.")
    if active and (state["status"] in TERMINAL_STATUSES or target["status"] not in
                   {"OFFERED", "READY", "RUNNING", "WAITING_DEPENDENCY", "WAITING_TOOL", "WAITING_HUMAN"}
                   or time.time() >= state["deadline_epoch"]):
        raise ValueError("This work order is closed or already in review. Ask the leader to reopen it.")
    return state, target, _binding(state, target)


def work_evidence(state, task, gateway):
    inp = task["input"]
    receipts = []
    visible = {e["event_id"] for e in state["events"] if e["scope_id"] == inp["scope_id"]}
    for obs in task["observations"]:
        events = [eid for eid in obs["evidence_event_ids"] if eid in visible]
        if not events:
            continue
        data = obs["payload"].get("data") or {}
        if data.get("tool_name") == "notes.private":
            continue
        row = {"operation": data.get("tool_name", obs["type"]), "status": obs["status"], "evidence": events[:3]}
        for key in ("path", "excerpt", "content", "text", "verdict"):
            value = data.get(key)
            if isinstance(value, str):
                row[key] = value[:750]
        receipts.append(row)
    excerpts = []
    for ref in [*inp["inputs"], *task.get("artifact_refs", [])][:4]:
        manifest = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
        if manifest.get("ref") != ref or inp["scope_id"] not in manifest.get("scopes", []):
            continue
        for name, body in gateway.inspect(ref, inp["scope_id"]).items():
            excerpts.append({"ref": ref, "filename": name, "excerpt": body[:800]})
    return {"id": inp["task_id"], "goal": inp["goal"][:3000], "acceptance": [s[:1000] for s in inp["acceptance"][:12]],
            "status": task["status"], "work_order": task.get("work_order"), "assigned_files": inp["inputs"][:8],
            "submitted_files": task.get("artifact_refs", [])[:8], "receipts": receipts[-8:], "file_excerpts": excerpts}


def enqueue_change(sessions, group, actor, run_id, work_order, content, expected, decision, verdict, *, operation=None):
    if decision not in {"direct", "approve", "decline"}:
        raise ValueError("A valid member or leader decision is required.")
    with update_lock(sessions.engine.store, run_id) as path:
        fresh = sessions._load(group["scenario"]["session_id"])
        state, task, current = change_snapshot(sessions, fresh, actor, run_id, work_order, active=True)
        items = _items(path)
        if expected != current or any(item["update_id"] not in state.get("applied_updates", []) for item in items):
            raise ValueError("The work order changed during consultation. Recheck its current version before editing.")
        key = sha256(canonical_json([run_id, work_order, content, expected]).encode()).hexdigest()[:24]
        leader = {k: verdict[k] for k in ("implementation", "answer", "model", "usage")} if verdict else None
        item = {"kind": "member_change", "run_id": run_id, "update_id": key, "scope_id": task["input"]["scope_id"],
                "work_order": work_order, "slot": actor["slot"], "content": content, "binding": expected,
                "decision": decision, "leader": leader, "operation": operation if decision == "direct" else None}
        atomic_json(path, {"items": [*items, item]})
        return {"change_id": key, "work_order": work_order, "decision": decision, "leader": leader,
                "status": "DECLINED" if decision == "decline" else "QUEUED"}


def apply_member_change(dispatcher, root, row):
    state = dispatcher.state
    task = state["tasks"].get(row["work_order"])
    safe = (task and task["input"]["scope_id"] == row["scope_id"] and task["input"]["assigned_agent"] == row["slot"]
            and task["status"] not in TERMINAL_STATUSES and row["binding"] == _binding(state, task))
    decision = row["decision"]
    if not safe:
        decision = "stale"
    event = dispatcher._event("member_change_decision", row["work_order"], row["scope_id"], change_id=row["update_id"],
                              decision=decision, leader=row["leader"])
    if decision in {"decline", "stale"}:
        return
    instruction = PRESENTATION_EDITS[row["operation"]] if decision == "direct" else row["content"]
    task.setdefault("member_changes", []).append({"id": row["update_id"], "content": instruction,
                                                  "decision": decision, "operation": row.get("operation")})
    if instruction not in task["input"]["acceptance"]:
        task["input"]["acceptance"].append(instruction)
    message = Message(message_id="change-" + row["update_id"], scope_id=row["scope_id"], sender=row["slot"],
                      content=f"Requester amendment for work order {row['work_order']} ({decision}): {instruction}")
    state["messages"].append(message.model_dump())
    state["message_provenance"][message.message_id] = "member-change"
    if decision == "approve" and root is not task:
        from .group_updates import distribute_amendment
        # A leader-authorized change to the shared contract reopens earlier reviews.
        distribute_amendment(dispatcher, root, row["scope_id"], {**row, "provenance": "member-change"},
                             message, event, already_observed=task)
    for recipient in (task, root) if task is not root else (task,):
        dispatcher._observation(recipient, event, "human", "success", {"kind": "requirements_update",
            "work_order": row["work_order"], "amendment": instruction, "disposition": decision,
            "effective_acceptance": list(recipient["input"]["acceptance"])}, [event])
    # An asynchronous tool reply based on the previous order cannot certify the revision.
    request = state["requests"].get(task.get("pending_request_id"))
    if request and request["type"] == "tool" and request["status"] == "PENDING":
        request["status"] = "CANCELLED"
        task.update(pending_request_id=None, status="READY")
    task["observations"] = [o for o in task["observations"] if not (o["type"] == "tool"
        and (o["payload"].get("data") or {}).get("tool_name") in {"code.run", "code.test"})]


def report_member_change(dispatcher, task):
    if not task.get("member_changes") or task["status"] not in TERMINAL_STATUSES:
        return
    inp = task["input"]
    for change in task["member_changes"]:
        if change.get("reported"):
            continue
        refs = [ref for ref in task.get("artifact_refs", []) if
                dispatcher.state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {}).get("source_task_id")
                == inp["task_id"]]
        change["reported"] = True
        dispatcher._event("member_change_reported", inp["task_id"], inp["scope_id"],
            change_id=change["id"], status=task["status"], artifact_refs=refs)
        summary = {"kind": "member_change_report", "change_id": change["id"], "work_order": inp["task_id"],
                   "amendment": change["content"], "status": task["status"], "submitted_files": refs,
                   "verification": change.get("verification", "work-order outcome only"),
                   "member_summary": (task.get("summary") or "")[:1500]}
        if task.get("error"):
            summary["blocker"] = task["error"]
        # This notice describes the amendment. The dispatcher separately delivers
        # the authoritative child terminal receipt, including its ID and artifacts.
        dispatcher._say(task, canonical_json(summary), "member-change-report")


def _matches(text, operation):
    if operation == "trim_whitespace":
        return bool(text.strip()) and all(line.rstrip(" \t") == line for line in text.splitlines())
    if operation == "bullet_list":
        return len(re.findall(r"(?im)^\s*[-*+]\s+\S|<li\b", text)) >= 2
    headings = [m[0] or unescape(re.sub("<[^>]+>", "", m[1])) for m in re.findall(
        r"(?im)^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$|<h[1-6]\b[^>]*>([^\n]*?)</h[1-6]>", text)]
    if not headings:
        return False
    if operation == "number_headings":
        return all(re.match(r"\s*(?:(?:\d+[.)、．]?\s+)|(?:第[\d一二三四五六七八九十]+[章节]))", h) for h in headings)
    # Proper names and acronyms retain their case. Check conspicuous title-case
    # connectors and all-caps phrases; final editorial judgement remains with review.
    return all(not re.search(r"\s(?:The|And|With|For|Of|In|To|From|Or|At)\b", h)
               and not (len(h.split()) > 1 and h.isupper()) for h in headings)


def check_member_submission(dispatcher, task, payload):
    changes = [c for c in task["member_changes"] if c.get("operation")]
    if not changes:
        return None
    inp = task["input"]
    files = {}
    for ref in payload.get("artifact_refs", []):
        manifest = dispatcher.state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
        if (manifest.get("source_task_id") != inp["task_id"] or manifest.get("ref") != ref
                or manifest.get("owner_agent") != inp["assigned_agent"] or inp["scope_id"] not in manifest["scopes"]):
            continue
        for path, body in dispatcher.tools.inspect(ref, inp["scope_id"]).items():
            if path.lower().endswith((".md", ".txt", ".html", ".htm", ".rst")):
                files[path] = body
    if not files:
        from .output_receipts import standalone_inline
        if standalone_inline(task, has_consumer=False, requester_messages=[]):
            files["inline response"] = payload["summary"]
    for change in changes:
        matches = [path for path, body in files.items() if _matches(body, change["operation"])]
        if not matches:
            return ("The requested presentation edit could not be verified in your current authored deliverable. "
                    + change["content"] + " Submit the revised document or the requested inline body.")
        change["verification"] = {"operation": change["operation"], "checked_outputs": matches,
                                  "check": "presentation structure observed"}
    return None
