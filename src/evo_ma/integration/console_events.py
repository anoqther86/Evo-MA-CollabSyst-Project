"""Present public team snapshots in the group console without replaying a work log."""
import re
from dataclasses import dataclass, field


_TERMINAL_ESCAPE = re.compile(r"\x1b(?:\][^\x07\x1b]*(?:\x07|\x1b\\|$)|\[[0-?]*[ -/]*[@-~]|.)")
_CREDENTIAL = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._~+/=-]+)", re.I)
_STAGES = {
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
    if "remaining_seconds" in state:
        fields.append(f"{_duration(state['remaining_seconds'])} remaining")
    if state.get("waiting_for") and not status.endswith("HUMAN"):
        fields.append(f"with {_member(state, state['waiting_for'])}")
    lines = [" · ".join(fields)]
    if access := web_access_summary(state):
        lines.append(access)
    return lines


def file_inventory(state, packet):
    """List actual returned versions separately from the leader's commissioned filenames."""
    delivery = packet.get("files", [])
    submitted = state.get("staged_files", [])
    exported = state.get("exported_files", [])
    lines = [f"{_task(state)} · {len(submitted)} submitted file version(s), "
             f"{len(exported)} exported draft version(s)."]
    selected = {(r["artifact_id"], r["version"]) for r in delivery}
    others = [r for r in submitted if (r["artifact_id"], r["version"]) not in selected]
    for label, refs in (("For sign-off" if packet.get("status") != "SIGNED" else "Signed", delivery),
                        ("Submitted", others), ("Exported draft", exported)):
        for number, ref in enumerate(refs, 1):
            prefix = f"{number}. " if refs is delivery else ""
            lines.append(f"  {label} · {prefix}{safe_line(ref['name'])} (v{ref['version']})")
    available = {r["name"] for r in [*delivery, *submitted, *exported]}
    for order in state.get("orders", []):
        pending = [safe_line(name) for name in order.get("outputs", []) if name not in available]
        if pending:
            lines.append(f"  Planned only · {_member(state, order['actor_id'])} · {', '.join(pending)}")
    if not (delivery or submitted or exported):
        lines.append("No file is available to open or download for this task yet.")
    elif delivery and (others or exported):
        lines.append(f"Use /staged {state['task_number']} to retrieve all available versions.")
    return lines


def debug_lines(state):
    """Explicit diagnostic view of public progress, without messages, code or prompts."""
    lines = status_lines(state)
    lines.append(f"Group {safe_line(state.get('session_id', ''))} · {state.get('api_calls', 0)} model calls")
    for order in state.get("orders", []):
        label = safe_line(order.get("activity") or order.get("goal") or order["id"])[:140]
        lines.append(f"{_member(state, order['actor_id'])} · {label} · {safe_line(order['status'])}")
    if state.get("error"):
        # Validation errors may include entire message bodies in the following lines.
        error = str(state["error"]).splitlines()[0].split("[input_value=", 1)[0]
        lines.append(f"Reason: {safe_line(error)[:300]}")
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


@dataclass
class GroupFeed:
    """One feed per room, shared by command results and periodic status polling."""
    seen: set = field(default_factory=set)
    cursor: tuple = (0, 0)
    last_run: str | None = None

    def observe(self, state, *, download=None):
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
                add((key, "saved", str(download)), f"Saved to {safe_line(download)}")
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
                    f"Saved to {safe_line(download)}")
        elif status == "REJECTED":
            add(status, f"{task} was declined.")
        elif status in {"TIMED_OUT", "BLOCKED"}:
            available = bool(state.get("staged_files") or state.get("exported_files"))
            tail = " Use /files to retrieve the available work." if available else " No files have been submitted."
            override = state.get("human_override_offer")
            if override:
                tail = " Use /accept to inspect and sign the submitted deliverables yourself."
            text = "reached its time limit." if status == "TIMED_OUT" else "stopped. Use /debug for the reason."
            ident = override["delivery_id"] if override else None
            add((status, str(state.get("error", "")), ident), f"{task} {text}{tail}")
            if override and download:
                add(("override-saved",ident,str(download)),f"Saved to {safe_line(download)}. Use /open to read the files.")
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
