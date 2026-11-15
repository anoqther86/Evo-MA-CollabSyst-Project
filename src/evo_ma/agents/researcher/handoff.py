"""Bounded, explicit research coverage metadata; never a source validator."""
from copy import deepcopy


class HandoffError(ValueError):
    """Fixed, source-free schema diagnostic for the single bounded repair."""


def validate_handoff(raw, task):
    if raw is None:
        return None
    fields = {"status", "addressed_criteria", "gaps", "implementation_steps", "test_ideas"}
    if (not isinstance(raw, dict) or set(raw) != fields or not isinstance(raw["status"], str)
            or raw["status"] not in {"partial", "complete"}):
        raise HandoffError("Handoff needs status, addressed_criteria, gaps, implementation_steps and test_ideas.")
    addressed, gaps = raw["addressed_criteria"], raw["gaps"]
    if not isinstance(addressed, list) or not isinstance(gaps, list) or len(addressed) + len(gaps) > 16:
        raise HandoffError("Handoff coverage must be bounded lists.")
    criteria = list(addressed)
    for gap in gaps:
        if not isinstance(gap, dict) or set(gap) != {"criterion", "reason", "next_action"}:
            raise HandoffError("Each handoff gap needs criterion, reason and next_action.")
        if any(not isinstance(gap[k], str) or not gap[k].strip() or len(gap[k]) > 500
               for k in ("reason", "next_action")):
            raise HandoffError("Gap explanation and next action must be short nonempty text.")
        criteria.append(gap["criterion"])
    if (any(not isinstance(item, str) for item in criteria) or len(criteria) != len(set(criteria))
            or set(criteria) != set(task.acceptance or [task.goal])):
        raise HandoffError("Handoff must cover each current public criterion exactly once.")
    if (raw["status"] == "partial") != bool(gaps):
        raise HandoffError("Partial handoff needs gaps; complete handoff cannot hide gaps.")
    for name in ("implementation_steps", "test_ideas"):
        rows = raw[name]
        if not isinstance(rows, list) or len(rows) > 8 or any(
                not isinstance(item, str) or not item.strip() or len(item) > 500 for item in rows):
            raise HandoffError("Handoff implementation/test proposals must be bounded text lists.")
    return deepcopy(raw)


def render_handoff(handoff):
    lines = ["## Research handoff", "", "Status: " + handoff["status"].upper()]
    if handoff["status"] == "partial":
        lines += ["This is incomplete research; unresolved requirements remain unverified.", "", "### Unresolved requirements"]
        for gap in handoff["gaps"]:
            lines += ["- " + gap["criterion"], "  - Gap: " + gap["reason"], "  - Next action: " + gap["next_action"]]
    for field, label in (("implementation_steps", "Proposed implementation steps (application design)"),
                         ("test_ideas", "Proposed tests (not executed)")):
        if handoff[field]:
            lines += ["", "### " + label, *["- " + item for item in handoff[field]]]
    return "\n".join(lines)
