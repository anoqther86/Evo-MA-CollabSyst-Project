"""Present public team snapshots in the group console without replaying a work log."""
import re
import os
from pathlib import Path
from dataclasses import dataclass, field
from urllib.parse import unquote

from .console_files import current_packet, verified_folder


_TERMINAL_ESCAPE = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\|$)|\[[0-?]*[ -/]*[@-~]|.)")
_CREDENTIAL = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._~+/=-]+)", re.I)
_STAGES = {
    "COMPOSING_FEEDBACK": "waiting for your feedback · work clock paused",
    "CREATED": "ready to start", "PLANNING": "planning", "WORKING": "in progress",
    "WAITING_HUMAN": "waiting for your answer", "AWAITING_HUMAN": "waiting for your sign-off",
    "SIGNED": "signed", "REJECTED": "declined", "CONTINUED_UNSIGNED": "closed without sign-off",
    "TIMED_OUT": "time limit reached", "BLOCKED": "work stopped",
}


def safe_line(value):
    """Model text, filenames and errors must not inject terminal controls or fake chat lines."""
    text = _TERMINAL_ESCAPE.sub("", str(value))
    text = "".join(c if c.isprintable() else " " for c in text)
    return _CREDENTIAL.sub("[redacted]", " ".join(text.split()))


class FolderLine(str):
    """Keep a host-selected directory separate from untrusted printable labels."""
    def __new__(cls, prefix, folder):
        line = super().__new__(cls, f"{prefix}{folder}")
        line.prefix = prefix
        line.folder = Path(folder)
        return line

    def terminal_text(self):
        uri = self.folder.absolute().as_uri()
        if os.name == "nt":
            # Older Windows Terminal releases decode UTF-8 percent escapes through
            # the active Windows codepage. Their file handler accepts Unicode IRIs.
            def readable(match):
                decoded = unquote(match[0])
                return decoded if decoded.isprintable() else match[0]
            uri = re.sub(r"(?:%[89A-F][0-9A-F])+", readable, uri)
        return safe_line(self.prefix) + (" " if self.prefix else "") + f"\033]8;;{uri}\033\\{safe_line(self.folder)}\033]8;;\033\\"


def _member(state, ident):
    if ident == "requester":
        return "you"
    for actor in state.get("actors", []):
        if actor["actor_id"] == ident:
            return safe_line(actor.get("name") or ident)
    return safe_line(ident or "Team")


def _task(state):
    number = state.get("task_number")
    total = state.get("task_count")
    if number is None:
        return "Group"
    return f"Task {number}/{total}" if total else f"Task {number}"


def _duration(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes}:{seconds:02}"


def _file_summary(refs, limit=5):
    names = [f"{safe_line(r['name'])} (v{r['version']})" for r in refs[:limit]]
    if len(refs) > limit:
        names.append(f"and {len(refs) - limit} more (/files)")
    return ", ".join(names)


def override_lines(state, packet):
    stage = packet.get("source_status",state["status"])
    lines = [f"Task {state['task_number']} · {_STAGES.get(stage,stage)}. Requester sign-off covers these versions:"]
    for ref in packet["files"]:
        owner = _member(state, ref.get("owner")) if ref.get("owner") else None
        by = f" · {owner}" if owner else ""
        lines.append(f"  {safe_line(ref['name'])} (v{ref['version']}){by}")
    if packet.get("missing"):
        lines.append("Missing from this delivery: " + ", ".join(safe_line(name) for name in packet["missing"]))
    for warning in packet.get("warnings", []):
        # Tool errors may include content hashes from internal version checks.
        text = re.sub(r"\b[0-9a-fA-F]{64}\b", "[version digest]", safe_line(warning))
        lines.append("Review note: " + text)
    if packet.get("late"):
        lines.append("The time limit expired. Your signature will be recorded after the deadline.")
    return lines


def web_access_summary(state):
    mode = state.get("source_mode")
    if mode == "web":
        if state.get("task_source_mode") == "local_only":
            return f"Web search is disabled for {_task(state)}. This group allows it on other tasks."
        return "Group web search is allowed when needed."
    if mode == "local_only":
        return "Group web search is disabled."
    return ""


