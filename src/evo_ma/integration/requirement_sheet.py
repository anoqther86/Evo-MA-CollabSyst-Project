"""The requester's current assignment, shared only within its original group."""
from copy import deepcopy
import re


def new_sheet(goal, acceptance):
    sheet = {"version": 1, "posted_goal": goal, "items": [], "changes": []}
    # Keep a stable selector for each original sentence and explicitly supplied criterion.
    for line in re.split(r"\n+|(?<=[.!?])\s+(?=[A-Z])", goal.strip()):
        if line.strip():
            _append(sheet, line.strip(), "goal")
    for text in acceptance:
        if text and not any(item["text"] == text for item in sheet["items"]):
            _append(sheet, text, "criterion")
    return sheet


def _append(sheet, text, source):
    item = {"id": f"R{len(sheet['items']) + 1}", "text": text, "source": source, "active": True}
    sheet["items"].append(item)
    return item


def current(sheet):
    return {"version": sheet["version"], "items": [dict(row) for row in sheet["items"] if row["active"]]}


def superseded_messages(sheet):
    """A transcript entry is superseded only when all of its positive requirements changed later."""
    stale, seen = set(), set()
    for change in reversed(sheet["changes"]):
        positive = {op["id"] for op in change["operations"] if op["operation"] != "remove"}
        if positive and positive <= seen:
            stale.add(change["message_id"])
        seen.update(op["id"] for op in change["operations"])
    return stale


def _normal(text):
    return " ".join(text.strip().strip(" '\"“”‘’").rstrip(".!?").casefold().split())


def _selection(sheet, selector):
    key = _normal(selector)
    rows = [r for r in sheet["items"] if r["active"] and key in {_normal(r["text"]), r["id"].lower()}]
    return rows[0] if len(rows) == 1 else None


def _object_name(text):
    return re.sub(r"^(?:a|an|the)\s+", "", _normal(text))


def _named_changes(sheet, selector, replacement):
    """Resolve a named deliverable or a member of a coordinated list, without fuzzy deletion."""
    name = _object_name(selector)
    candidates = []
    for row in sheet["items"]:
        if not row["active"]:
            continue
        entry = re.fullmatch(r"((?:please\s+)?(?:include|provide|deliver|prepare|create|write|produce|add|show|supply|use)\s+)(.+?)([.!?]?)",
                             row["text"], flags=re.I)
        if not entry:
            continue
        parts = re.split(r",\s*(?:and\s+)?|\s+and\s+(?=(?:an?|the)\s+)", entry[2])
        matches = [i for i, part in enumerate(parts) if _object_name(part) == name]
        if len(matches) != 1:
            continue
        index = matches[0]
        if replacement is None:
            del parts[index]
        else:
            parts[index] = replacement.strip().rstrip(".!?")
        value = ""
        if parts:
            phrase = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
            value = entry[1] + phrase + entry[3]
        candidates.append(("replace" if value else "remove", row, value))
    return candidates


def edit(sheet, message_id, content):
    """Apply exact English edits. Ambiguous product instructions remain intact for the leader."""
    if any(e["message_id"] == message_id for e in sheet["changes"]):
        return False
    text = content.strip()
    if not text:
        return False
    operations = []
    ambiguity = None
    for line in text.splitlines():
        clause = re.sub(r"^(?:(?:[-*]\s+|\d+[.)]\s+|actually[, ]+|please[, ]+))+", "", line.strip(), flags=re.I)
        replace = re.fullmatch(r"(?:replace|change|update|amend)\s+(?:requirement\s+)?(.+?)\s+(?:with|to)\s+(.+)", clause, re.I)
        remove = re.fullmatch(r"(?:remove|drop|delete|withdraw|omit|exclude|leave out|skip|no longer require|(?:do not|don't) include)\s+(?:requirement\s+)?(.+)", clause, re.I)
        add = re.fullmatch(r"add requirement\s*[: ]\s*(.+)", clause, re.I)
        match = replace or remove
        row = _selection(sheet, match[1]) if match else None
        if row:
            operations.append(("replace" if replace else "remove", row, replace[2].strip() if replace else ""))
        elif match and (candidates := _named_changes(sheet, match[1], replace[2] if replace else None)):
            if len(candidates) == 1:
                operations.append(candidates[0])
            else:
                ambiguity = {"request": line, "candidates": [
                    {"id": r["id"], "command": f"Replace {r['id']} with {value}" if op == "replace" else f"Remove {r['id']}"}
                    for op, r, value in candidates]}
        elif add:
            operations.append(("add", None, add[1].strip()))
        else:
            operations.append(("add", None, line.strip()))
    # Preserve multiline prose as one instruction so a list of customer facts stays in context.
    if operations and all(op == "add" for op, _, _ in operations) and len(operations) > 1:
        operations = [("add", None, text)]
    changes = []
    for op, row, value in operations:
        if op == "add":
            if not value or _selection(sheet, value):
                continue
            row = _append(sheet, value, "confirmed")
        elif op == "remove":
            row["active"] = False
        elif row["text"] == value:
            continue
        change = {"operation": op, "id": row["id"]}
        if op != "add":
            change["before"] = row["text"]
        if op != "remove":
            row["text"] = value
            change["after"] = value
        changes.append(change)
    if ambiguity:
        sheet["pending_change"] = ambiguity
    if not changes and not ambiguity:
        return False
    sheet["version"] += 1
    sheet["changes"].append({"message_id": message_id, "version": sheet["version"], "instruction": text,
                             "operations": changes})
    return True


