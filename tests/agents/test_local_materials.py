"""Exercise both workers with the same scoped source packet and no network tools."""
import hashlib
import json
from pathlib import Path

import pytest

from evo_ma.agents.evidence import source_evidence
from evo_ma.agents.local_materials import local_material_context
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.reviewer.report_registry import report_registry
from evo_ma.agents.reviewer.v2 import _read_evidence
from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, Observation, TaskInput, ToolResult
from evo_ma.providers import MockModelClient


FACT = "Six of the eight sessions met the attendance target."
CRITERION = "Identify the number of sessions meeting the attendance target."
TOOLS = ["files.read", "files.write", "artifacts.export", "search.fetch", "search.query"]


def artifact(name, text):
    return ArtifactRef(artifact_id=name, version=1, sha256=hashlib.sha256(text.encode()).hexdigest(),
                       media_type="text/markdown")


def receipt(event, name, data, refs=()):
    result = ToolResult(request_id=event + "-request", ok=True, data={"tool_name": name, **data},
                        artifact_refs=list(refs))
    return Observation(request_id=result.request_id, evidence_event_ids=[event], type="tool",
                       status="ok", payload=result.model_dump(mode="json"))


def research_task(use_file):
    goal = "Prepare a short attendance brief for the coordinator."
    return TaskInput(run_id="activity-run", task_id="assignment", scope_id="course-team",
                     assigned_agent="researcher", goal=goal if use_file else goal + " " + FACT,
                     inputs=[artifact("minutes", FACT)] if use_file else [], acceptance=[CRITERION])


def act(agent, task, context, raw):
    return agent.step(task, context, AgentServices(model=MockModelClient([raw, raw]), tool_catalog=TOOLS))


@pytest.mark.parametrize("use_file", [False, True])
def test_write_export_submit_and_reviewer_use_original_local_inputs(use_file):
    task = research_task(use_file)
    reads = []
    if use_file:
        reads.append(receipt("read-minutes", "files.read", {"artifact_ref": task.inputs[0].model_dump(),
                             "text": FACT}))
    prepared = local_material_context(task, AgentContext(observations=reads))
    assert prepared == local_material_context(task, prepared)
    sources = source_evidence(prepared)
    source = sources[-1]
    event, = source.evidence_event_ids
    assert source.url.startswith("urn:evoma:" + ("artifact:" if use_file else "prompt:"))
    claim = {"claim_id": "C1", "statement": FACT, "source_url": source.url, "quote": FACT,
             "evidence_event_id": event, "limitations": "Attendance in the supplied scenario."}
    researcher = ResearcherAgentV4(source_mode="local_only")
    written = act(researcher, task, prepared, {"kind": "tool",
        "payload": {"tool_name": "files.write", "arguments": {"path": "research.md", "mode": "create",
                   "content": "{{research_report}}"}}, "resume_state": {"claims": [claim]}})
    assert written.kind == "tool", written
    body = written.payload.arguments["content"]
    assert source.url in body and ("assigned local artifact" if use_file else "supplied task prompt") in body
    report = artifact("research-report", body)
    work = prepared.model_copy(deep=True)
    work.observations.append(receipt("write", "files.write", {"path": "research.md", "sha256": report.sha256,
                                     "validated_claims": written.resume_state["claims"]}))
    export = act(researcher, task, work, {"kind": "tool",
                 "payload": {"tool_name": "artifacts.export", "arguments": {"paths": ["research.md"]}}})
    assert export.kind == "tool", export
    work.observations.append(receipt("export", "artifacts.export",
        {"paths": ["research.md"], "file_sha256": {"research.md": report.sha256}}, [report]))
    submission = act(researcher, task, work, {"kind": "submit", "payload": {
        "result_type": "research", "summary": "Attendance brief.", "artifact_refs": [report.model_dump()],
        "evidence_event_ids": [event, "export"]}})
    assert submission.kind == "submit", submission

    review = task.model_copy(update={"assigned_agent": "reviewer", "task_kind": "review", "inputs": [report],
                             "goal": "Verify the attendance brief.", "task_id": "review"})
    review_context = prepared.model_copy(deep=True)
    review_context.observations.append(receipt("review-read", "files.read",
        {"artifact_ref": report.model_dump(), "text": body, "path": "research.md"}))
    assert report_registry(review, local_material_context(review, review_context))["status"] == "ready"
    evidence = [event, "review-read"]
    verdict = act(ReviewerAgentV4(source_mode="local_only", quote_preflight=False), review, review_context,
        {"task_id": "review", "kind": "submit", "payload": {"result_type": "review",
         "summary": "Checked the exact brief against the course materials.", "verdict": "pass",
         "reviewed_artifacts": [report.model_dump()], "evidence_event_ids": evidence,
         "artifact_refs": [], "issues": []}, "resume_state": {
         "review_checks": [{"criterion": CRITERION, "assessment": "supported",
            "rationale": "Six of eight matches the supplied attendance result.",
            "counterevidence": "Checked denominator and scope against the local materials.",
            "evidence_event_ids": evidence}],
         "citation_checks": [{"report_claim_id": "C1", "assessment": "supported",
             "reason": "The exact local passage establishes the reported count."}]}})
    assert verdict.payload.verdict == "pass", verdict


