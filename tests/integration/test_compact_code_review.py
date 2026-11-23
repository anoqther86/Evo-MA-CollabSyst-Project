"""Malformed code-verdict recovery must preserve the reviewer's decision and exact evidence."""
from copy import deepcopy
import hashlib
import json

import pytest

from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.agents.reviewer.v4 import ReviewerAgentV4
from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, Observation, TaskInput
from evo_ma.providers import MockModelClient


RULE = "Ties keep the original order."
SRC = "def arrange(rows):\n    return sorted(rows, key=lambda row: row[0])\n"


def inputs():
    reads, refs = [], []
    for name, text, kind in (("sort", SRC, "text/x-python"), ("policy", RULE, "text/markdown")):
        ref = ArtifactRef(artifact_id=name, version=2, media_type=kind, sha256=hashlib.sha256(text.encode()).hexdigest())
        refs.append(ref)
        reads.append(obs(name, "files.read", artifact_ref=ref.model_dump(), text=text, sha256=ref.sha256))
    reads.append(obs("test", "code.test", artifact_refs=[r.model_dump() for r in refs], passed=True, exit_code=0,
                     sandbox_verification_id="fresh", tests_run=2, output="test_preserves_ties ... ok\ntest_sort ... ok"))
    return (TaskInput(run_id="r", task_id="q", scope_id="group:r", assigned_agent="reviewer", task_kind="review",
                      goal="Review the current release", inputs=refs, acceptance=["Keep the order of ties."]),
            AgentContext(observations=reads, scenario={"require_reviewed_code": True}))


def obs(key, tool, **data):
    return Observation(type="tool", status="success", request_id=key, evidence_event_ids=["evt-" + key],
                       payload={"request_id": key, "ok": True, "data": {"tool_name": tool, **data}})


ROW = {"criterion": 1, "decision": "pass", "code_id": "C1", "code_excerpt": "sorted(rows, key=lambda row: row[0])",
       "evidence_id": "E1", "evidence_excerpt": RULE, "rationale": "Sorting only by field zero preserves the relative order of ties.",
       "counterexample": "For equal first fields with opposite second-field order, the key remains equal.", "repair": ""}


class ResponseProbe(MockModelClient):
    def __init__(self, responses):
        super().__init__(responses)
        self.prompts = []

    def generate_json(self, messages, schema, budget):
        self.prompts.append((messages, schema))
        return super().generate_json(messages, schema, budget)


def review(task, context, responses):
    model = ResponseProbe(responses)
    agent = ReviewerAgentV4(source_mode="local_only")
    agent.snapshot_tests = True
    reply = agent.step(task, context, AgentServices(model=model, tool_catalog=["files.read", "code.test"]))
    return reply, model


def test_compact_positive_needs_model_and_bound_implementation_reasoning():
    task, context = inputs()
    answer, model = review(task, context, [{}, {"wrong": True}, {"checks": [ROW]}])
    assert answer.kind == "submit" and answer.payload.verdict == "pass" and len(model.prompts) == 3
    assert answer.payload.reviewed_artifacts == task.inputs and set(answer.payload.evidence_event_ids) == {
        "evt-sort", "evt-policy", "evt-test"}
    assert answer.resume_state["review_origin"] == "compact_release_decision"
    assert answer.resume_state["review_checks"][0]["code_excerpt"] == ROW["code_excerpt"]
    messages, schema = model.prompts[-1]
    packet = json.loads(messages[-1]["content"])
    assert len(messages) == 2 and packet["current_code"]["C1"] == SRC and packet["evidence"]["E1"]["text"] == RULE
    assert "receipt_derived_data" not in packet and schema["required"] == ["checks"]


@pytest.mark.parametrize("bad", ["missing", "stale_code", "invented_evidence", "orphan", "raw_count",
                                 "unresolved", "unresolved_prior", "contradicted", "stale_tests"])
def test_malformed_or_adverse_cannot_be_turned_into_acceptance(bad):
    task, context = inputs()
    row = deepcopy(ROW)
    prior = {}
    if bad == "stale_code":
        row["code_excerpt"] = "return sorted(rows, reverse=True)"
    elif bad == "invented_evidence":
        row["evidence_excerpt"] = "Ties must be alphabetized."
    elif bad == "orphan":
        row["criterion"] = 2
    elif bad == "raw_count":
        row.update(evidence_id="E2", evidence_excerpt="tests_run=2")
    elif bad == "unresolved":
        row.update(decision="unresolved", rationale="The required locale is unspecified.")
    elif bad == "unresolved_prior":
        prior = {"payload": {"verdict": "blocked", "issues": ["Unresolved evidence"]}}
    elif bad == "contradicted":
        task.acceptance = ["Use the entire row to break ties."]
        row.update(decision="contradicted", evidence_id="E2", evidence_excerpt="test_sort ... ok",
                   rationale="Rows with equal first fields are never compared on their second field.",
                   counterexample="Rows (1,9), (1,2) retain that order.", repair="Sort by the entire row and test that input.")
    elif bad == "stale_tests":
        context.observations[-1].payload["data"]["artifact_refs"] = [task.inputs[0].model_dump()]
    answer, model = review(task, context, [prior, {}, {"checks": [] if bad == "missing" else [row]}])
    assert answer.kind == "fail" or answer.payload.verdict != "pass"
    if bad == "contradicted":
        assert answer.payload.verdict == "changes_requested" and row["repair"] == answer.payload.issues[0].expected
    if bad == "unresolved_prior":
        assert len(model.prompts) == 2
    if bad == "stale_tests":
        assert not model.prompts