def for_scope(state, scope):
    if scope == state["scenario"]["scope_id"] and not state["scenario"].get("private_agent"):
        return state.get("requirement_sheet")
    return None


def active_goal(sheet):
    goal_ids = {r["id"] for r in sheet["items"] if r["source"] == "goal"}
    if not any(op["id"] in goal_ids for e in sheet["changes"] for op in e["operations"]):
        return sheet["posted_goal"]
    return " ".join(r["text"] for r in sheet["items"] if r["active"] and r["source"] == "goal") or (
        "Complete the current requester requirements.")


def original_goal(state):
    root = state["tasks"][state["root_task_id"]]["input"]
    sheet = for_scope(state, root["scope_id"])
    if sheet:
        if root["goal"] != active_goal(sheet):
            raise ValueError("Stored assignment goal differs from the confirmed requirement sheet.")
        return sheet["posted_goal"]
    return root["goal"]


def criteria(sheet, local, *, root=False):
    if not sheet:
        return list(local)
    obsolete = {_normal(op["before"]) for e in sheet["changes"] for op in e["operations"] if "before" in op}
    obsolete.update(_normal(e["instruction"]) for e in sheet["changes"] if e.get("instruction")
                    and any(op["operation"] != "add" for op in e["operations"]))
    rows = [r for r in sheet["items"] if r["active"]]
    amended = {op["id"] for e in sheet["changes"] for op in e["operations"] if op["operation"] == "replace"}
    effective = [r["text"] for r in rows if r["source"] == "confirmed" or r["id"] in amended
                 or (root and r["source"] == "criterion")]
    return list(dict.fromkeys([*(x for x in local if _normal(x) not in obsolete), *effective]))


def requester_messages(state, scope):
    messages = [m for m in state["messages"] if m["scope_id"] == scope and m["sender"] == "human"
                and not m["message_id"].startswith("history-")]
    sheet = for_scope(state, scope)
    if not sheet or not messages:
        return messages
    stale = superseded_messages(sheet)
    # Keep the posted text in the audit. The final checks use the active assignment and actual answers.
    effective = [dict(messages[0], content=active_goal(sheet))]
    answers = {r["answer"]["reply_id"]: r for r in state["requests"].values()
               if r.get("answer") and r["scope_id"] == scope and r["answer"].get("answer")}
    for m in messages[1:]:
        if m["message_id"] in stale:
            continue
        if request := answers.get(m["message_id"]):
            content = request.get("effective_requirement_text", request["answer"]["answer"])
            if content:
                effective.append(dict(m, content=content))
        else:
            effective.append(m)
    return effective


def denied_tools(sheet):
    denied = set()
    if not sheet:
        return denied
    for row in sheet["items"]:
        if not row["active"]:
            continue
        for s in re.split(r"[;\n]|(?<=[.!?])\s+", row["text"]):
            if re.search(r"\b(?:do not|don't|never|no|without)\s+(?:use\s+|perform\s+|conduct\s+)?(?:web search|internet search|browse the web|search the web)\b|\buse only (?:the )?(?:provided|supplied|given) (?:sources|materials)\b", s, re.I):
                denied.update({"search.query", "search.fetch"})
            command = re.fullmatch(r"(?:please\s+)?(?:disable|revoke|do not use|never use)\s+(?:the tool\s+)?([a-z]+\.[a-z]+)[.! ]*", s.strip(), re.I)
            if command:
                denied.add(command[1].lower())
    return denied


def refresh_task(dispatcher, task, *, amendment=None):
    state = dispatcher.state
    inp = task["input"]
    sheet = for_scope(state, inp["scope_id"])
    if not sheet:
        return
    root = not state.get("root_task_id") or state["root_task_id"] == inp["task_id"]
    if root:
        inp["goal"] = active_goal(sheet)
    if "supplied_assignment" in task:
        task["supplied_assignment"] = active_goal(sheet)
    inp["acceptance"] = criteria(sheet, inp["acceptance"], root=root)
    task["requirement_version"] = sheet["version"]
    order = task.get("work_order")
    if order and order["extra_tools"]:
        restricted = denied_tools(sheet)
        order["extra_tools"] = [tool for tool in order["extra_tools"] if tool not in restricted]
    if amendment and not root and not task.get("review_of"):
        for op in amendment["operations"]:
            old = op.get("before")
            if not old:
                continue
            previous = old.strip().rstrip(".!?")
            if not previous or not re.search(re.escape(previous), inp["goal"], re.I):
                continue
            if op["operation"] == "replace":
                inp["goal"] = re.sub(re.escape(previous), lambda _: op["after"].rstrip(".!?"), inp["goal"], flags=re.I)
            elif op["operation"] == "remove":
                request = state["requests"].get(task.get("pending_request_id"))
                if request and request["status"] == "PENDING":
                    request["status"] = "CANCELLED"
                    task["pending_request_id"] = None
                dispatcher._finish(task, "BLOCKED", "The requester withdrew part of this work order. Replan from the current requirements.")
                break


