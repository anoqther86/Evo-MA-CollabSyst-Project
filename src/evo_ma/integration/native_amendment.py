"""Bind a named requester amendment to the displayed edition and its unaffected siblings."""
from difflib import SequenceMatcher
from hashlib import sha256
from pathlib import PurePosixPath
import re


def begin(run, target, message):
    siblings = {}
    for order in run["orders"]:
        for ref in order.get("files") or order.get("baseline", ()):
            if ref["name"] != target["name"] and ref in run["staged_files"]:
                siblings[ref["name"]] = ref
    run["named_amendment"] = {"target": target, "message": message, "siblings": siblings}


_QUOTE = r'(?:“([^”\n]+)”|"([^"\n]+)"|‘([^’\n]+)’|`([^`\n]+)`)'
_ACTION = re.compile(r"\b(add|insert|append|include|remove|delete|replace)\s+(?:(?:the|this|exact|following|literal|text|line|phrase|sentence|words?|heading)\s*[: ]\s*)*" + _QUOTE, re.I)


def checked_text(scope, name, before, proposed):
    """Keep only an unambiguous literal edit at the author's chosen location."""
    if not scope or name != scope["target"]["name"]:
        return proposed
    instruction = scope["message"]
    actions = list(_ACTION.finditer(instruction))
    # Natural-language and multipart edits retain their full independent review.
    if len(actions) != 1:
        return proposed
    match = actions[0]
    literal = next(value for value in match.groups()[1:] if value is not None)
    verb = match[1].lower()
    tail = instruction[match.end():]
    if re.search(r"\b(?:and|also|then)\s+(?:add|insert|remove|delete|change|update|revise|replace|rewrite)\b", tail, re.I):
        return proposed
    if verb in {"remove", "delete", "replace"}:
        replacement = ""
        if verb == "replace":
            other = re.match(r"\s+(?:with|by)\s+" + _QUOTE, tail, re.I)
            if not other:
                return proposed
            replacement = next(v for v in other.groups() if v is not None)
        if before.count(literal) == 1 and proposed.count(literal) < before.count(literal):
            amended = before.replace(literal, replacement, 1)
            if verb != "replace" or replacement in proposed:
                return amended
        raise ValueError(f"Use the selected version of {name} and apply only the requested literal change.")
    if proposed.count(literal) != before.count(literal) + 1:
        raise ValueError(f"Add the requested text exactly once in {name} using its selected version.")
    # A minimal contiguous addition leaves every original byte in place. Source
    # and markup may need one presentation expression around the visible text.
    start = 0
    while start < min(len(before), len(proposed)) and before[start] == proposed[start]:
        start += 1
    end = len(proposed) - (len(before) - start)
    plain = PurePosixPath(name).suffix.lower() in {".txt", ".md", ".rst", ".adoc"}
    def valid_insertion(text):
        if literal not in text:
            return False
        wrapper = text.replace(literal, "", 1)
        if plain:
            return not wrapper.strip(" \t\r\n*-_>#")
        if not wrapper.strip(" \n\t\r"):
            return True
        # Permit the small wrapper needed to show a literal in markup or code.
        marked = text.strip().replace(literal,"LITERAL")
        return bool(re.fullmatch(r"""<(p|li|span|div|small|strong|em|h[1-6])"""
                               r"""(?:\s+(?:class|id)=(["'])[\w-]+(?: +[\w-]+)*\2)?>\s*LITERAL\s*</\1>""", marked, re.I)
                    or re.fullmatch(r"""(?:print|echo|console\.log|\w+\.append)\(\s*(["'])LITERAL\1\s*\);?""", marked)
                    or re.fullmatch(r"""["']LITERAL["'],?""", marked))
    # Adjacent tags can share the opening "<" or a whole prefix. Check both
    # ends of the exact insertion interval instead of splitting a tag in two.
    width = end - start
    if width > 0:
        left = len(before)
        while left and before[left - 1] == proposed[left + width - 1]:
            left -= 1
        if left <= start:
            candidates = {start, left}
            tag = proposed.rfind("<", left, start + 1)
            if tag != -1:
                candidates.add(tag)
            if any(valid_insertion(proposed[pos:pos + width]) for pos in candidates):
                return proposed
    # An author may return the correct new line alongside unsolicited rewrites.
    # Transplant just that insertion, at the position anchored by unchanged lines.
    if plain:
        old = before.splitlines(keepends=True)
        new = proposed.splitlines(keepends=True)
        for operation, i, j, k, l in SequenceMatcher(None, old, new).get_opcodes():
            insertion = "".join(new[k:l])
            if operation == "insert" and valid_insertion(insertion):
                adjacent = old[max(0,i-1):i] + old[i:i+1]
                if before.count("".join(adjacent)) == 1:
                    return "".join(old[:i]) + insertion + "".join(old[j:])
    raise ValueError(f"The proposal changes additional content in {name}. Reopen the selected version, insert only the requested text, and preserve its existing content.")


def audit(run, scope, name, before, proposed):
    """Keep a reproducible private delta even for rejected drafts. Never alter the selected version."""
    from .native_review_versions import _delta

    record = {"target":scope["target"], "proposed_sha256":sha256(proposed.encode()).hexdigest(),
              "change":_delta(before, proposed)}
    if not record["change"]["complete"]:
        record["proposal"] = proposed
    run.setdefault("amendment_attempts", []).append(record)
    try:
        result = checked_text(scope, name, before, proposed)
    except ValueError as error:
        record.update(status="rejected", reason=str(error))
        raise
    record.update(status="accepted" if result == proposed else "limited",
                  accepted_sha256=sha256(result.encode()).hexdigest())
    return result
