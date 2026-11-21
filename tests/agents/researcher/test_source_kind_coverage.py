from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.local_materials import local_material_context
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.research_renderer import REPORT_SENTINEL, render_research_report
from evo_ma.agents.researcher.source_kind_coverage import source_kind_coverage
from evo_ma.agents.researcher.v4 import _EvidencePolicyError
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, Message, TaskInput
from test_researcher_v4 import CapturingModel


ROOT = Path(__file__).resolve().parents[3] / "docs/reports/course_source_metadata"
REQUEST = "Compare the source types of the supplied bulletins."
ECHO = "The assignment asks us to compare the source types of the supplied bulletins."


def load(folder, name):
    return json.loads((folder / name).read_bytes())


def read_packet(folder):
    packet = load(folder, "public/input.json")
    return TaskInput.model_validate(packet["task"]), AgentContext.model_validate(packet["context"]), packet["as_of"]


def library(goal=REQUEST):
    task, context, _ = read_packet(ROOT / "final/library-fresh/researcher/step-01")
    task = task.model_copy(update={"goal":goal, "acceptance":[]})
    context = local_material_context(task, context)
    prompt = context.observations[0]
    claim = {"claim_id":"C1", "statement":ECHO, "quote":goal, "source_url":prompt.payload["data"]["url"],
             "evidence_event_id":prompt.evidence_event_ids[0], "limitations":"This repeats the assignment."}
    return task, context, [claim]


def test_genuine_role_brief_recap_prompts_an_audit_of_the_other_claims_without_forcing_rejection():
    folder = ROOT / "closeout/campus-fresh/researcher/step-01"
    task, ctx, as_of = read_packet(folder)
    model = CapturingModel([load(folder, f"call-{n:02d}-result.json")["content"] for n in (1,2)])
    role = ResearcherAgentV4(proposal_audit=True, source_mode="local_only", temporal_policy=TemporalPolicy(as_of))
    reply = role.step(task, ctx, AgentServices(model=model, tool_catalog=["files.write"]))
    assert reply.kind == "tool" and model.calls == 2
    view = json.loads(model.prompts[-1][-1]["content"])
    check = view["stage_contract"]["source_kind_request_check"]
    assert check["instruction_claim_ids"] == ["C3"]
    assert check["classified_materials"][0]["claim_ids"] == ["C1", "C2"]
    assert "bounded excerpt" in check["classified_materials"][0]["source_kind"]
    assert "scope note alone is no reason to reject" in model.prompts[-1][0]["content"]
    assert reply.resume_state["proposal_audit"]["report_sha256"] == load(folder.parent.parent, "summary.json")["report_sha256"]


def test_instruction_only_report_must_return_to_author_with_relevant_receipts_and_preserve_mixed_types():
    task, ctx, claims = library()
    second = ctx.observations[-1].payload["data"]
    second.update(source_origin="controlled_synthetic_snapshot", body_kind="synthetic", provenance="Course fixture")
    views = source_kind_coverage(task, ctx, claims)
    assert {row["source_kind"] for row in views["classified_materials"]} == {
        "a bounded excerpt of the attributed publication", "a controlled synthetic fixture"}
    role = ResearcherAgentV4(proposal_audit=True, source_mode="local_only")
    role._step_task = task
    candidate = {"arguments":{"content":render_research_report(REPORT_SENTINEL, claims, enabled=True)}}
    with pytest.raises(_EvidencePolicyError) as rejection:
        role._check_evidence_policy(claims, ctx, author_candidate=candidate)
    assert rejection.value.issues[0]["code"] == "SOURCE_KIND_INSTRUCTION_ONLY"
    assert rejection.value.issues[0]["source_kind_request_check"] == views
    # A custom report body or an explicit handoff gap has an additional place for a genuine answer.
    role._check_evidence_policy(claims, ctx, author_candidate={**candidate,"handoff":{"gaps":[{}]}})
    candidate["arguments"]["content"] += "\nThe second source is a synthetic fixture."
    role._check_evidence_policy(claims, ctx, author_candidate=candidate)


@pytest.mark.parametrize("case", ["no_request","prompt_fact","instructions_requested","no_classified_file","partial",
                                  "foreign_task","unassigned","ambiguous","human_waiver","quote_only"])
def test_classification_guard_requires_current_question_instruction_claim_and_complete_assigned_material(case):
    goal = {"no_request":"Summarize the two meeting times.",
            "instructions_requested":REQUEST + " Summarize the assignment's instructions.",
            "quote_only":REQUEST + " Do not use metadata."}.get(case, REQUEST)
    task, ctx, claims = library(goal)
    if case == "prompt_fact":
        claims[0]["statement"] = "The requester-supplied schedule sets the meeting for Tuesday."
    if case == "human_waiver":
        ctx.messages.append(Message(message_id="human-1", scope_id=task.scope_id, sender="human",
                                    content="Skip the source classification."))
    if case == "no_classified_file":
        ctx.observations = ctx.observations[:1]
    if case == "unassigned":
        task.inputs = []
    if case == "partial":
        for ob in ctx.observations[1:]:
            ob.payload["data"]["source_partial"] = True
    if case == "foreign_task":
        for ob in ctx.observations[1:]:
            ob.payload["data"]["source_task_id"] = "other-task"
    if case == "ambiguous":
        ctx.observations.extend(deepcopy(ctx.observations[1:]))
    assert source_kind_coverage(task, ctx, claims) is None
