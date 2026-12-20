"""Resolve file publication instructions in requester order. Internal use and public delivery are independent."""
import re


_PUBLISH = r"(?:ship|deliver|supply|provide|return|release|publish|include|bundle|attach|send|distribute|package|share|hand\s+over|pass\s+along|hand\s+out)"
_WITHHOLD = r"(?:omit|exclude|withhold|leave\s+out|hold\s+back)"
_DEPENDENCY = r"(?:dependenc(?:y|ies)|(?:(?:necessary|required|runtime|operational|changed|modified|updated)\s+)+(?:components?|modules?|assets?|libraries|files?)|(?:files?|assets?)\s+(?:needed|required)\s+to\s+(?:use|run|operate|open|render))"
_FILE = re.compile(r"(?<![\w./-])[\w-]+(?:\.[\w-]+)*\.[A-Za-z][\w-]*(?![\w/-])")
_OBJECT = re.compile(r"\b(?:also|the|a|an|both|and|plus|only|solely|exclusively|repaired|revised|updated|"
                     r"corrected|latest|current|final|new|changed|files?|documents?|copy|of|me|us)\b", re.I)
_PRIVATE = r"(?:internal(?:[- ]only)?|private|confidential|staff[- ]only|for\s+(?:staff|internal|reference)\s+(?:use\s+)?only)"
_NEG = re.compile(r"\b(?:not|never|without|except|excluding)\b", re.I)
_SEPARATOR = re.compile(r"(?<=[.!?])\s+|[;\n]+|\s*\bbut\b\s*|,?\s+and\s+(?=(?:please\s+|also\s+|do\s+not\s+|don't\s+)?(?:"
                        + _PUBLISH + "|" + _WITHHOLD + r"|keep|leave|remove)\b)", re.I)


def _object(prefix):
    return not re.search(r"\w", _OBJECT.sub("", _FILE.sub("", prefix)))


def resolve(name, sources, *, runtime_dependency=False):
    """Return the last applicable decision plus its original evidence for one file."""
    filename = re.compile(r"(?<![\w./-])"+re.escape(name)+r"(?![\w/-]|\.\w)", re.I)
    for origin, message in reversed(tuple(sources.items())):
        selected = re.match(r"Requester selected (\S+) v\d+ by [^:]+ as the base version:\s*(.*)", message, re.S)
        if selected:
            message = re.sub(r"\b(?:it|this file|that file|this edition)\b",selected[1],selected[2],flags=re.I)
        for raw in reversed(_SEPARATOR.split(message)):
            line = raw.casefold().replace("’", "'").replace("n't", " not").replace("read-only", "read only")
            line = re.sub(r"\b(?:do not forget|remember) to\s+", "", line)
            mention = filename.search(line)
            command = re.search(r"\b("+_PUBLISH+"|"+_WITHHOLD+r")\b",line)
            decision = None
            if mention:
                left, right = line[:mention.start()], line[mention.end():]
                if (re.search(r"\b(?:leave|keep)\s+(?:the\s+)?$",left) and re.match(r"\s+(?:out|off)\b",right)
                        or re.match(r"\s+(?:(?:is|remains?|stays?)\s+|as\s+(?:(?:an?|the|your|our)\s+)?)?"+_PRIVATE+r"\b",right)
                        or re.search(r"\b"+_PRIVATE+r"\s+(?:(?:file|reference|register|record)\s+)?$",left)
                        or re.search(r"\bremove\s+(?:the\s+)?$",left) and re.match(r"\s+from\s+(?:the\s+)?(?:package|delivery|bundle|handoff|attachments?)\b",right)):
                    decision = False
                elif command and command.end() <= mention.start() and _object(line[command.end():mention.start()]):
                    # A named file used inside a publication is an input, not a requested attachment.
                    if not (command[0] in {"include","attach"} and re.match(r"\s+(?:in|to)\s+.{0,40}\.[a-z]+\b",right)):
                        negative = bool(_NEG.search(left) or re.search(r"\bno need to\b",left)
                                        or re.fullmatch(_WITHHOLD,command[0]))
                        conditional = bool(re.search(r"\b(?:if|unless|provided that|until)\b",line))
                        decision = not (negative or conditional)
                elif command and re.search(r"\b(?:without|except(?:\s+for)?|excluding)\s+(?:the\s+)?$",left):
                    decision = False
            elif command and (re.search(r"\b(?:only|solely|exclusively)\s*$",line[:command.start()])
                              or re.match(r"\s+(?:only|solely|exclusively)\b",line[command.end():])):
                if _FILE.search(line[command.end():]):
                    decision = False
            if decision is None and command and runtime_dependency and re.search(r"\b"+_DEPENDENCY+r"\b",line[command.end():]):
                decision = not (_NEG.search(line) or re.fullmatch(_WITHHOLD,command[0]))
            if decision is not None:
                return {"public":bool(decision), "source":origin,"quote":raw.strip()}
    return None