def status_lines(state):
    """A point-in-time public status including both clocks and the current owner."""
    status = state["status"]
    fields = [f"{_task(state)} · {_STAGES.get(status, safe_line(status))}"]
    if status == "CREATED":
        count = state.get("task_count")
        if count:
            fields.append(f"{count} task{'s' if count != 1 else ''} queued")
    if "elapsed_seconds" in state:
        fields.append(f"{_duration(state['elapsed_seconds'])} elapsed")
    if "group_limit_seconds" in state:
        if state.get("run_id"):
            fields.append(f"{_duration(state['remaining_seconds'])} task remaining")
        fields.append(f"{_duration(state['group_remaining_seconds'])} of {_duration(state['group_limit_seconds'])} group time remaining")
    elif "remaining_seconds" in state:
        fields.append(f"{_duration(state['remaining_seconds'])} remaining")
    if state.get("waiting_for") and not status.endswith("HUMAN"):
        fields.append(f"with {_member(state, state['waiting_for'])}")
    lines = [" · ".join(fields)]
    if access := web_access_summary(state):
        lines.append(access)
    return lines


def inventory_rows(state, packet):
    """Choose customer versions from the active plan; older plans can reuse the same filename."""
    delivery = {r["name"]:r for r in packet.get("files", [])}
    orders = {name:o for o in state.get("orders", []) for name in o.get("outputs", [])}
    rows, displayed = [], set()
    for name in state.get("deliverables", list(delivery)):
        order = orders.get(name, {})
        label = "Signed" if packet.get("status") == "SIGNED" else "For sign-off"
        ref = delivery.get(name)
        if not ref:
            for label, field in (("Submitted", "files"), ("Exported draft", "exports"), ("Prior submission", "baseline")):
                ref = next((r for r in reversed(order.get(field, [])) if r["name"] == name), None)
                if ref:
                    break
        if ref:
            displayed.add((ref["artifact_id"], ref["version"]))
        rows.append((True, name, ref, label if ref else "Planned only", order.get("actor_id")))
    for label, field in (("Submitted", "staged_files"), ("Exported draft", "exported_files")):
        for ref in state.get(field, []):
            key = ref["artifact_id"], ref["version"]
            if key not in displayed:
                rows.append((False, ref["name"], ref, label, ref.get("owner")))
                displayed.add(key)
    known_names = {row[1] for row in rows}
    for name, order in orders.items():
        if name not in known_names:
            rows.append((False, name, None, "Planned only", order.get("actor_id")))
    return rows


def file_inventory(state, rows, folders):
    lines = [f"{_task(state)} · {len(state.get('staged_files', []))} submitted file version(s), "
             f"{len(state.get('exported_files', []))} exported draft version(s)."]
    section = None
    for number, ((customer, name, ref, label, actor), folder) in enumerate(zip(rows, folders), 1):
        if section != customer:
            lines.append("Required deliverables" if customer else "Other work and earlier versions")
            section = customer
        owner = _member(state, actor) if actor else ""
        title = f"{number}. {label} · "
        if not ref and owner:
            title += f"{owner} · "
        title += safe_line(name)
        if ref:
            title += f" (v{ref['version']})" + (f" · {owner}" if owner else "")
        if folder:
            lines.append(FolderLine(title + " · ", folder))
        else:
            lines.append(title + (" · awaiting local copy" if ref else " · no version or folder yet"))
    if not any(row[2] for row in rows):
        lines.append("No file is available to open or download for this task yet.")
    elif any(folders):
        lines.append("Ctrl+click a folder in Windows Terminal, or use /open NUMBER.")
    return lines