def proposal_for_question(sheet, proposal):
    if not sheet or not isinstance(proposal, dict) or proposal.get("version") != sheet["version"]:
        raise ValueError("Requirement change proposal must name the current requirement sheet version.")
    operation = proposal.get("operation")
    target = _selection(sheet, str(proposal.get("id", "")))
    text = proposal.get("text")
    if operation not in {"add", "replace", "remove"} or operation != "add" and not target:
        raise ValueError("Requirement change proposal needs an active requirement ID and valid operation.")
    if operation != "remove" and (not isinstance(text, str) or not text.strip() or len(text) > 8192):
        raise ValueError("State the exact requirement to confirm.")
    if operation == "add":
        command, summary = "Add requirement: " + text, f'Add “{text}”'
    elif operation == "remove":
        command, summary = "Remove " + target["id"], f'Remove {target["id"]} “{target["text"]}”'
    else:
        command = f'Replace {target["id"]} with {text}'
        summary = f'Replace {target["id"]} “{target["text"]}” with “{text}”'
    return {"version": sheet["version"], "command": command, "summary": summary}


def collecting_information(question, proposal):
    """A list of unanswered fields is a question, not a proposed addition to the scope."""
    if not isinstance(proposal, dict) or proposal.get("operation") != "add":
        return False
    text = proposal.get("text")
    if not isinstance(text, str) or not re.search(r"\b(?:what|which|when|where|who|how)\b", question, re.I):
        return False
    if re.search(r"\b(?:should (?:we|I)|would you like|may (?:we|I)|approve|authorize)\b", question, re.I):
        return False  # Retain the exact bound confirmation when the requester is authorizing a change.
    # Match the *kind* of proposed requirement, independently of the information being collected.
    # A proposal naming a deliverable, deadline, selected preference or external action stays substantive.
    subject = (r"(?:(?:the |your )?(?:user|customer|client|requester)(?:'s)?\s+|your |the )?"
               r"(?:preferences?|details?|inputs?|information|requirements?|answers?|choices?)")
    placeholder = re.fullmatch(subject + r"\s+(?:(?:still |are |is |remain )*(?:to be |awaiting |pending ))"
                               r"(?:confirmed|collected|clarified|specified|confirmation|clarification)"
                               r"(?:\s*:\s*([^.!?;\n]+))?[.!?]?", text.strip(), re.I)
    if not placeholder:
        return False
    labels = placeholder[1]
    return not labels or not re.search(r"[=\d“”\"]|\b(?:must|shall|will|should|before|after|exactly|only|at least|at most)\b",
                                       labels, re.I)


def confirmed_content(sheet, request, answer):
    ambiguous = request.get("choose_requirement")
    if ambiguous and sheet and ambiguous == sheet.get("pending_change"):
        choice = next((row for row in ambiguous["candidates"] if row["id"].casefold() == _normal(answer)), None)
        if choice:
            sheet.pop("pending_change")
            return choice["command"]
        if _normal(answer) in {"cancel", "keep the current requirements"}:
            sheet.pop("pending_change")
            return None
    proposal = request.get("requirement_proposal")
    if not proposal:
        return answer
    if _normal(answer) in {"yes", "confirm", "confirmed", "approve", "approved", "yes, apply it", "yes please"}:
        return proposal["command"] if sheet and proposal["version"] == sheet["version"] else None
    if _normal(answer) in {"no", "decline", "declined", "reject", "rejected", "keep the current requirements"}:
        return None
    return answer


def initialize(dispatcher, scope, goal, acceptance):
    state = dispatcher.state
    if state["scenario"].get("private_agent") or scope != state["scenario"]["scope_id"]:
        return None
    if "requirement_sheet" in state:
        return state["requirement_sheet"]
    opts = state["team_options"]
    chain = opts.get("retry_candidate_runs") or []
    if chain:
        prior = dispatcher.store.load(chain[0])
        original = prior["tasks"][prior["root_task_id"]]["input"]
        if original["scope_id"] == scope and original_goal(prior) == goal and prior.get("requirement_sheet"):
            sheet = deepcopy(prior["requirement_sheet"])
            from .requester_answers import question_history
            if exchanges := question_history(prior, scope):
                sheet["prior_clarifications"] = exchanges
            active = {r["text"] for r in sheet["items"] if r["active"]}
            for i, value in enumerate(acceptance):
                if value not in active:
                    edit(sheet, f"{state['run_id']}-criterion-{i}", value)
            state["requirement_sheet"] = sheet
            return sheet
    state["requirement_sheet"] = new_sheet(goal, acceptance)
    return state["requirement_sheet"]