def manifest(names, candidates, sources, *, runtime_dependencies=()):
    """Apply explicit per-file choices, leaving unspecified products under the existing plan."""
    requested = list(names)
    changes = {}
    # An amendment can introduce a named file which the new plan accidentally omitted.
    amendments = [n for text in list(sources.values())[1:] for n in _FILE.findall(text)]
    for name in dict.fromkeys([*names,*candidates,*amendments]):
        state = resolve(name, sources, runtime_dependency=name in runtime_dependencies)
        if state is None:
            continue
        if state["public"] and name not in requested:
            requested.append(name)
            changes[name] = state
        elif not state["public"] and name in requested:
            requested.remove(name)
            changes[name] = state
    return requested, changes


def release_manifest(run, pending=()):
    from .native_criteria import requester_sources
    sources = {"request":run.get("goal",""), **requester_sources(run)}
    for row in pending:
        message = row["message"]
        if base := row.get("base"):
            message = f"Requester selected {base['name']} v{base['version']} by {base['owner']} as the base version: {message}"
        sources[f"pending-{row['id']}"] = message
    outputs = [name for order in run["orders"] for name in order["outputs"]]
    return manifest(run["deliverables"], outputs, sources, runtime_dependencies=run.get("shipping_dependencies",()))


def routing_only(message, names):
    """Recognize complete, unconditional routing instructions for known files.

    Any unaccounted clause (including an edit, condition or new fact) requires the
    ordinary planning path. A positive filename match alone is insufficient.
    """
    selected = re.match(r"Requester selected (\S+) v\d+ by [^:]+ as the base version:\s*(.*)", message, re.S)
    if selected:
        message = re.sub(r"\b(?:it|this file|that file|this edition)\b", selected[1], selected[2], flags=re.I)
    if not names or not any(resolve(name, {"update":message}) for name in names):
        return False
    known = "(?:" + "|".join(re.escape(name) for name in names) + ")"
    object_ = rf"(?:the\s+)?{known}(?:\s+(?:and|plus)\s+(?:the\s+)?{known})*"
    # Closed action grammar. An arbitrary trailing phrase could instead set
    # an acceptance criterion or ask for new content in a second file.
    noun = r"(?:the\s+|our\s+|your\s+|a\s+|an\s+)?[a-z]+(?:\s+(?:team|desk|group|staff|office))?"
    recipient = rf"(?:\s+(?:to|for|from)\s+{noun})?"
    cmd = rf"(?:(?:do\s+not|don't|never)\s+)?(?:{_PUBLISH}|{_WITHHOLD})\s+(?:only\s+)?{object_}{recipient}"
    visibility = rf"(?:keep|leave|remove)\s+{object_}\s+(?:{_PRIVATE}|out(?:\s+of\s+the\s+package)?|from\s+the\s+(?:bundle|package|delivery))"
    follow = rf"(?:keep\s+it\s+(?:internal|private|for\s+{noun})|{noun}\s+(?:still\s+)?go(?:es)?\s+to\s+{noun}|{noun}\s+(?:has\s+)?(?:now\s+)?requested\s+a\s+copy)"
    text = message.casefold().replace("’", "'")
    for clause in _SEPARATOR.split(text):
        clause = re.sub(r"^(?:(?:actually|please|also)[,\s]+)+", "", clause.strip()).strip().rstrip(".!?")
        if clause and not re.fullmatch(rf"(?:{cmd}|{visibility}|{follow})", clause, re.I):
            return False
    return True