@pytest.mark.parametrize("problem", ["tampered", "wrong_version", "truncated", "no_event", "wrong_run", "web"])
def test_disallowed_or_incomplete_material_does_not_enter_source_registry(problem):
    task = research_task(True)
    source = receipt("read-minutes", "files.read", {"artifact_ref": task.inputs[0].model_dump(), "text": FACT})
    if problem == "tampered":
        source.payload["data"]["text"] += " Changed."
    elif problem == "wrong_version":
        source.payload["data"]["artifact_ref"]["version"] = 2
    elif problem == "truncated":
        source.payload["truncated"] = True
    elif problem == "no_event":
        source.evidence_event_ids = []
    elif problem == "wrong_run":
        source = local_material_context(task, AgentContext(observations=[source])).observations[-1]
        task = task.model_copy(update={"run_id": "another-run"})
    else:
        source = receipt("live", "search.fetch", {"url": "https://example.org/attendance",
                         "text": FACT, "status": "fetched", "source_id": "web"})
    eligible = source_evidence(local_material_context(task, AgentContext(observations=[source])))
    assert len(eligible) == 1 and eligible[0].text == task.goal


@pytest.mark.parametrize("name", ["search.query", "search.fetch"])
def test_web_tool_is_unavailable_even_if_in_gateway_catalog(name):
    args = {"query": "attendance"} if name == "search.query" else {"url": "https://example.org/attendance"}
    reply = act(ResearcherAgentV4(source_mode="local_only"), research_task(False), AgentContext(),
                {"kind": "tool", "payload": {"tool_name": name, "arguments": args}})
    assert reply.kind == "fail" and reply.payload.recoverable


def test_missing_material_can_trigger_focused_local_clarification():
    task = research_task(False)
    task.goal = "Calculate the attendance rate for the event."
    reply = act(ResearcherAgentV4(source_mode="local_only"), task, AgentContext(),
                {"kind": "ask_human", "payload": {"question_type": "clarification", "options": [],
                 "question": "How many were registered and how many attended?"}})
    assert reply.kind == "ask_human", reply


@pytest.mark.parametrize("attempt", [1, 2])
def test_recorded_missing_attachment_submissions_become_clarifications(attempt):
    folder = (Path(__file__).resolve().parents[2] / "docs/reports/course_final_hkgai/rehearsal/missing-file"
              / "researcher/step-01")
    packet = json.loads((folder / "public/input.json").read_text(encoding="utf-8"))
    recorded = json.loads((folder / f"call-{attempt:02}-result.json").read_text(encoding="utf-8"))["content"]
    agent = ResearcherAgentV4(source_mode="local_only", proposal_audit=True)
    task, ctx = TaskInput.model_validate(packet["task"]), AgentContext.model_validate(packet["context"])
    reply = act(agent, task, ctx, recorded)
    assert reply.kind == "ask_human" and reply.payload.question_type == "clarification"
    assert "attachment" in reply.payload.question.lower() and "claims" not in reply.resume_state


@pytest.mark.parametrize("origin_key", ["origin", "source_origin"])
def test_file_metadata_and_provenance_remain_visible_in_the_local_record(origin_key):
    task = research_task(True)
    ctx = AgentContext(observations=[receipt("minutes", "files.read", {"text": FACT,
        "artifact_ref": task.inputs[0].model_dump(), "citation_url": "https://example.org/attendance",
        "published_at": "2026-10-13", origin_key: "course packet", "source_partial": True})])
    local = local_material_context(task, ctx)
    source = source_evidence(local)[1]
    assert source.url == "https://example.org/attendance" and source.partial
    assert source.evidence_event_ids == {"minutes"} and ("published_at", "2026-10-13") in source.date_metadata
    assert local.observations[1].payload["data"]["source_origin"] == "course packet"
    assert "search.fetch" not in json.dumps(local.model_dump())


