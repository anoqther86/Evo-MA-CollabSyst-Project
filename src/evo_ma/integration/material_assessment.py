"""Independent advice on assigned materials, without clearing a final product."""
import re
from evo_ma.contracts import Observation

_ADVICE = re.compile(r"\b(?:recommend(?:ations?)?|prioriti[sz]e|propose (?:controls|measures)|suggest (?:measures|actions))\b|建议|对策|优先级", re.I)
_SOURCES = re.compile(r"\b(?:brief|observations?|findings|source materials?|incident reports?|logs?|readings|records?|data|evidence)\b|简报|资料|记录|观测|证据", re.I)
_REQUESTS_FINDINGS = re.compile(
    r"\b(?:return|provide|report|summarize|send|give)\s+(?:(?:your|the|specific|concrete|actionable|key|initial)\s+){0,3}"
    r"(?:findings|uncertainties|precautions|recommendations|limitations|corrections)\b", re.I)
_FINAL_RULING = re.compile(
    r"\b(?:verdict|clearance|(?:final|release|publication) approval|pass or fail)\b|"
    r"\b(?:check|review|assess|inspect|verify|sign off)\s+(?:(?:the|a|this|our)\s+)?"
    r"(?:final|finished|publication[- ]ready|release[- ]ready)\s+(?:slides?|deck|report|package|deliverable|presentation)\b", re.I)
_CLEARANCE = re.compile(r"\b(?:sign[- ]off|clear for|approve|publication[- ]ready|release[- ]ready|"
                        r"per[- ]file (?:verdict|decision)|re[- ]?review|acceptance verdict)\b|"
                        r"\b(?:review|check|verify|assess|inspect|audit|fact[- ]check)\s+(?:the |both |each |these |final |revised |actual |completed |submitted )*"
                        r"(?:drafts?|article|manuscript|client introduction|finished product|release candidate)\b|终审|放行|审核成稿|复审", re.I)
_SUBJECT = r"(?:suitability|feasibility|viability|risk|risk level|severity|plausibility|credibility|reliability|likelihood|confidence|evidence quality)"
_SUBJECT_VERDICT = re.compile(r"\b(?:"+_SUBJECT+r" verdict|verdict (?:on|about|regarding) (?:the )?"+_SUBJECT+r")\b", re.I)
_REPLY_CHANNEL = re.compile(r"\b(?:in[- ]reply|(?:in|via) (?:your|the|a) (?:reply|response)|reply (?:directly|with)|inline)\b", re.I)
_DISCOVERY = re.compile(r"\b(?:search|browse|consult|look up|find|collect|retrieve)\b[^.;\n]{0,55}\b(?:web|internet|online|external sources|new sources)\b", re.I)


def advisory_criteria(acceptance):
    """The Leader adds customer-facing use checks to each work order for context."""
    return [line for line in acceptance if not line.startswith("Intended use of ")]


def assessment_order(state, task):
    inp = task["input"]
    if inp["task_kind"] != "work" or not inp["scope_id"].startswith("group:") or task.get("exact_review_targets"):
        return False
    # Legacy plans have no purpose field. Only infer preparatory advice when
    # a same-scope downstream member actually depends on this step.
    consumer = any(inp["task_id"] in row.get("dependencies", []) and row["input"]["scope_id"] == inp["scope_id"]
                   and row["input"]["assigned_agent"] != inp["assigned_agent"] for row in state["tasks"].values())
    return _advisory(inp["assigned_agent"], inp["goal"], inp.get("acceptance", []), task.get("work_order"),
                     consumer or bool(task.get("source_prerequisites")),
                     bound_materials=bool(inp.get("inputs") or task.get("source_prerequisites")))


def _advisory(role, goal, acceptance, order, consumer, *, bound_materials=False):
    instructions = "\n".join([goal, *advisory_criteria(acceptance)])
    if _CLEARANCE.search(instructions) or _FINAL_RULING.search(_SUBJECT_VERDICT.sub("assessment",instructions)):
        return False
    capability = (order or {}).get("capability")
    if capability == "assess":
        return True
    if (capability == "author" or not consumer or not _SOURCES.search(instructions)
            or not (_ADVICE.search(instructions) or _REQUESTS_FINDINGS.search(instructions))):
        return False
    if role == "reviewer":
        return True
    if role not in {"researcher","coder"} or not bound_materials or not _REPLY_CHANNEL.search(goal) or _DISCOVERY.search(goal):
        return False
    from .output_receipts import _OUTPUT, _output_names, positive_file_instructions
    return not _output_names(positive_file_instructions(goal),_OUTPUT)


