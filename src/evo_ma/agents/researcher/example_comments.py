"""Check explicit literal comment attributions against the named interactive example."""
import re

from evo_ma.agents.evidence import normalize_whitespace
from .evidence_choices import _unique_quote_span

_NAME = r"[A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)*"
# Only explicit top-level examples establish a new owner. A continuation
# ("... with ...") or a method call inside the example does not start one.
_ENTRY = re.compile(r">>>\s*(?:(?:async\s+)?with\s+|[A-Za-z_]\w*\s*=\s*)(" + _NAME + r")\s*\(")
_NOTE = re.compile(r">>>[ \t]*#[ \t]*([^#\n\r]{3,180}?)(?=[ \t]*(?:#|>>>|\.\.\.(?=\s)|[\r\n]|$))")
_STRING = re.compile(r"'(?:\\.|[^'\\\r\n])*'" r'|"(?:\\.|[^"\\\r\n])*"')
_ATTR = re.compile(r"\b(?:comment|annotation)\s*(?:(?:reads|says|states|is)\s+|[:=]\s*)?"
                   r"|(?:注释|标注)(?:为|是|写着|写道|注明|显示|[：:])\s*", re.I)
_UNCERTAIN = re.compile(r"\b(?:not|never|whether|unknown|unclear|unconfirmed|may|might|cannot)\b|"
                        r"\b(?:another|different|preceding|following|previous|next) example\b|"
                        r"未(?:能|知|确认|显示)|无法|不(?:能|确定|是)|是否|另一(?:个)?示例", re.I)
_CALL = re.compile(r"(?<![\w.])(" + _NAME + r")\s*\(", re.ASCII)


def _claimed_note(statement, note):
    for mark in _ATTR.finditer(statement):
        clause = re.split(r"[；;。!?！？\n]", statement[:mark.start()])[-1]
        if _UNCERTAIN.search(clause):
            continue
        following = statement[mark.end():].lstrip(" \t#‘’“”\"'`")
        if re.match(re.escape(note) + r"(?=$|[\s.,;:!?，。；：（）()‘’“”\"'`])", following, re.I):
            return True
    return False


def omitted_example_comment(claim, source):
    """Require a unique source location, explicit owner, and a literal attributed note."""
    quote, statement = claim["quote"], normalize_whitespace(claim["statement"])
    if ">>>" not in quote or not _ATTR.search(statement):
        return None
    span = _unique_quote_span(quote, source.text)
    if span is None:
        return None
    named = {re.sub(r"\s+", "", call[1]) for call in _CALL.finditer(statement)}
    entries = list(_ENTRY.finditer(source.text, span.start(), min(len(source.text), span.end() + 1500)))
    names = [re.sub(r"\s+", "", m[1]) for m in entries]
    candidates = {name for name in names if name in named or name.rsplit(".", 1)[-1] in named}
    if len(candidates) != 1:
        return None
    owners = [(i, m) for i, m in enumerate(entries) if m.end() <= span.end() and names[i] in candidates]
    if len(owners) != 1:
        return None
    i, owner = owners[0]
    end = entries[i + 1].start() if i + 1 < len(entries) else min(len(source.text), span.end() + 1500)
    # Inspect complete comments in the original receipt; the selected snippet
    # can itself stop inside a comment or before the terminal prompt.
    quoted_markers = [s.span() for s in _STRING.finditer(source.text, span.start(), end) if ">>>" in s[0]]
    comments = [m for m in _NOTE.finditer(source.text, span.start(), end)
                if not any(left < m.start() < right for left, right in quoted_markers)]
    bound_comments = {normalize_whitespace(m[1]).casefold() for m in comments
                      if owner.end() <= m.start() and m.end(1) <= span.end()
                      and not re.search(r">>>(?![ \t]*#)", source.text[owner.end():m.start()])}
    earlier_issue = None
    for match in comments:
        if match.end(1) == end and end < len(source.text) and i + 1 == len(entries):
            continue  # Bounded lookahead cannot establish where this comment ends.
        note = normalize_whitespace(match[1])
        if not _claimed_note(statement, note):
            continue
        if note.casefold() in bound_comments:
            continue
        before_owner = match.end() <= owner.start()
        if before_owner and (i + 1 == len(entries) or match.end() > span.end()):
            continue  # Cannot establish the complete target example.
        between = source.text[owner.end():end if before_owner else match.start()]
        if re.search(r">>>(?![ \t]*#)", between):
            continue  # Another top-level command could own the alleged outcome.
        if before_owner:
            reason = "The quoted result comment is attached to an earlier example."
        else:
            reason = "The named example's result comment occurs after the attached quotation ends."
        issue = {"code":"EXAMPLE_COMMENT_BOUNDARY", "claim_id":claim["claim_id"],
                 "source_request_id":source.request_id, "example_call":re.sub(r"\s+", "", owner[1]),
                 "attributed_comment":note, "message":reason + " Cite a contiguous excerpt containing the named example "
                 "and its own result or narrow the claim to the part actually shown."}
        if before_owner:
            earlier_issue = issue
            continue
        suggestion = source.text[owner.start():match.end(1)]
        if len(suggestion) <= 600:
            issue["candidate_source_excerpt"] = suggestion
        return issue
    return earlier_issue
