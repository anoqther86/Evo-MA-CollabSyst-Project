"""A supplied file label can identify which proposal a report is summarizing."""
import re

from evo_ma.agents.local_materials import valid_material
from evo_ma.agents.requirements import human_requirement_control


_POSSESSIVE = re.compile(
    r"(?P<role>[A-Za-z][A-Za-z-]*(?: [A-Za-z][A-Za-z-]*){0,3})['’]s "
    r"(?P<modifiers>(?:[A-Za-z][A-Za-z-]* ){0,2})"
    r"(?:notes?|plans?|proposals?|recommendations?|guidance|instructions?)", re.I)
_QUOTE_ONLY = re.compile(
    r"\b(?:quote|quotation|passage)[- ](?:only|alone)\b|\b(?:from|in) the (?:quoted (?:text|passage)|quote|quotation|passage) itself\b"
    r"|\b(?:never use|do not use|ignore|disregard|without (?:using|relying on)) (?:the |file |source )*(?:title|label)s?\b"
    r"|\b(?:quote|quotation|passage) itself must (?:identify|name|establish|state|contain)\b", re.I)


def title_labels_permitted(task, context):
    controls = human_requirement_control(task, context)
    texts = [task.goal, *task.acceptance, *(r["content"] for r in controls.get("requests", []))]
    return not any(_QUOTE_ONLY.search(text) for text in texts)


def proposal_label(statement, receipt):
    """Return a local document label, never a byline or an approval of the proposal."""
    if not receipt or receipt.get("material_kind") != "artifact" or not valid_material(receipt):
        return None
    title = receipt.get("title")
    match = _POSSESSIVE.fullmatch(title) if isinstance(title, str) and len(title) <= 120 else None
    if not match or re.search(r"\b(?:about|of|for|by|on|from|with|in)\b", title, re.I):
        return None
    if re.search(r"\b(?:rejected|withdrawn|abandoned|superseded|retracted|obsolete|mock|sample)\b",
                 match["modifiers"], re.I):
        return None
    actor = re.escape(match["role"])
    attribution = re.search(rf"(?:^|[,;]\s*)(?:the )?({actor})\s+(?:proposes|recommends|suggests)\s+(?=\S)",
                            statement, re.I)
    if attribution:
        return {"assigned_document_title":title, "role_in_title":match["role"],
                "claim_wording":attribution.group().strip(",; ")}
    return None