def _objective(goal):
    # The opening instruction identifies the object of the assessment. File bytes, local plan
    # keys and longer procedural detail can all change while this objective stays the same.
    opening = re.split(r"(?<=[.!?])\s+|\n|\bAcceptance:", goal.strip(), maxsplit=1, flags=re.I)[0]
    opening = re.split(r"\s+(?:and|then)\s+(?:return|provide|send|give)\s+(?:your |the )?(?:findings|recommendations|corrections)\b",
                       opening, maxsplit=1, flags=re.I)[0]
    terms = [w for w in re.findall(r"[\w'-]+", opening.casefold())
             if w not in {"a", "an", "the", "please", "independently"}]
    if terms and terms[0] in {"assess", "review", "evaluate", "inspect", "analyze", "analyse", "check"}:
        terms[0] = "assess"
    return tuple("ref" if re.fullmatch(r"ref\d+", w) else w for w in terms)


def exhausted_advice(state, leader, kind, payload):
    """Bound repeated failed advisory work within this group's current requester contract."""
    from .requirement_sheet import criteria, for_scope
    scope = leader["input"]["scope_id"]
    if not scope.startswith("group:") or leader["input"]["task_id"] != state["root_task_id"]:
        return []
    sheet = for_scope(state, scope)
    version = (sheet or {}).get("version", 1)
    if kind == "plan":
        items = payload["items"]
    elif kind == "delegate":
        items = [{**payload, "proposed_agent": payload["target_agent"]}]
    else:
        return []
    def normalized(lines):
        return sorted({" ".join(re.findall(r"[\w'-]+", text.casefold())) for text in lines})
    for item in items:
        role, goal = item["proposed_agent"], item["goal"]
        acceptance = criteria(sheet, item["acceptance"])
        # A standalone delegation of a previously identified advisory purpose is still a retry.
        if not _advisory(role, goal, acceptance, item.get("work_order"), True,
                         bound_materials=bool(item.get("inputs") or leader["input"].get("inputs"))):
            continue
        target, objective = normalized(acceptance), _objective(goal)
        attempts = []
        for child in state["tasks"].values():
            inp = child["input"]
            if (inp["scope_id"] != scope or child.get("requirement_version", 1) != version
                    or inp["task_kind"] != "work" or child.get("exact_review_targets") or child.get("review_of")
                    or not (child.get("assessment_assignment") or assessment_order(state, child))
                    or normalized(inp["acceptance"]) != target or _objective(inp["goal"]) != objective):
                continue
            if child["status"] == "DONE" and child.get("summary"):
                attempts.clear()  # A completed assessment established a new baseline.
            elif child["status"] in {"FAILED", "BLOCKED", "TIMED_OUT"} and child.get("accepted") and (
                    child.get("step_seq", 0) > 1 and not (child.get("error") or "").startswith("DEPENDENCY_FAILED")):
                attempts.append(inp["task_id"])
        if len(attempts) >= 2:
            return attempts
    return []


def unavailable_assessments(state, scope, version):
    """Carry the absence of advice into any substitute draft and its independent final audit."""
    root = state["tasks"].get(state.get("root_task_id"), {})
    if scope != root.get("input", {}).get("scope_id"):
        return []
    result = {}
    for ob in root.get("observations", []):
        data = ob["payload"]
        attempts = tuple(data.get("exhausted_advisory_tasks", []))
        if attempts and data.get("requirement_version") == version:
            failed = state["tasks"][attempts[-1]]["input"]
            result[attempts] = {"attempts": list(attempts), "purpose": failed["goal"][:400],
                "status": "No valid preparatory findings were received. Disclose this limitation, use available "
                          "evidence and retain the required final review.", "clearance": False}
    return list(result.values())


def dependency_findings(state, task):
    for dependency in task.get("dependencies", []):
        prior = state["tasks"][dependency]
        if (prior.get("assessment_assignment") and prior["status"] == "DONE" and prior.get("summary")
                and prior["input"]["scope_id"] == task["input"]["scope_id"]):
            remaining = prior.get("resume_state", {}).get("unresolved_advice", [])
            yield Observation(request_id="assessment-"+dependency, type="dependency",
                status="success", payload={"task_id":dependency, "status":"DONE", "artifact_refs":prior["artifact_refs"],
                    "summary":prior["summary"], "purpose":"advisory findings, limitations and next actions",
                    **({"unresolved_advice":remaining, "clearance":False} if remaining else {})})


