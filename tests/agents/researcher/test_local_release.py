"""Re-enter audited writes from the course run through the normal researcher entry."""
import hashlib
import json
from pathlib import Path

import pytest

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, Message, Observation, TaskInput, ToolResult
from evo_ma.providers import MockModelClient


FINAL = Path(__file__).resolve().parents[3] / "docs/reports/course_final_hkgai/final"
QUESTION = {"kind": "ask_human", "payload": {"question_type": "clarification", "options": [],
            "question": "Which report should be released under the current assignment?"}}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def saved(case):
    folder = FINAL / case
    packet = load(folder / "export/step-01/public/input.json")
    task = TaskInput.model_validate(packet["task"])
    context = AgentContext.model_validate(packet["context"])
    agent = ResearcherAgentV4(source_mode="local_only", proposal_audit=True,
                              temporal_policy=TemporalPolicy(packet["as_of"]))
    report = ArtifactRef.model_validate(load(folder / "version-1/lineage.json")["artifact_ref"])
    assert hashlib.sha256((folder / "version-1/research.md").read_bytes()).hexdigest() == report.sha256
    return agent, task, context, report


def step(agent, task, context):
    model = MockModelClient([QUESTION])
    reply = agent.step(task, context, AgentServices(model=model, tool_catalog=["artifacts.export", "files.read"]))
    return reply, model.calls


def exported(ref):
    result = ToolResult(request_id="export-request", ok=True, artifact_refs=[ref], data={
        "tool_name": "artifacts.export", "paths": ["research.md"], "file_sha256": {"research.md": ref.sha256}})
    return Observation(request_id=result.request_id, type="tool", status="ok",
                       evidence_event_ids=["export-event"], payload=result.model_dump(mode="json"))


@pytest.mark.parametrize("case", ["design-brief", "local-files", "prompt-only"])
def test_saved_real_accepted_write_exports_then_submits_exact_ref_without_model(case):
    agent, task, ctx, ref = saved(case)
    write = ctx.observations[-1]
    claim_events = {claim["evidence_event_id"] for claim in write.payload["data"]["validated_claims"]}
    # The old role's response is preserved; it had tried an unexecuted or invented action.
    old = load(FINAL / case / "export/final.json")["reply"]
    assert old["kind"] != "tool" or old["payload"].get("tool_name") != "artifacts.export"
    reply, calls = step(agent, task, ctx)
    assert calls == 0 and reply.kind == "tool" and reply.payload.tool_name == "artifacts.export"
    assert reply.payload.arguments == {"paths": ["research.md"]}
    ctx.resume_state = reply.resume_state
    ctx.observations.append(exported(ref))
    submit, calls = step(agent, task, ctx)
    assert calls == 0 and submit.kind == "submit"
    assert submit.payload.artifact_refs == [ref]
    assert set(submit.payload.evidence_event_ids) == claim_events | set(write.evidence_event_ids) | {"export-event"}


@pytest.mark.parametrize("change", ["goal", "human", "policy", "source", "wrong_path", "multiple_paths",
                                   "foreign_export", "two_refs", "deleted", "unverified_hash"])
def test_changed_or_ambiguous_state_needs_a_fresh_decision(change):
    agent, task, ctx, ref = saved("local-files")
    write = ctx.observations[-1]
    data = write.payload["data"]
    if change == "goal":
        task.goal += " Also include a packing procedure."
    elif change == "human":
        ctx.messages.append(Message(message_id="amend", sender="human", scope_id=task.scope_id,
                                    content="The assignment has changed. Include the satellite desk."))
    elif change == "policy":
        data["validated_proposal_audit"]["evidence_policy_fingerprint"] = "0" * 64
    elif change == "source":
        data["validated_proposal_audit"]["source_fingerprint"] = "0" * 64
    elif change == "wrong_path":
        data["path"] = "foreign.md"
    elif change == "multiple_paths":
        other = write.model_copy(deep=True)
        other.payload["data"]["path"] = "other.md"
        ctx.observations.append(other)
    elif change in {"foreign_export", "two_refs"}:
        event = exported(ref)
        if change == "foreign_export":
            event.payload["data"]["paths"] = ["foreign.md"]
        else:
            event.payload["artifact_refs"].append(ref.model_copy(update={"version": ref.version + 1}).model_dump())
        ctx.observations.append(event)
    elif change == "deleted":
        event = write.model_copy(deep=True)
        event.payload["data"] = {"tool_name": "files.delete", "path": "research.md"}
        ctx.observations.append(event)
    else:
        data["sha256"] = "0" * 64
    reply, calls = step(agent, task, ctx)
    assert calls > 0 and reply.kind not in {"tool", "submit"}


def test_partial_write_uses_its_receipt_handoff_instead_of_model_completion_state():
    agent, task, ctx, ref = saved("design-brief")
    data = ctx.observations[-1].payload["data"]
    handoff = data["validated_handoff"]
    criterion = handoff["addressed_criteria"].pop()
    handoff.update(status="partial", gaps=[{"criterion": criterion, "reason": "Example missing.",
                   "next_action": "Add the missing boundary example."}])
    ctx.resume_state["handoff"] = {"status": "complete"}
    ctx.observations.append(exported(ref))
    submission, calls = step(agent, task, ctx)
    assert calls == 0 and submission.kind == "submit"
    assert "Partial" in submission.payload.summary and submission.resume_state["handoff"] == handoff


def test_team_report_destination_excludes_inputs_and_never_overwrites_from_write_alias():
    from evo_ma.agents.researcher.local_release import TeamWriteError, prepare_team_write, team_report_paths

    _, task, context, _ = saved("local-files")
    ref = task.inputs[0].model_dump()
    context.observations.append(Observation(request_id="source", type="tool", status="success",
        payload={"data":{"tool_name": "files.read", "path": "notes.txt", "artifact_ref": ref}}))
    task.goal = "Use notes.txt to prepare a notice."
    task.acceptance = []
    assert team_report_paths(task, context) == []
    task.goal += " Deliver the result to notice.md."
    assert team_report_paths(task, context) == ["notice.md"]
    task.goal = "Review the previous notes.txt and update the findings."
    task.acceptance = ["Deliver: notes.txt with the corrected findings."]
    assert team_report_paths(task, context) == ["notes.txt"]
    context.scenario["team_report_paths"] = ["notice.md"]
    args = {"mode":"write"}
    prepare_team_write(args, context)
    assert args == {"path":"notice.md","mode":"create"}
    context.scenario["team_report_paths"] = []
    existing = {"path":"research.md","mode":"write"}
    with pytest.raises(TeamWriteError, match="latest verified"):
        prepare_team_write(existing, context)
    assert existing["mode"] == "write"
    with pytest.raises(TeamWriteError):
        prepare_team_write({"path":"fresh.md","mode":"update"}, context)
