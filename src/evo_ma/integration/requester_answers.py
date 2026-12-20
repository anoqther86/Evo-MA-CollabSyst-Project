"""Attribute decisions to the actual requester exchange for this assignment."""
import re


# Only affirmative clauses addressed to the team can identify delegated discretion.
# Preserve their actual scope; unmatched prose remains the requester's verbatim reply.
_DELEGATION = re.compile(
    r"^(?:please\s+)?(?:"
    r"you (?:have (?:full|complete) discretion|(?:can |may |should )?(?:choose|decide)\b)"
    r"|(?:i(?:'ll| will)? leave|i delegate) .{1,160} to (?:you|the team)\b"
    r"|(?:choose|decide|select|pick)\b.*\b(?:yourselves?|on your own|as you (?:wish|see fit))\b"
    r"|(?:use|exercise) (?:reasonable defaults|your (?:own |best )?(?:judg[e]?ment|discretion))\b"
    r"|(?:(?:it(?:'s| is)|that(?:'s| is)|the decision is) )?up to you\b|(?:your call|the choice is yours)[.!]?$"
    r"|(?:choose|decide|pick) for (?:me|us)\b"
    r"|go with (?:whatever|what) you (?:think|consider) (?:is )?best\b"
    r"|(?:do|use|pick|choose) (?:whatever|what) you (?:think|consider) (?:is )?best\b"
    r"|(?:whatever you (?:think|consider) (?:is )?best|as you see fit)[.!]?$"
    r"|(?:handle|arrange|manage) (?:it|that|this) (?:as you see fit|yourselves?)\b"
    r"|(?:i trust|we trust) your (?:best )?judg[e]?ment\b"
    r"|(?:make|take) the (?:remaining |other )?decisions? yourselves?\b"
    r"|(?:the team|the system) (?:can|may) (?:choose|decide)\b"
    r")", re.I)
_NO_GRANT = re.compile(r"\b(?:choose|pick|decide|select) (?:nothing|neither|no\b|not\b)"
                       r"|\b(?:until|before) (?:i|we) (?:approve|authorize|confirm)\b", re.I)
_CONDITION = re.compile(r"\b(?:but|except|provided|within|must|only|no more than|at most|without|"
                        r"as long as|on (?:the )?condition|subject to|unless|if)\b", re.I)
_DECLINED = re.compile(r"^(?:i(?:'d| would)? (?:prefer|rather) not (?:to )?(?:say|answer|share|specify)|"
                      r"i (?:decline to|won't|will not) (?:answer|share|specify))\b", re.I)
_NO_ANSWER = re.compile(
    r"^(?:(?:the|our) (?:requester|user|client|customer) (?:has not|had not|did not|never|hasn't|didn't) "
    r"(?:repl(?:y|ied)|respond(?:ed)?|answer(?:ed)?)(?: (?:to )?(?:the |our )?(?:follow-up |clarifying )?"
    r"(?:questions?|inquir(?:y|ies)))?|no (?:reply|response|answer) was received from the "
    r"(?:requester|user|client|customer))(?=[.!;]|,\s*(?:so|therefore|we|the following)\b|$)", re.I)


def decision_kind(text):
    clauses = [c.strip() for c in re.split(
        r"(?<=[.!?])\s+|[;\n]+|,\s*(?:but|and)\s+|\s+but\s+|(?:,\s*|\s+and\s+)(?=you (?:can|may|choose|decide)\b)",
        text, flags=re.I) if c.strip()]
    grants = [c for c in clauses if "?" not in c and not _NO_GRANT.search(c)
              and _DELEGATION.match(c.replace("’", "'"))]
    if grants:
        return "delegated_with_conditions" if len(grants) != len(clauses) or _CONDITION.search(text) else "delegated_choice"
    if _DECLINED.match(text.replace("’", "'")):
        return "declined_details"
    return "answered"


_DELEGATED = {"delegated_choice", "delegated_with_conditions"}