def test_active_human_request_and_nonrelease_do_not_enter_compact_recovery():
    for human in (False, True):
        task, context = inputs()
        if human:
            task, context = apply_human_update(task, context, message_id="new-request", content="Round results first.",
                                               expected_fingerprint=requirement_fingerprint(task, context))
        else:
            context.scenario.clear()
        answer, model = review(task, context, [{}, {}, {"checks": [ROW]}])
        assert answer.kind == "fail" and len(model.prompts) == 2


def test_repair_uses_one_replacement_row_without_regrading_a_bound_criterion():
    task, context = inputs()
    task.acceptance.append("Deliver the policy with the sorting program.")
    context.scenario["review_exports"] = [{"ref": ref.model_dump(), "filename": name, "producer": "coder",
        "task_id": "build"} for ref, name in zip(task.inputs, ["arrange.py", "policy.md"])]
    second = {**ROW, "criterion": 2, "code_id": "D1", "code_excerpt": "@L1", "evidence_id": "E5",
              "evidence_excerpt": "incorrect copy", "rationale": "Both named products are in the current tested set.",
              "counterexample": "Checked the current set for a missing policy file."}
    answer, model = review(task, context, [{}, {}, {"checks": [ROW, second]},
                                           {"checks": [{**second, "evidence_excerpt": "@L1"}]}])
    assert answer.payload.verdict == "pass" and len(model.prompts) == 4
    assert answer.resume_state["review_checks"][1]["evidence_excerpt"] == (
        "Current exported and tested set: arrange.py v2, policy.md v2")
    assert "evidence_excerpt is not bound to E5" in model.prompts[-1][0][0]["content"]


@pytest.mark.parametrize("change,expected", [(False,"changes_requested"), (True,"blocked")])
def test_incorrect_tie_break_must_survive_rebinding_and_produce_actionable_rework(change, expected):
    task, context = inputs()
    task.acceptance = ["Sort ties by the secondary column."]
    correction = "Use the secondary column to order equal first fields and regress on (1,9), (1,2)."
    adverse = {**ROW, "decision": "contradicted", "code_excerpt": "mistyped line", "rationale":
               "Only column zero is included, so the input order can defeat the secondary sort.",
               "repair": correction}
    repaired = {**adverse, "code_excerpt": "@L2"}
    if change:
        repaired.update(decision="pass", repair="")
    answer, _ = review(task, context, [{}, {}, {"checks": [adverse]}, {"checks": [repaired]}])
    assert answer.payload.verdict == expected
    if not change:
        assert answer.payload.issues[0].expected == correction and "evt-sort" in answer.payload.issues[0].evidence_event_ids


@pytest.mark.parametrize("stale", [False, True])
def test_only_current_verified_behavior_is_available_as_a_selectable_anchor(stale):
    task, context = inputs()
    proof = {"status": "passed", "clients": 2, "rounds": 3, "mode": "exclusive",
             "file_hashes": {"arrange.py": task.inputs[0].sha256, "policy.md": task.inputs[1].sha256},
             "observed": [{"stable_merge": True} for _ in range(3)]}
    if stale:
        proof["file_hashes"]["arrange.py"] = "a" * 64
    context.observations[-1].payload["data"]["shared_contention"] = proof
    row = {**ROW, "evidence_id": "E3", "evidence_excerpt": "@L1"}
    answer, model = review(task, context, [{}, {}, {"checks":[row]}])
    assert answer.payload.verdict == ("blocked" if stale else "pass")
    packet = json.loads(model.prompts[2][0][1]["content"])
    assert ("E3" in packet["evidence"]) is not stale


def test_a_bound_defect_reaches_author_even_when_another_criterion_is_still_open():
    task, context = inputs()
    task.acceptance = ["Sort ties by the secondary column.", "Deliver a help page."]
    repair = "Add the secondary key and regress on reversed ties."
    defect = {**ROW, "decision": "contradicted", "repair": repair,
              "rationale": "The key reads only the first field."}
    answer, _ = review(task, context, [{}, {}, {"checks": [defect]}, {"checks": []}])
    assert answer.payload.verdict == "changes_requested" and answer.payload.issues[0].expected == repair
    assert [check["assessment"] for check in answer.resume_state["review_checks"]] == ["contradicted", "insufficient"]
