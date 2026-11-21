import hashlib
import json
from pathlib import Path

import pytest

from evo_ma.agents.design_rules import design_conflict, rendered_design_steps, reservation_conflict
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.handoff import HandoffError
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, Observation, TaskInput, ToolResult
from evo_ma.providers import MockModelClient


ROOT = Path(__file__).resolve().parents[2] / "docs/reports/course_final_hkgai"


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("rule", "bad"), [
    ("Emergency laptops are reserved for registered applicants.",
     "For unregistered applicants, whether emergency laptops may be used is an open question."),
    ("Priority seats are restricted to permit holders.", "Anyone can use priority seats."),
    ("Lab keys are available only to members.", "Nonmembers may receive lab keys."),
    ("Mentoring appointments are reserved for trainees.",
     "For non-trainees, whether mentoring appointments may be booked is an explicit assumption."),
])
def test_an_explicit_eligibility_rule_cannot_be_reopened(rule, bad):
    assert reservation_conflict(rule, bad) == rule.rstrip(".")


@pytest.mark.parametrize(("rule", "step"), [
    ("Priority seats are restricted to permit holders.",
     "Check if the visitor holds a permit. The order for assigning priority seats is unspecified."),
    ("Priority seats are restricted to permit holders.",
     "Anyone can use priority seats if they hold a permit."),
    ("Emergency laptops are reserved for registered applicants.",
     "Unregistered applicants may not use emergency laptops. Whether they can use general laptops is unclear."),
    ("Mentoring appointments are reserved for trainees.",
     "For non-trainees, direct requests elsewhere. Whether trainees may choose a mentor is unspecified."),
    ("Lab keys are available only to members, unless the supervisor grants a waiver.",
     "Nonmembers may receive lab keys with the supervisor's approval."),
    ("The desk ordering policy is unknown.", "Whether nonmembers may use the desk is an open question."),
])
def test_ordering_unrelated_resources_qualifiers_and_denials_remain_valid(rule, step):
    assert reservation_conflict(rule, step) is None


def test_replay_exact_false_pass_and_check_control_design_without_another_model_call():
    folder = ROOT / "continuous/design-brief/review-generated/step-01"
    p = load(folder / "public/input.json")
    task = TaskInput.model_validate(p["task"])
    ctx = AgentContext.model_validate(p["context"])
    archived = load(folder / "final.json")["reply"]
    assert archived["payload"]["verdict"] == "pass"
    assert task.inputs[0].sha256 == "a1aefd99c112ddfcccc27e78ac01b74baa78d082603c341b84483307d9d2feee"
    prior_responses = [load(path)["content"] for path in sorted(folder.glob("call-??-result.json"))]
    model = MockModelClient(prior_responses)
    reviewer = ReviewerAgentV4(source_mode="local_only", temporal_policy=TemporalPolicy(p["as_of"]))
    replay = reviewer.step(task, ctx, AgentServices(model=model))
    assert replay.payload.verdict == "changes_requested" and model.calls == 2
    issue, = replay.payload.issues
    assert issue.observed.startswith("Step 4:") and issue.observed in ctx.observations[0].payload["data"]["text"]
    assert set(issue.evidence_event_ids) == {"review-generated-event", "task-input-b70949215242d077d1c796ed"}

    proposed = load(ROOT / "continuous/design-brief/researcher/final.json")["reply"]["resume_state"]["handoff"]
    with pytest.raises(HandoffError, match="Step 4") as error:
        ResearcherAgentV4._check_design(task, proposed)
    assert error.value.reason == "RESERVATION_RELAXED"
    control = (ROOT / "final/design-brief/version-1/research.md").read_text(encoding="utf-8")
    assert design_conflict(task, rendered_design_steps(control)) is None


def test_accepted_fact_only_report_can_release_without_fabricating_a_handoff():
    folder = ROOT / "recovery/s2t2"
    p = load(folder / "export/step-01/public/input.json")
    ctx = AgentContext.model_validate(p["context"])
    task = TaskInput.model_validate(p["task"])
    ref = ArtifactRef.model_validate(load(folder / "version-1/lineage.json")["artifact_ref"])
    assert hashlib.sha256((folder / "version-1/research.md").read_bytes()).hexdigest() == ref.sha256
    assert not ctx.observations[-1].payload["data"].get("validated_handoff")
    agent = ResearcherAgentV4(source_mode="local_only", proposal_audit=True, temporal_policy=TemporalPolicy(p["as_of"]))
    services = AgentServices(model=MockModelClient([]), tool_catalog=["artifacts.export"])
    export = agent.step(task, ctx, services)
    assert export.kind == "tool" and export.payload.tool_name == "artifacts.export"
    result = ToolResult(request_id="actual", ok=True, artifact_refs=[ref], data={"tool_name": "artifacts.export",
        "paths": ["research.md"], "file_sha256": {"research.md": ref.sha256}})
    ctx.observations.append(Observation(type="tool", status="ok", request_id="actual",
        evidence_event_ids=["exported"], payload=result.model_dump(mode="json")))
    submitted = agent.step(task, ctx, services)
    assert submitted.kind == "submit" and submitted.payload.artifact_refs == [ref]
    assert services.model.calls == 0 and "handoff" not in submitted.resume_state


def test_stripping_handoff_from_a_design_write_cannot_unlock_fact_only_export():
    folder = ROOT / "continuous/design-brief/export/step-01/public"
    p = load(folder / "input.json")
    ctx = AgentContext.model_validate(p["context"])
    ctx.observations[-1].payload["data"].pop("validated_handoff")
    agent = ResearcherAgentV4(source_mode="local_only", proposal_audit=True, temporal_policy=TemporalPolicy(p["as_of"]))
    no_answer = MockModelClient([])
    reply = agent.step(TaskInput.model_validate(p["task"]), ctx, AgentServices(model=no_answer, tool_catalog=["artifacts.export"]))
    assert reply.kind == "fail"
