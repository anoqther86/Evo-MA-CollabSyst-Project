"""Bind preparatory work to its producing orders and hand over their actual results."""
from hashlib import sha256
import re

from evo_ma.contracts import TERMINAL_STATUSES
from .commission_delivery import _destinations
from .material_assessment import _advisory, assessment_order
from .output_receipts import _names


_INLINE = re.compile(r"\b(?:in[- ]reply|in (?:your|the) (?:reply|response|message)|inline|in (?:the )?chat)\b", re.I)
_COLLECT = re.compile(r"\b(?:research|sourced|collect|gather|investigate|measure|extract|compile)\b", re.I)
_UPSTREAM = re.compile(r"\b(?:use|using|based on|await|after receiving|draw on|consult)\b[^.\n]{0,65}"
                       r"\b(?:research|researcher|gathered|collected|upstream|survey|investigation|findings|brief)\b"
                       r"|\b(?:researcher|investigator|reporter)['’]s (?:findings|report|brief|evidence)\b", re.I)
_STATUS_LINE = re.compile(
    r"^(?:(?:the|this|my|our|all|requested|sourced|source|research|handoff|findings?|analysis|materials?|brief|"
    r"report|task|job|work|is|are|has|have|been|successfully|now|already|ready|done|completed?|finished|returned|"
    r"prepared|attached|provided|submitted|available|see|please|above|below|file|as|in|requested|to|you|your)"
    r"\b[\s,.;:!\-]*)+$", re.I)


def _text(task):
    inp = task["input"]
    return "\n".join([inp["goal"], *inp["acceptance"]])


def _record(state, scope, ref):
    record = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
    return record if record.get("ref") == ref and scope in record.get("scopes", []) else {}


def record_reply(task, payload):
    """Capture exactly what the worker submitted; progress messages are never a substitute."""
    if task["input"]["task_kind"] != "work" or not _INLINE.search(_text(task)):
        return
    body = payload["summary"].strip()
    if (payload["result_type"] in {"answer", "research"} and body and not _STATUS_LINE.fullmatch(body)
            and not _destinations(_text(task))):
        task["inline_source_sha256"] = sha256(payload["summary"].encode()).hexdigest()


def _upstream(tasks, source_id, target_id):
    pending = [source_id]
    seen = set()
    while pending:
        key = pending.pop()
        if key == target_id:
            return True
        if key not in seen:
            seen.add(key)
            pending.extend(tasks[key]["dependencies"])
    return False


def _bindings(state, task, siblings):
    inp, tasks = task["input"], state["tasks"]
    key, scope = inp["task_id"], inp["scope_id"]
    supplied = [_record(state, scope, ref) for ref in inp["inputs"]]
    visible_names = {record.get("filename") for record in supplied}
    names = _names(_text(task)) - _destinations(_text(task)) - visible_names
    advice = assessment_order(state, task) or (_UPSTREAM.search(inp["goal"]) and _advisory(
        inp["assigned_agent"], inp["goal"], inp["acceptance"], task.get("work_order"), True))
    matches = {}
    inferred = {}
    for sibling in siblings:
        other = sibling["input"]
        src = other["task_id"]
        if (other["scope_id"] != scope or other["task_kind"] != "work" or src == key
                or sibling["status"] in TERMINAL_STATUSES - {"DONE"}
                or sibling.get("requirement_version") != task.get("requirement_version")
                or _upstream(tasks, src, key)):
            continue
        outputs = _destinations(_text(sibling))
        required = names & outputs
        if required:
            matches[src] = sorted(required)
        elif _COLLECT.search(other["goal"]) and advice:
            if src in task["dependencies"]:
                matches[src] = sorted(outputs)
            elif (not names and not inp["inputs"] and not task["dependencies"]
                    and (_UPSTREAM.search(inp["goal"]) or any({src,key} <= set(c["dependencies"]) for c in siblings))):
                inferred[src] = sorted(outputs)
        elif (src in task["dependencies"] and _COLLECT.search(other["goal"])
              and _INLINE.search(_text(sibling)) and not outputs):
            matches[src] = []
    return matches or (inferred if len(inferred) == 1 else {})


def _received(engine, task, prior, names):
    inp, source = task["input"], prior["input"]
    scope = inp["scope_id"]
    if (source["scope_id"] != scope or source["parent_task_id"] != inp["parent_task_id"]
            or prior.get("requirement_version") != task.get("requirement_version")):
        return []
    files = {}
    for ref in prior["artifact_refs"]:
        record = _record(engine.state, scope, ref)
        if (record.get("source_task_id") != source["task_id"] or record.get("owner_agent") != source["assigned_agent"]
                or not (filename := record.get("filename"))):
            continue
        refs = files.setdefault(filename, [])
        if ref not in refs:
            refs.append(ref)
    if names or files:
        # Distinct versions returned for the same name need an explicit selection.
        targets = names or files
        if any(len(files.get(name, [])) != 1 for name in targets):
            return []
        return [files[name][0] for name in targets]
    if not prior.get("inline_source_sha256"):
        return []
    body = prior.get("summary") or ""
    if sha256(body.encode()).hexdigest() != prior["inline_source_sha256"]:
        return []
    filename = f"handoff-{source['task_id']}.md"
    ref = engine.tools.supplied_file(engine.state["run_id"], scope, filename, body, "work-order-reply",
                                     owner=source["assigned_agent"])
    engine.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"] = {
        "ref":ref, "scopes":[scope], "owner_agent":source["assigned_agent"], "source_task_id":source["task_id"],
        "mode":engine.mode, "artifact_io":"dependency_reply", "filename":filename}
    return [ref]


def prepare(engine):
    state = engine.state
    tasks = state["tasks"]
    changed = False
    for task in tasks.values():
        inp = task["input"]
        if (task["status"] not in {"OFFERED", "WAITING_DEPENDENCY","READY"} or not inp.get("parent_task_id")
                or inp["task_kind"] != "work" or inp["scope_id"] != state["scenario"]["scope_id"]
                or not inp["scope_id"].startswith("group:") or task.get("exact_review_targets")
                or task.get("revision_author") or task.get("revision_review") or task.get("writer_checkpoint")):
            continue
        siblings = [tasks[k] for k in tasks[inp["parent_task_id"]]["children"]]
        for source, names in _bindings(state, task, siblings).items():
            if source in task.get("source_prerequisites", {}):
                continue
            task.setdefault("source_prerequisites", {})[source] = names
            if source not in task["dependencies"]:
                task["dependencies"].append(source)
            if task["status"] == "READY":
                task["status"] = "WAITING_DEPENDENCY"
            engine._event("source_prerequisite_bound", inp["task_id"], inp["scope_id"], producer=source, names=names)
            changed = True
        if task["status"] != "WAITING_DEPENDENCY":
            continue
        for source, names in task.get("source_prerequisites", {}).items():
            prior = tasks[source]
            if prior["status"] != "DONE" or source in task.get("source_handoffs", {}):
                continue
            refs = _received(engine, task, prior, names)
            if not refs:
                engine._finish(task, "BLOCKED", f"DEPENDENCY_FAILED: {source} did not return an unambiguous current "
                               f"source ({', '.join(names) or 'submitted findings'}).")
                changed = True
                break
            task.setdefault("source_handoffs", {})[source] = refs
            engine._event("source_handoff_received", inp["task_id"], inp["scope_id"], producer=source, refs=refs)
            changed = True
    return changed