def debug_lines(state):
    """Explicit diagnostic view of public progress, without messages, code or prompts."""
    lines = status_lines(state)
    lines.append(f"Group {safe_line(state.get('session_id', ''))} · {state.get('api_calls', 0)} model calls")
    for order in state.get("orders", []):
        label = safe_line(order.get("activity") or order.get("goal") or order["id"])[:140]
        access = ""
        if state.get("source_mode") == "web" and state.get("task_source_mode") != "local_only" and "tools" in order:
            tools = order["tools"]
            actions = [label for tool, label in (("search.query", "search"), ("search.fetch", "open pages")) if tool in tools]
            access = " · web: " + (", ".join(actions) if actions else "no lookup on this order")
        lines.append(f"{_member(state, order['actor_id'])} · {label} · {safe_line(order['status'])}{access}")
    if state.get("error"):
        # Validation errors may include entire message bodies in the following lines.
        error = str(state["error"]).splitlines()[0].split("[input_value=", 1)[0]
        lines.append(f"Reason: {safe_line(error)[:300]}")
        blocker = state.get("internal_blocker") or {}
        if blocker:
            owner = _member(state, blocker.get("owner") or state.get("leader_id",""))
            lines.append(f"Responsible: {owner} · {safe_line(blocker.get('stage',''))}"
                         f" · {safe_line(blocker.get('order') or 'team')}")
            attempted = [e for e in state.get("events", []) if e.get("event") == "internal_recovery_scheduled"
                         and e.get("order") == blocker.get("order")]
            if attempted:
                lines.append("Last internal attempt: " + safe_line(attempted[-1].get("remedy",""))[:220])
            for label, field in (("Missing submission", "missing_submissions"), ("Awaiting review", "awaiting_review")):
                if names := blocker.get(field):
                    lines.append(f"{label}: " + ", ".join(safe_line(name) for name in names))
            if refs := blocker.get("available_versions"):
                lines.append("Retrievable: " + ", ".join(f"{safe_line(ref['name'])} v{ref['version']}" for ref in refs))
        if hint := plan_recovery_hint(state):
            lines.append(hint)
        last_action = next((e for e in reversed(state.get("events", []))
                            if e.get("event") in {"member_action", "workspace_file_unavailable",
                                                  "author_submitted", "leader_issued_plan", "leader_final_check"}), {})
        if last_action.get("event") == "workspace_file_unavailable":
            lines.append(f"File operation · {_member(state,last_action['actor'])} · {safe_line(last_action['order'])}"
                         f" · {safe_line(last_action['tool'])} · {safe_line(last_action['path'])}")
        elif (last_action.get("action") == "tool"
              and error == "No bounded regular file with this name exists in the actor workspace."):
            lines.append(f"Last tool call · {_member(state,last_action['actor'])} · {safe_line(last_action['order'])}."
                         " This older record did not save the tool or filename.")
        if error == "No bounded regular file with this name exists in the actor workspace." and last_action.get("action") == "tool":
            if state["status"] == "BLOCKED" and state.get("remaining_seconds", 0) > 0:
                lines.append("Use /resume to retry this work order within the time remaining.")
    return lines


def plan_recovery_hint(state):
    if state.get("status") != "BLOCKED" or state.get("remaining_seconds", 0) <= 0:
        return ""
    if state.get("plan_recovery") == "available":
        return "Use /resume to ask the leader to correct the work plan once within the remaining time."
    if state.get("plan_recovery") == "used":
        return "The leader has already retried the plan. Use /files for available work or /continue to move on unsigned."
    return ""