def test_author_rebuilds_its_own_prompt_after_assignment_changes():
    task = research_task(False)
    stale = local_material_context(task, AgentContext())
    amended = task.model_copy(update={"goal": "The attendance target was superseded."})
    fresh = source_evidence(local_material_context(amended, stale))
    assert len(fresh) == 1 and fresh[0].text == amended.goal
    assert fresh[0].url != source_evidence(stale)[0].url


def test_handoff_cannot_use_the_report_itself_with_a_different_artifact_name():
    task = research_task(True)
    supplied = receipt("read-minutes", "files.read", {"artifact_ref": task.inputs[0].model_dump(), "text": FACT})
    handed_off = local_material_context(task, AgentContext(observations=[supplied]))
    review = task.model_copy(update={"assigned_agent": "reviewer", "task_id": "review",
                                     "inputs": [artifact("renamed-report", FACT)]})
    bound = local_material_context(review, handed_off)
    assert len(source_evidence(bound)) == 1 and source_evidence(bound)[0].text == task.goal
    review_with_own_source = review.model_copy(update={"task_id": task.task_id})
    assert source_evidence(local_material_context(review_with_own_source, handed_off)) == []


@pytest.mark.parametrize("defect", ["malformed_ref", "mismatched_body", "conflicting_refs", "bad_result",
                                   "wrong_tool", "reported_hash", "raw_truncated"])
def test_malformed_read_cannot_establish_a_reviewer_read_or_author_source(defect):
    task = research_task(True)
    raw = receipt("file", "files.read", {"artifact_ref": task.inputs[0].model_dump(), "text": FACT})
    data = raw.payload["data"]
    if defect == "malformed_ref":
        data["artifact_ref"] = {"version": "invalid"}
    elif defect == "mismatched_body":
        data["text"] += " extra bytes"
    elif defect == "conflicting_refs":
        raw.payload["artifact_refs"] = [artifact("other", FACT).model_dump()]
    elif defect == "bad_result":
        raw.payload["ok"] = "yes"
    elif defect == "reported_hash":
        data["sha256"] = "0" * 64
    elif defect == "raw_truncated":
        data["raw_truncated"] = True
    else:
        data["tool_name"] = "code.test"
    original = AgentContext(observations=[raw])
    assert len(source_evidence(local_material_context(task, original))) == 1
    reviewer_task = task.model_copy(update={"assigned_agent": "reviewer", "task_id": "review"})
    reads, complete = _read_evidence(task.inputs, local_material_context(reviewer_task, original))
    assert reads == [] and not complete


def test_local_ref_in_result_envelope_preserves_read_hash_and_event_ids():
    task = research_task(True)
    raw = receipt("bound", "files.read", {"text": FACT}, task.inputs)
    ctx = AgentContext(observations=[raw])
    source = source_evidence(local_material_context(task, ctx))[-1]
    assert source.text == FACT and source.evidence_event_ids == {"bound"}
    review = task.model_copy(update={"assigned_agent": "reviewer", "task_id": "review"})
    reads, complete = _read_evidence(review.inputs, local_material_context(review, ctx))
    assert len(reads) == len(complete) == 1


def test_prompt_only_procedure_and_boundary_cases_reach_the_rendered_handoff():
    rule = "If the main desk is occupied, use the spare desk. Otherwise use the main desk."
    task = research_task(False)
    task.goal = rule + " Give an ordered decision procedure and two examples. No code is requested."
    task.acceptance = ["Provide a procedure.", "Give two concrete examples."]
    ctx = local_material_context(task, AgentContext())
    source, = source_evidence(ctx)
    event, = source.evidence_event_ids
    steps = ["C1: Check if the main desk is occupied.", "C1: If occupied use the spare; otherwise use the main desk."]
    examples = ["Main desk occupied: use the spare desk.", "Main desk empty: use the main desk."]
    proposal = {"kind": "tool", "payload": {"tool_name": "files.write", "arguments": {
        "path": "research.md", "mode": "create", "content": "{{research_report}}"}},
        "resume_state": {"claims": [{"claim_id": "C1", "statement": rule, "quote": rule,
        "source_url": source.url, "evidence_event_id": event, "limitations": "Applies to this exercise."}],
        "handoff": {"status": "complete", "addressed_criteria": task.acceptance, "gaps": [],
                    "implementation_steps": steps, "test_ideas": examples}}}
    reply = act(ResearcherAgentV4(source_mode="local_only"), task, ctx, proposal)
    assert reply.kind == "tool", reply
    output = reply.payload.arguments["content"]
    assert all(item in output for item in steps + examples) and "not executed" in output
