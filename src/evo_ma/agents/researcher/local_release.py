"""Continue an audited local report's file operations without asking a model to copy receipts."""
import re
from hashlib import sha256

from evo_ma.contracts import AgentReply
from .agent import _path
from .handoff import validate_handoff
from .v2 import _claims, _receipts
from .research_renderer import REPORT_SENTINEL, render_research_report
from .v3 import _latest_mutable_hash, compact_evidence


_REPORT_PATH = re.compile(r"(?<![\w./\\:-])[\w-]+(?:/[\w-]+)*\.(?:md|txt)(?![\w/\\-])", re.I)
_DESTINATION = re.compile(r"\b(?:deliver|export|save|submit|write|revise|update|correct|rewrite|edit)\s*"
                          r"(?:(?:the|a|an|file|result|as|to|named|called)\s+)*[:(\s`'\"“‘]*$",
                          re.I)


def team_report_paths(task, context):
    """Separate filenames in the assignment from the names of its supplied files."""
    assigned_refs = [ref.model_dump() for ref in task.inputs]
    inputs = {ob.payload.get("data", {}).get("path") for ob in context.observations
              if ob.type == "tool" and ob.status in {"success", "ok"}
              and ob.payload.get("data", {}).get("tool_name") == "files.read"
              and ob.payload["data"].get("artifact_ref") in assigned_refs}
    instructions = "\n".join([task.goal, *task.acceptance])
    # A follow-up commonly assigns a new edition of a previously delivered file
    # under its original name. A verified input does not cancel an explicit destination.
    return sorted({m[0] for m in _REPORT_PATH.finditer(instructions)
                   if m[0] not in inputs or _DESTINATION.search(instructions[max(0, m.start()-100):m.start()])})


class TeamWriteError(ValueError):
    """Only fixed, public tool-contract guidance is carried in this error."""


def prepare_team_write(arguments, context):
    """Canonicalize a first write before spending an independent audit call."""
    destinations = context.scenario["team_report_paths"]
    default = destinations[0] if len(destinations) == 1 else "research.md"
    path = _path(arguments.get("path", default))
    if destinations and path not in destinations:
        raise TeamWriteError("Use the requested report filename. Read the assigned materials as inputs.")
    arguments["path"] = path
    previous = _latest_mutable_hash(path, context)
    mode = arguments.get("mode", "create")
    if mode == "write" and previous is None and "expected_sha256" not in arguments:
        mode = "create"
    if mode == "create" and previous is None and "expected_sha256" not in arguments:
        arguments["mode"] = mode
        return
    if mode == "update" and previous is not None and arguments.get("expected_sha256") == previous:
        return
    raise TeamWriteError("Use create for a new report. For an existing report, use update with its "
                         "latest verified expected_sha256. Read the current path if that hash is unknown.")


def release_candidate(task, context, gap_char_limit, *, web_team=False, topic_date=None):
    """Select only one current research output bound to this assignment.

    The caller runs the ordinary guard, including the exact audit, evidence and human
    decision bindings. No selected action is an execution receipt.
    """
    if (task.assigned_agent != "researcher" or context.phase != "work"
            or context.remaining_budget.steps_remaining <= 0 or context.remaining_budget.remaining_seconds <= 0):
        return None
    receipts = list(_receipts(context))
    writes = [(i, row.data, events) for i, row, events in receipts if row.data.get("tool_name") == "files.write"]
    if not writes:
        return None
    index, data, write_events = writes[-1]
    path = _path(data.get("path"))
    requested = set(_REPORT_PATH.findall("\n".join([task.goal, *task.acceptance])))
    if web_team:
        from evo_ma.agents.requirements import STAMP_KEY, requirement_fingerprint
        if (not task.parent_task_id or data.get(STAMP_KEY) != requirement_fingerprint(task, context)):
            return None
        requested = set(team_report_paths(task, context)) or {path}
    elif "team_report_paths" in context.scenario:
        # With no requested filename the single audited output is authoritative.
        # Its exact digest, current requirements and evidence still need verification.
        requested = set(context.scenario["team_report_paths"]) or {path}
    if (requested != {path} or any(previous["path"] != path for _, previous, _ in writes)
            or (not web_team and not isinstance(data.get("validated_proposal_audit"), dict))
            or data.get("sha256") != _latest_mutable_hash(path, context)):
        return None
    digest = data["sha256"]
    for ob in context.observations[index + 1:]:
        change = ob.payload.get("data", {})
        if (isinstance(change, dict) and ob.type == "tool" and ob.status in {"ok", "success"}
                and change.get("path") == path and change.get("tool_name") in {"files.write", "files.delete"}):
            return None
    claims = _claims(data.get("validated_claims"), context)
    raw_handoff = data.get("validated_handoff")
    handoff = None
    if raw_handoff is None or raw_handoff == {}:
        # Reconstruct the exact fact-only file. A missing metadata field cannot hide
        # a partial handoff, extra prose or an uninspected design in those bytes.
        rows = [claim.model_dump() for claim in claims]
        body = render_research_report(REPORT_SENTINEL, rows, enabled=True, context=context)
        rendered = body.rstrip() + "\n\n" + compact_evidence(rows, body, task, context) + "\n"
        if web_team and topic_date:
            from .recent_topics import recency_note
            rendered += recency_note(rows, topic_date)
        if sha256(rendered.encode("utf-8")).hexdigest() != digest:
            return None
    else:
        handoff = validate_handoff(raw_handoff, task, gap_char_limit=gap_char_limit)
    state = {key: context.resume_state[key] for key in ("human_decisions", "requirements_state")
             if key in context.resume_state}
    if handoff:
        state["handoff"] = handoff
    exports = [(row, events) for i, row, events in receipts
               if i > index and row.data.get("tool_name") == "artifacts.export"]
    if not exports:
        return AgentReply(task_id=task.task_id, kind="tool", resume_state=state,
                          payload={"tool_name": "artifacts.export", "arguments": {"paths": [path]}})
    refs = {}
    for row, events in exports:
        if (row.data.get("paths") != [path] or row.data.get("file_sha256") != {path: digest}
                or len(row.artifact_refs) != 1 or row.artifact_refs[0].sha256 != digest
                or row.artifact_refs[0].media_type not in {"text/markdown", "text/plain"}):
            return None
        ref = row.artifact_refs[0]
        refs[(ref.artifact_id, ref.version, ref.sha256, ref.media_type)] = (ref, events)
    if len(refs) != 1:
        return None
    ref, export_events = next(iter(refs.values()))
    evidence = write_events | export_events | {claim.evidence_event_id for claim in claims}
    if handoff and handoff["status"] == "partial":
        summary = "Partial research handoff exported; unresolved criteria are recorded in the report."
    elif web_team:
        summary = ("Research findings exported with checked source links and excerpts. " +
                   ("See the coverage recorded in the report." if handoff else
                    "Coverage of the parent assignment requires downstream assessment."))
    else:
        summary = "The audited research report has been exported."
    return AgentReply(task_id=task.task_id, kind="submit", resume_state=state,
                      payload={"result_type": "research", "artifact_refs": [ref.model_dump()],
                               "summary": summary, "evidence_event_ids": sorted(evidence)})
