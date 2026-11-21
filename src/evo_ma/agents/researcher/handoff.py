"""Bounded, explicit research coverage metadata; never a source validator."""
from copy import deepcopy
import hashlib

from evo_ma.contracts import canonical_json


DEFAULT_GAP_CHAR_LIMIT = 500
LOCAL_GAP_CHAR_LIMIT = 800
HANDOFF_REASON_CODES = frozenset({"INVALID", "STRUCTURE", "COVERAGE_LISTS", "GAP_KEYS", "GAP_TEXT",
                                "CRITERION_COVERAGE", "STATUS_GAPS", "PROPOSAL_LIST",
                                "CRITERION_ID_INVALID", "RESERVATION_RELAXED"})


class HandoffError(ValueError):
    """Fixed, source-free schema diagnostic for the single bounded repair."""

    def __init__(self, message, *, reason="INVALID"):
        super().__init__(message)
        self.reason = reason if reason in HANDOFF_REASON_CODES else "INVALID"


def criterion_catalog(task):
    """Bind compact selections to the complete current ordered requirement set."""
    criteria = list(task.acceptance or [task.goal])
    fingerprint = hashlib.sha256(canonical_json({"goal": task.goal, "criteria": criteria}).encode("utf-8")).hexdigest()
    return {"criteria_fingerprint": fingerprint,
            "rows": [{"criterion_id": "criterion:" + fingerprint[:20] + ":" + str(index),
                      "criterion_index": index} for index in range(len(criteria))]}


def expand_handoff_criteria(raw, task):
    """Expand explicit IDs only; never assign coverage or guess a criterion."""
    if not isinstance(raw, dict):
        return deepcopy(raw)
    result = deepcopy(raw)
    criteria = list(task.acceptance or [task.goal])
    catalog = criterion_catalog(task)
    aliases = {}
    for row in catalog["rows"]:
        index = row["criterion_index"]
        aliases[row["criterion_id"]] = criteria[index]
        # Both spellings bind the same ordered current task. Do not accept
        # an arbitrary hash prefix, index alone, or an ID from an older task.
        aliases[f'criterion:{catalog["criteria_fingerprint"]}:{index}'] = criteria[index]
    def expand(value):
        if not isinstance(value, str):
            return value  # Original strict validator supplies the schema error.
        if value in criteria:
            return value
        if value in aliases:
            return aliases[value]
        if value.startswith("criterion:"):
            raise HandoffError("Use only a current criterion_id from the controller catalog; unknown or stale IDs are invalid.", reason="CRITERION_ID_INVALID")
        return value
    if isinstance(result.get("addressed_criteria"), list):
        result["addressed_criteria"] = [expand(value) for value in result["addressed_criteria"]]
    if isinstance(result.get("gaps"), list):
        for gap in result["gaps"]:
            if isinstance(gap, dict) and "criterion" in gap:
                gap["criterion"] = expand(gap["criterion"])
    return result


def handoff_contract(task, *, compact_ids=False, gap_char_limit=DEFAULT_GAP_CHAR_LIMIT):
    """Repeat exact public criteria near generation, never infer their coverage.

This small controller projection changes no task or validation rule. Oversized
criteria stay intact in the original task; none is silently truncated or renamed.
"""
    criteria = list(task.acceptance or [task.goal])
    contract = {
        "required_fields": ["status", "addressed_criteria", "gaps", "implementation_steps", "test_ideas"],
        "current_criteria": criteria,
        "criteria_source": "task.acceptance" if task.acceptance else "task.goal",
        "criteria_omitted": 0,
        "coverage_rule": "Copy each exact current criterion once, either in addressed_criteria or in gaps[].criterion; never paraphrase. At most 16 total.",
        "status_rule": "status is complete with gaps=[]; status is partial with at least one genuine unresolved criterion in gaps.",
        "gap_fields": ["criterion", "reason", "next_action"],
        "gap_text_rule": f"reason and next_action must each be nonempty strings, at most {gap_char_limit} characters; no extra fields.",
        "proposal_rule": "implementation_steps and test_ideas are arrays of nonempty STRINGS, not objects; each has at most 8 strings, each at most 500 characters. Empty arrays are allowed.",
        "research_rule": "Unexecuted application design/tests are proposals, not missing research. Only mark genuinely unresolved required evidence/information as gaps.",
        "scope": "Formatting aid only. Exact criterion coverage does not prove the research is correct or complete.",
    }
    if compact_ids:
        catalog = criterion_catalog(task)
        contract.update(criteria_fingerprint=catalog["criteria_fingerprint"], criterion_catalog=catalog["rows"][:16],
            criterion_catalog_omitted=max(0, len(catalog["rows"]) - 16),
            criterion_reference_rule="Prefer the shown criterion_id in addressed_criteria and gaps[].criterion. criterion_index maps to current_criteria or the original task. Exact current strings may also be used or mixed with IDs. IDs expand only to their current exact criterion, never to a coverage judgment; duplicate coverage remains invalid.")
    if len(canonical_json(contract).encode("utf-8")) > 6144:
        contract["current_criteria"] = []
        contract["criteria_omitted"] = len(criteria)
        contract["criteria_note"] = "Criteria exceed this repeat-only view's byte cap. Copy ALL exact criteria from the original current task; no criterion is waived."
    return contract


def validate_handoff(raw, task, *, gap_char_limit=DEFAULT_GAP_CHAR_LIMIT):
    if raw is None:
        return None
    fields = {"status", "addressed_criteria", "gaps", "implementation_steps", "test_ideas"}
    if (not isinstance(raw, dict) or set(raw) != fields or not isinstance(raw["status"], str)
            or raw["status"] not in {"partial", "complete"}):
        raise HandoffError("Handoff needs status, addressed_criteria, gaps, implementation_steps and test_ideas.", reason="STRUCTURE")
    addressed, gaps = raw["addressed_criteria"], raw["gaps"]
    if not isinstance(addressed, list) or not isinstance(gaps, list) or len(addressed) + len(gaps) > 16:
        raise HandoffError("Handoff coverage must be bounded lists.", reason="COVERAGE_LISTS")
    criteria = list(addressed)
    for gap in gaps:
        if not isinstance(gap, dict) or set(gap) != {"criterion", "reason", "next_action"}:
            raise HandoffError("Each handoff gap needs criterion, reason and next_action.", reason="GAP_KEYS")
        if any(not isinstance(gap[k], str) or not gap[k].strip() or len(gap[k]) > gap_char_limit
               for k in ("reason", "next_action")):
            raise HandoffError("Gap explanation and next action must be short nonempty text.", reason="GAP_TEXT")
        criteria.append(gap["criterion"])
    if (any(not isinstance(item, str) for item in criteria) or len(criteria) != len(set(criteria))
            or set(criteria) != set(task.acceptance or [task.goal])):
        raise HandoffError("Handoff must cover each current public criterion exactly once.", reason="CRITERION_COVERAGE")
    if (raw["status"] == "partial") != bool(gaps):
        raise HandoffError("Partial handoff needs gaps; complete handoff cannot hide gaps.", reason="STATUS_GAPS")
    for name in ("implementation_steps", "test_ideas"):
        rows = raw[name]
        if not isinstance(rows, list) or len(rows) > 8 or any(
                not isinstance(item, str) or not item.strip() or len(item) > 500 for item in rows):
            raise HandoffError("Handoff implementation/test proposals must be bounded text lists.", reason="PROPOSAL_LIST")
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
