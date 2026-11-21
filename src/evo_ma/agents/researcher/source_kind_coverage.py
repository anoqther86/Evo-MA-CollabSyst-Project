"""Find explicit source-kind assignments that a report quotes back as an instruction."""
from collections import Counter
import re

from evo_ma.agents.evidence import quote_matches, source_evidence
from evo_ma.agents.requirements import human_requirement_control
from evo_ma.agents.source_labels import DESCRIPTIONS, authenticated_source_origin
from evo_ma.agents.source_metadata import metadata_permitted


_KIND_REQUEST = re.compile(
    r"\b(?:distinguish(?:ing)?|separat(?:e|ing)|differentiat(?:e|ing))\b[^.!?;\n]{0,90}"
    r"\b(?:simulat\w*|synthetic|fictional)\b[^.!?;\n]{0,55}\b(?:external|real|observed|actual)\b|"
    r"\b(?:identify|state|classify|compare|describe|specify|indicate|explain)(?:ing)?\b"
    r"[^.!?;\n]{0,65}\b(?:source (?:types?|kinds?|classifications?|origins?)|(?:types?|kinds?) of (?:a |the )?(?:supplied )?sources?)\b|"
    r"(?:区分|辨别)(?:[^。；\n]{0,30})(?:模拟|虚构|合成)(?:[^。；\n]{0,24})(?:真实|外部)|"
    r"(?:说明|识别|区分|比较)[^。；\n]{0,18}(?:来源|资料|材料)(?:类型|性质)", re.I)
_RECAP = re.compile(
    r"^(?:the |this |our )?(?:(?:assigned|original|current|role|project) )*"
    r"(?:task|assignment|request|brief|instructions?|requester|deliverable)"
    r"(?: (?:specifically|explicitly))? (?:asks?|requires?|instructs?|calls? for|is to|is an? |is the )\b|"
    r"^(?:本次|这项|原始)?(?:任务|作业|要求|简报)(?:要求|指示|提出)", re.I)
_META_TASK = re.compile(r"\b(?:summari[sz]e|list|quote|restate|explain) (?:the |this )?"
                        r"(?:(?:assignment|task|project)(?:'s)? )?(?:instructions|requirements)\b", re.I)
_SKIP = re.compile(r"\b(?:skip|omit|ignore|do not|don't|no need to)\b[^.;\n]{0,70}"
                   r"\b(?:source (?:type|kind|classification|origin)|(?:type|kind) of source|distinguish|classify)\b|"
                   r"(?:不用|无需|不要)[^。；\n]{0,16}(?:区分|来源类型|资料性质)", re.I)


def source_kind_coverage(task, context, claims):
    """Bound observations and literal action requests; the critic decides whether the brief answers them."""
    updates = human_requirement_control(task, context).get("requests", [])
    texts = [task.goal, *task.acceptance, *(m["content"] for m in updates)]
    request = next((m.group() for text in texts if (m := _KIND_REQUEST.search(text))), None)
    if (not request or any(_SKIP.search(t) or _META_TASK.search(t) for t in texts)
            or not metadata_permitted(task, context)):
        return None
    counts = Counter(o.request_id for o in context.observations)
    observations = {o.request_id:o for o in context.observations}
    sources = source_evidence(context)
    pairs = Counter((source.url, event) for source in sources for event in source.evidence_event_ids)
    assigned = [r.model_dump(mode="json") for r in task.inputs]
    echoes, classified = [], []
    for source in sources:
        if (source.partial or counts[source.request_id] != 1
                or any(pairs[(source.url, event)] != 1 for event in source.evidence_event_ids)):
            continue
        data = observations[source.request_id].payload["data"]
        if (data.get("tool_name"), data.get("run_id"), data.get("scope_id"), data.get("source_task_id")) != (
                "task.material", task.run_id, task.scope_id, task.task_id):
            continue
        cited = [c for c in claims if c["source_url"] in source.urls and c["evidence_event_id"] in source.evidence_event_ids
                 and quote_matches(c["quote"], source.text)]
        if data["material_kind"] == "prompt" and data["text"] == task.goal:
            echoes.extend(c["claim_id"] for c in cited if _RECAP.search(c["statement"]) and _KIND_REQUEST.search(c["statement"]))
        elif (origin := authenticated_source_origin(data)) and data.get("material_ref") in assigned:
            classified.append({"request_id":source.request_id, "source_kind":DESCRIPTIONS[origin],
                               "claim_ids":[c["claim_id"] for c in cited]})
    if not echoes or not classified:
        return None
    return {"request_excerpt":request, "instruction_claim_ids":echoes,
            "classified_materials":classified[:12], "additional_material_count":max(len(classified)-12, 0)}