@dataclass
class GroupFeed:
    """One feed per room, shared by command results and periodic status polling."""
    seen: set = field(default_factory=set)
    cursor: tuple = (0, 0)
    last_run: str | None = None

    def observe(self, state, *, download=None, staged_folder=None):
        status = state.get("status")
        if status not in _STAGES:
            return []
        cursor = (state.get("task_number") or 0, len(state.get("events", [])))
        if cursor < self.cursor:
            return []
        run = state.get("run_id", state.get("session_id"))
        new_events = state.get("events", [])[self.cursor[1]:] if run == self.last_run else []
        first_view = self.last_run is None
        self.cursor = cursor
        self.last_run = run
        lines = []

        def add(key, text):
            if (run, key) not in self.seen:
                self.seen.add((run, key))
                lines.append(text)

        task = _task(state)
        plan_events = [e for e in state.get("events", []) if e.get("event") == "leader_issued_plan"]
        required = state.get("deliverables", [])
        if required:
            plan_key = ("plan", len(plan_events), tuple(required))
            if (run, plan_key) not in self.seen:
                add(plan_key, f"{task} · Leader's {'updated ' if len(plan_events)>1 else ''}delivery list")
                packet = current_packet(state)
                for customer, name, ref, label, actor in inventory_rows(state, packet):
                    if not customer:
                        continue
                    owner = f" · {_member(state, actor)}" if actor else ""
                    prefix = f"  {safe_line(name)}{owner} · "
                    if not ref:
                        lines.append(prefix + "planned · no version or folder yet")
                        continue
                    folder = verified_folder(ref, staged_folder, Path(download) if download and ref in packet.get("files", []) else None)
                    prefix += f"v{ref['version']} · {label} · "
                    lines.append(FolderLine(prefix, folder) if folder else prefix + "use /files to download")
        elif plan_events and status == "PLANNING":
            add(("replanning", len(plan_events)), f"{task} · The leader is revising the delivery list.")
        for event in new_events:
            if (event.get("event") == "requester_decision" and event.get("decision") in {"reject", "revise"}
                    and event.get("feedback")):
                add(("returned", event.get("delivery_id")), f"{task} returned to the team for revision.")
        if status == "CREATED":
            lead = _member(state, state.get("leader_id"))
            add("ready", f"Group ready. {lead} is the leader. Use /start for Task 1.")
        elif status in {"PLANNING", "WORKING"}:
            add("start", f"{task} is underway.")
        elif status == "WAITING_HUMAN":
            q = state["question"]
            actor = _member(state, q["actor"])
            key = ("question", q["request_id"])
            add(key, f"{actor}: {safe_line(q['text'])}")
            if q.get("explanation"):
                explanation = safe_line(q["explanation"])
                add((key, explanation), f"{actor}: {explanation}")
            if lines:
                lines.append("Use /answer TEXT or /explain TEXT.")
        elif status == "AWAITING_HUMAN":
            packet = state["delivery"]
            key = ("offer", packet["delivery_id"])
            add(key, f"{task} is ready for your review. {_file_summary(packet['files'])}")
            if download:
                add((key, "saved", str(download)), FolderLine("Saved to ", download))
                add((key, "action"), "Use /open to read the files, then /accept or /reject REASON.")
        elif status in {"SIGNED", "CONTINUED_UNSIGNED"}:
            signed = status == "SIGNED"
            text = "signed" if signed else "closed without sign-off"
            if (state.get("delivery") or {}).get("acceptance_mode") == "human_override" and signed:
                text = "signed by requester with the recorded review limitations"
            next_task = state.get("task_count") and state["task_number"] < state["task_count"]
            next_step = " Use /start for the next task." if next_task else ""
            add(status, f"{task} {text}.{next_step}")
            if signed and download and state.get("delivery"):
                packet = state["delivery"]
                add((("offer", packet["delivery_id"]), "saved", str(download)),
                    FolderLine("Saved to ", download))
        elif status == "REJECTED":
            add(status, f"{task} was declined.")
        elif status in {"TIMED_OUT", "BLOCKED"}:
            available = bool(state.get("staged_files") or state.get("exported_files"))
            tail = " Use /files to retrieve the available work." if available else " No files have been submitted."
            override = state.get("human_override_offer")
            if override:
                tail = " Use /accept to inspect and sign the submitted deliverables yourself."
            text = "reached its time limit." if status == "TIMED_OUT" else "stopped. Use /debug for the reason."
            hint = plan_recovery_hint(state)
            if hint:
                text = "stopped before dispatching the plan. " + hint
            ident = override["delivery_id"] if override else None
            add((status, str(state.get("error", "")), ident, hint), f"{task} {text}{tail}")
            if override and download:
                add(("override-saved",ident,str(download)),FolderLine("Saved to ", download))
        chat = state.get("chat", [])
        for idx, turn in enumerate(chat):
            chat_key = ("chat", state.get("session_id"), turn.get("run_id"), turn["id"])
            if chat_key in self.seen:
                continue
            self.seen.add(chat_key)
            if first_view and idx < len(chat) - 5:
                continue
            lines.append(f"You: {safe_line(turn['question'])}")
            lines.append(f"{_member(state, turn['actor_id'])}: {safe_line(turn['answer'])}")
        return lines