def question_history(state, scope):
    """Question IDs are per run. Historical answers come only from this task's recovery chain."""
    if scope != state["scenario"]["scope_id"] or state["scenario"].get("private_agent"):
        return []
    sheet = state.get("requirement_sheet") or {}
    found = {(row["run_id"], row["request_id"]):row for row in sheet.get("prior_clarifications", [])}
    for req in state.get("requests", {}).values():
        payload = req.get("payload", {})
        if (req.get("scope_id") != scope or req.get("type") != "human" or
                payload.get("question_type") != "clarification"):
            continue
        rid = req["request_id"]
        row = {"run_id":state["run_id"], "request_id":rid, "question":payload["question"],
               "status":req["status"]}
        reply = req.get("answer") or {}
        if req["status"] == "ANSWERED" and reply.get("answer"):
            row.update(answer=reply["answer"], reply_id=reply["reply_id"])
        found[(state["run_id"],rid)] = row
    return list(found.values())


def response_context(state, scope):
    """Separate receipt of an answer, its content and the team's authority to fill gaps."""
    from .requirement_sheet import for_scope, superseded_messages
    sheet = for_scope(state, scope)
    if not sheet:
        return {}
    obsolete = superseded_messages(sheet)
    exchanges = []
    history = question_history(state, scope)
    for previous in history:
        row = dict(previous)
        if row.get("reply_id") in obsolete:
            row["superseded"] = True
        answer = row.get("answer", "")
        if answer:
            row["kind"] = decision_kind(answer)
            # Always pair scoped authority with the whole answer, including exceptions.
            # A long answer remains in the requirement sheet and transcript without
            # injecting a second copy into every model call or truncating its conditions.
            if len(answer) > 1200:
                row["answer"] = "Read the complete reply in the active requirement sheet and conversation."
                row["long_reply"] = True
        else:
            row["kind"] = "no_confirmed_reply"
        if len(row["question"]) > 850:
            row["question"] = row["question"][:847] + "..."
        exchanges.append(row)
    # An initial commission or a spontaneous group update may grant discretion
    # even where no question was ever opened. Neither is a reply to a ticket.
    answered = {r.get("answer") for r in history}
    given = [{"requirement_id":r["id"]} for r in sheet["items"]
             if r["active"] and r["text"] not in answered and decision_kind(r["text"]) in _DELEGATED]
    if not exchanges and not given:
        return {}
    return {"clarifications":exchanges, "delegation_in_instructions":given}


GUIDANCE = ("Consult the requester response record for this assignment. An answered question counts as a "
            "response even when the requester leaves its choice to the team. Treat each delegation as limited "
            "to its stated subject and conditions. Use the active requirements for later corrections. Attribute "
            "team-selected defaults to the team; an unspecified preference is unknown. Continue on delegated "
            "choices without asking again. A pending question or declined detail grants no discretion by itself. "
            "Tool approval, external actions and signature still require their normal decisions.")


def contradicted_reply(text, exchanges):
    """A definite assertion of *no reply* can be checked without interpreting a substantive preference."""
    if not exchanges or not all(r.get("answer") and r["status"] == "ANSWERED" for r in exchanges):
        return None
    fenced = False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith(("\x60\x60\x60","~~~")):
            fenced = not fenced
            continue
        if fenced or line.startswith((">",'"',"“")):
            continue
        # Restrict the check to direct authorial prose. Conditional statements,
        # example scenarios and specific missing fields require human interpretation.
        claim = _NO_ANSWER.match(line.replace("’", "'"))
        if claim and not re.search(r"\b(?:at first|initially|later (?:replied|answered|responded)|"
                                   r"subsequently (?:replied|answered|responded))\b", line, re.I):
            if "answer" in claim.group().casefold() and any(r["kind"] == "declined_details" for r in exchanges):
                continue
            return claim.group()
    return None


def author_reply_gap(engine, task, refs):
    inp = task["input"]
    context = response_context(engine.state, inp["scope_id"])
    exchanges = context.get("clarifications", [])
    if not exchanges or any(row["status"] != "ANSWERED" or not row.get("answer") for row in exchanges):
        return None
    for ref in refs:
        record = engine.state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
        if (record.get("source_task_id") != inp["task_id"] or record.get("artifact_io") != "gateway"
                or not (record.get("filename") or "").lower().endswith((".md",".txt",".rst"))):
            continue
        name = record["filename"]
        text = engine.tools.inspect(ref, inp["scope_id"])[name]
        if claim := contradicted_reply(text, exchanges):
            reply = exchanges[-1]
            return (f'{name} v{ref["version"]} says "{claim}". The requester answered {reply["request_id"]}: '
                    f'{reply["answer"][:450]} Correct the account of the exchange in this file, preserve its '
                    'remaining content, and identify choices made by the team as assumptions.')
    return None