PROMPT = """Exercise your assigned scene responsibility. Independently analyze the supplied source materials for
the downstream decision maker. For each numbered criterion supply a finding, severity, what the evidence
establishes, and a concrete recommendation or verification step. Anchor it in an exact excerpt of the named
attachment. A limitation may cite the closest source passage and explain exactly what is absent. Distinguish
observed facts, professional judgment, hypothetical choices, and open questions. A partial brief can support
limited guidance. If a proposed design or allocation has not been supplied, state exactly what cannot yet
be evaluated and identify the missing input. Never invent its contents or certify an unsubmitted product.
A later member's decision is a dependency: report the present evidence and conditional controls, and tell
that member what to check after the decision. A request to evaluate proposed choices applies to the choices
actually available. Use confirmed requester constraints already in the work order. Ask the requester only
if two applicable instructions require incompatible choices now or a requester-owned decision is indispensable.
No file verdict or release authorization is being requested. Return a JSON object with a findings array,
covering each criterion at least once. For each finding use criterion (1-based integer), source (ref alias),
excerpt (an evidence ID from that file, e.g. ref1.p2, or a verbatim quote), status (supported or limited),
severity (info, low, medium or high), finding and next_action. Use one or two short sentences per field.
The evidence ID must support the statement you make. If the needed fact was not supplied, use limited,
name the missing information, and give a conditional next step. A requested later-stage product may only
be evaluated after it exists; its absence at this advisory stage is a limitation, not a rejection."""


def evidence_index(files):
    """Small, file-local addresses a reviewer can cite without retyping a source sentence."""
    result = {}
    for file in files:
        passages = []
        for line in file["text"].splitlines():
            passages.extend(s.strip()[:200] for s in re.split(r"(?<=[.!?])\s+", line)
                            if len(s.strip()) >= 8 and not s.lstrip().startswith(("#", "```")))
        passages = list(dict.fromkeys(passages))
        if len(passages) > 12:
            passages = [passages[i * (len(passages) - 1) // 11] for i in range(12)]
        for i, text in enumerate(passages, 1):
            result[f"{file['alias']}.p{i}"] = text
    return result


def schema(criteria, aliases):
    fields = {"criterion":{"type":"integer","minimum":1,"maximum":len(criteria)},
              "source":{"enum":list(aliases)}, "status":{"enum":["supported","limited"]},
              "severity":{"enum":["info","low","medium","high"]},
              **{key:{"type":"string","minLength":1,"maxLength":limit}
                 for key,limit in (("excerpt",200),("finding",450),("next_action",350))}}
    return {"type":"array","minItems":len(criteria),"maxItems":24,"items":{
        "type":"object","properties":fields,"additionalProperties":False,"required":list(fields)}}


def handoff(data, criteria, reads, files, passages=None):
    rows = data.get("findings")
    if set(data) != {"findings"} or not isinstance(rows,list) or not len(criteria) <= len(rows) <= 24:
        raise ValueError("Supply findings for every numbered criterion.")
    covered, parts = set(), []
    for row in rows:
        if not isinstance(row,dict) or set(row) != {"criterion","source","excerpt","status","severity","finding","next_action"}:
            raise ValueError("Each finding needs criterion, source, excerpt, status, severity, finding and next_action.")
        index, alias, quote = row["criterion"], row["source"], row["excerpt"]
        if isinstance(quote,str) and isinstance(alias,str) and quote.startswith(alias + ".p"):
            quote = (passages or {}).get(quote, quote)
        if (type(index) is not int or not 1 <= index <= len(criteria) or not isinstance(alias,str) or alias not in reads
                or not isinstance(quote,str) or not 3 <= len(quote.strip()) <= 200
                or quote not in reads[alias]["payload"]["data"]["text"]):
            raise ValueError("Bind each numbered finding to a literal excerpt in its exact source.")
        status, severity = row["status"], row["severity"]
        if not isinstance(status,str) or status.strip().lower() not in ("supported","limited"):
            raise ValueError(f"Criterion {index}: status must be supported or limited.")
        if not isinstance(severity,str) or severity.strip().lower() not in ("info","low","medium","high"):
            raise ValueError(f"Criterion {index}: use info, low, medium or high for severity.")
        for key,limit in (("finding",450),("next_action",350)):
            if not isinstance(row[key],str) or not 0 < len(row[key].strip()) <= limit:
                raise ValueError(f"Criterion {index}: give a nonempty {key} of at most {limit} characters.")
        source = files[alias]
        parts.append(f"#{index} {criteria[index-1]} [{row['severity']}, {row['status']}] {row['finding']} "
                     f"Evidence: {source['filename']} v{source['version']} — “{quote}”. Next: {row['next_action']}")
        covered.add(index)
    if covered != set(range(1,len(criteria)+1)):
        raise ValueError("Missing criterion numbers: " + str(sorted(set(range(1,len(criteria)+1)) - covered)))
    return "\n".join(parts)
