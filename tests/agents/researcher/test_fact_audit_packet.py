"""Indexed responses save repeated text and retain the normal acceptance gate."""
from copy import deepcopy
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.proposal_audit import (
    FactProposalJudgment, LocalStepJudgment, ProposalAuditRejected, ProposalAuditUnavailable,
    _actionable_partial_review, _expand_fact_pointers, _issue_claim_anchors, audit_proposal,
)
from evo_ma.agents.quote_entailment import statement_fragments
from evo_ma.contracts import AgentContext, TaskInput, canonical_json
from test_proposal_audit import judgment
from test_researcher_v2 import claim, fetched, task
from test_researcher_v4 import CapturingModel


def packet():
    first = "The supplier can keep the parcel or return it."
    second = "The latter option avoids storage fees."
    claims = [claim(claim_id="C1", statement=first, quote=first),
              claim(claim_id="C2", statement=second, quote=first + " " + second)]
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content": first + "\n" + second}),
                            resume_state={"claims": claims})
    result = judgment(statement=first, quote=first)
    result["claim_checks"].extend(judgment(statement=second, quote=second)["claim_checks"])
    for entry, item in zip(result["claim_checks"], claims):
        entry["claim_id"] = item["claim_id"]
        entry.pop("support_excerpt")
        entry["support_part_index"] = 0
        for index, part in enumerate(entry["assertion_checks"]):
            part.pop("statement_part")
            part["part_index"] = index
    return reply, result


def audit(reply, raw, *, bound=None, attempts=1, local=False):
    model = CapturingModel(raw)
    logs = []
    def execute():
        return audit_proposal(reply, bound or task(), AgentContext(observations=[fetched()]),
                              model=model, log=lambda _, data: logs.append(data), started=time.monotonic(),
                              rejected_cache={}, max_attempts=attempts, local_materials=local)
    return execute, model, logs


def test_index_selection_expands_to_same_literal_witness_and_canonical_checks():
    reply, raw = packet()
    FactProposalJudgment.model_validate(raw)
    execute, model, logs = audit(reply, [raw])
    assert execute()["verdict"] == "pass" and model.calls == 1
    log = logs[-1]
    view = json.loads(model.prompts[0][1]["content"])
    assert view["proposed_report"] == log["audit_input"]["proposed_report"]
    assert log["raw_judgment"] == raw and log["wire_format"] == "ResearchProposalAuditFactPacketV1"
    assert log["judgment"]["claim_checks"][1]["support_excerpt"] == reply.resume_state["claims"][1]["statement"]
    assert "citation_pairs" not in view and "context" not in view
    assert all("statement_part" in part for c in log["judgment"]["claim_checks"] for part in c["assertion_checks"])


def test_local_steps_still_check_each_obligation_with_indexed_claims():
    reply, good = packet()
    reply.resume_state["handoff"] = {"implementation_steps": ["Report the supplier's options."]}
    good["step_checks"] = judgment(steps=1)["step_checks"]
    LocalStepJudgment.model_validate(good)
    bad = deepcopy(good)
    bad["step_checks"][0]["preconditions"] = [{"condition": "The parcel is known to be returnable.",
        "status": "guaranteed", "task_quote": None, "report_branch_quote": None}]
    execute, model, logs = audit(reply, [bad, good], attempts=2, local=True)
    assert execute()["verdict"] == "pass"
    diagnostic = logs[0]["validation_diagnostic"]
    assert diagnostic["errors"][0]["path"] == ["step_checks", 0, "preconditions", 0]
    assert diagnostic["reason"] == "PRECONDITION_TASK_BINDING"
    assert logs[-1]["wire_format"] == "ResearchProposalAuditLocalStepsV1"
    assert "premise_claim_ids" in model.prompts[0][0]["content"]
    assert "There are no structured implementation steps" not in model.prompts[0][0]["content"]
    for bad_step in ([], [{**good["step_checks"][0], "counterexample_found": True}]):
        execute, _, _ = audit(reply, [{**good, "step_checks": bad_step}], local=True)
        with pytest.raises(ProposalAuditUnavailable):
            execute()


def test_incomplete_local_audit_only_recovers_the_adversely_checked_claim():
    reply, raw = rework_packet()
    claims = reply.resume_state["claims"]
    catalog = [{"claim_id": row["claim_id"], "statement_parts": statement_fragments(row["statement"])} for row in claims]
    canonical = _expand_fact_pointers(raw, catalog, _issue_claim_anchors(claims, reply.payload.arguments["content"]))
    assert canonical["criterion_checks"][0]["assessment"] == "supported"
    issue = canonical["issues"][0]
    result = _actionable_partial_review(canonical, reply, task())
    assert result["issues"] == [issue] and result["verdict"] == "revise"
    for bad in ({**canonical, "verdict": "pass"},
                {**canonical, "issues": [{**issue, "report_excerpt": claims[0]["statement"]}]},
                {**canonical, "issues": [{**issue, "criterion": "An invented condition."}]}):
        assert _actionable_partial_review(bad, reply, task()) is None


def test_one_local_repair_identifies_wrong_index_source_excerpt_and_task_basis_together():
    reply, good = packet()
    instruction = "Identify the available parcel choices in the handoff."
    reply.resume_state["handoff"] = {"implementation_steps": [instruction]}
    good["step_checks"] = judgment(steps=1)["step_checks"]
    bad = deepcopy(good)
    parts = bad["claim_checks"][1]["assertion_checks"]
    parts[0]["quote_excerpt"] = "The supplier says this"
    parts.append({**parts[-1], "part_index": len(parts)})
    bad["step_checks"][0]["task_basis_quote"] = instruction
    execute, model, logs = audit(reply, [bad, good], attempts=2, local=True)
    assert execute()["verdict"] == "pass"
    hints = logs[0]["validation_diagnostic"]["binding_hints"]
    assert hints[0] == {"path": ["claim_checks", 1, "assertion_checks"], "claim_id": "C2",
                         "expected_part_indices": list(range(len(parts) - 1))}
    assert any(h["path"] == ["claim_checks", 1, "assertion_checks", 0, "quote_excerpt"] for h in hints)
    assert any(h["path"] == ["step_checks", 0, "task_basis_quote"] for h in hints)
    sent = json.loads(model.prompts[0][1]["content"])
    assert sent["required_check_rows"]["part_indices_by_claim"]["C2"] == hints[0]["expected_part_indices"]
    assert logs[1]["repair_input"]["diagnostic"]["binding_hints"] == hints
    execute, _, _ = audit(reply, [bad, bad], attempts=2, local=True)
    with pytest.raises(ProposalAuditUnavailable):
        execute()


def test_archive_misdirected_issue_requires_critic_to_select_the_actual_adverse_step():
    path = (Path(__file__).resolve().parents[3] / "docs/reports/course_internal_audit"
            / "verified/campus-error/researcher/final.json")
    events = json.loads(path.read_text(encoding="utf-8"))["events"]
    saved = next(event["data"] for event in events if "raw_judgment" in event.get("data", {}))
    inputs, original = saved["audit_input"], saved["raw_judgment"]
    report = inputs["proposed_report"]
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content": report["content"]}),
                            resume_state={"claims": report["claims"], "handoff": report["handoff"]})
    bound = TaskInput.model_validate(inputs["task"])
    corrected = deepcopy(original)
    corrected["issues"][0]["report_excerpt"] = {"step_index": 0}
    execute, model, logs = audit(reply, [original, corrected], bound=bound, attempts=2, local=True)
    with pytest.raises(ProposalAuditRejected) as outcome:
        execute()
    assert logs[0]["validation_diagnostic"]["reason"] == "ISSUE_TARGET_BINDING"
    assert json.loads(model.prompts[0][1]["content"])["issue_step_indices"] == [0]
    assert outcome.value.judgment["issues"][0]["report_excerpt"] == report["handoff"]["implementation_steps"][0]
    execute, _, _ = audit(reply, [original, original], bound=bound, attempts=2, local=True)
    with pytest.raises(ProposalAuditUnavailable):
        execute()


def test_recorded_critic_cannot_instruct_author_to_falsify_the_kind_of_the_source():
    folder = (Path(__file__).resolve().parents[3] / "docs/reports/course_internal_audit"
              / "delivery/campus-fresh/researcher/step-01")
    packet = json.loads((folder / "public/input.json").read_text(encoding="utf-8"))
    events = json.loads((folder / "final.json").read_text(encoding="utf-8"))["events"]
    saved = next(event["data"] for event in events if "raw_judgment" in event.get("data", {}))
    report = saved["audit_input"]["proposed_report"]
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content": report["content"]}),
                            resume_state={"claims": report["claims"], "handoff": report["handoff"]})
    task_input = TaskInput.model_validate(packet["task"])
    context = AgentContext.model_validate(packet["context"])
    model = CapturingModel([deepcopy(saved["raw_judgment"]), deepcopy(saved["raw_judgment"])])
    logs = []
    with pytest.raises(ProposalAuditUnavailable):
        audit_proposal(reply, task_input, context, model=model, log=lambda _, data: logs.append(data),
                       started=time.monotonic(), rejected_cache={}, local_materials=True)
    contract = json.loads(model.prompts[0][1]["content"])["stage_contract"]["source_kinds"]
    assert {tuple(s["claim_ids"]): s["kind"] for s in contract} == {
        ("C1", "C2"): "a bounded excerpt of the attributed publication",
        ("C3",): "assignment text; defines the request"}
    assert len(logs) == 2 and all(r["validation_diagnostic"]["reason"] == "CORRECTION_SOURCE_KIND" for r in logs)


@pytest.mark.parametrize("selection,expected", [(0, False), (1, True), (2, True), (9, False), (True, False)])
def test_multiple_steps_only_resolve_the_selected_current_adverse_step(selection, expected):
    reply, raw = packet()
    steps = ["List the options.", "Assume return is mandatory.", "Assume all returns are unlimited."]
    reply.resume_state["handoff"] = {"implementation_steps": steps}
    reply.payload.arguments["content"] += "\n" + "\n".join(steps)
    rows = judgment(steps=3)["step_checks"]
    for row in rows[1:]:
        row.update(assessment="revise", counterexample_found=True)
    raw.update(verdict="revise", step_checks=rows, issues=[{**judgment(verdict="revise")["issues"][0],
               "report_excerpt": {"step_index": selection}}])
    execute, _, _ = audit(reply, [raw], local=True)
    if expected:
        with pytest.raises(ProposalAuditRejected) as outcome:
            execute()
        assert outcome.value.judgment["issues"][0]["report_excerpt"] == steps[selection]
    else:
        with pytest.raises(ProposalAuditUnavailable):
            execute()


@pytest.mark.parametrize("change", ["missing_part", "invented_part", "bool_index", "unknown_claim",
                                    "cross_claim_quote", "bad_support_index", "mixed_pointer"])
def test_invalid_indexed_evidence_cannot_approve(change):
    reply, raw = packet()
    check = raw["claim_checks"][0]
    part = check["assertion_checks"][0]
    if change == "missing_part":
        check["assertion_checks"].pop()
    elif change == "invented_part":
        part["part_index"] = 99
    elif change == "bool_index":
        part["part_index"] = False
    elif change == "unknown_claim":
        check["claim_id"] = "outside"
    elif change == "cross_claim_quote":
        part["quote_excerpt"] = "The latter option avoids storage fees."
    elif change == "bad_support_index":
        check["support_part_index"] = 10
    else:
        part["statement_part"] = reply.resume_state["claims"][0]["statement"]
    execute, _, _ = audit(reply, [raw])
    with pytest.raises(ProposalAuditUnavailable, match="INVALID_JUDGMENT"):
        execute()


def test_malformed_indexed_judgment_cannot_repair_a_grounded_negative_into_pass():
    reply, good = packet()
    bad = deepcopy(good)
    bad["claim_checks"][0]["assertion_checks"][0].update(assessment="insufficient", quote_excerpt=None)
    execute, model, logs = audit(reply, [bad, good], attempts=2)
    with pytest.raises(ProposalAuditUnavailable, match="INVALID_JUDGMENT"):
        execute()
    assert model.calls == 2 and logs[-1]["repair_input"]["prior_adverse_signals"]


def rework_packet():
    reply, raw = packet()
    missing = reply.resume_state["claims"][1]["statement"]
    reply.resume_state["claims"][1]["quote"] = "Different return policies are available."
    bad = raw["claim_checks"][1]
    for part in bad["assertion_checks"]:
        part.update(assessment="insufficient", quote_excerpt=None, rationale="No storage-fee reason is attached.")
    bad.update(assessment="insufficient", quote_coverage="none", support_part_index=None, uncovered_excerpt=missing)
    raw.update(verdict="revise", issues=[{"criterion": task().goal, "report_excerpt": missing,
        "problem": "The fee consequence lacks attached evidence.", "correction": "Attach the applicable fee provision.",
        "counterexample_or_check": "The supplied policy could hold even with a charge on return."}])
    return reply, raw


@pytest.mark.parametrize("use_claim_pointer", [False, True])
def test_indexed_semantic_rejection_returns_specific_rework_without_a_second_call(use_claim_pointer):
    reply, raw = rework_packet()
    expected = deepcopy(raw["issues"])
    if use_claim_pointer:
        raw["issues"][0]["report_excerpt"] = {"claim_id": "C2"}
    FactProposalJudgment.model_validate(raw)
    execute, model, logs = audit(reply, [raw])
    with pytest.raises(ProposalAuditRejected) as rejected:
        execute()
    assert model.calls == 1 and logs[-1]["verdict"] == "revise"
    assert rejected.value.repair_data()["issues"] == expected
    assert logs[-1]["raw_judgment"]["issues"] == raw["issues"]
    assert json.loads(model.prompts[0][1]["content"])["issue_claim_ids"] == ["C1", "C2"]


@pytest.mark.parametrize("reference", [
    {"claim_id": "C8"}, {"claim_id": ["C1", "C2"]}, {"claim_id": "C2", "other": "C1"},
    {"claim_id": "C1 … C2"}, "@claim:C2", "The supplier … avoids storage fees.",
])
def test_claim_issue_anchor_never_guesses_at_invalid_or_merged_references(reference):
    reply, raw = rework_packet()
    raw["issues"][0]["report_excerpt"] = reference
    execute, _, records = audit(reply, [raw])
    with pytest.raises(ProposalAuditUnavailable, match="INVALID_JUDGMENT"):
        execute()
    assert records[-1]["verdict"] == "unavailable"


@pytest.mark.parametrize("mutation", ["repeated_in_body", "missing_from_body", "foreign_criterion", "pass_with_issue"])
def test_claim_issue_anchor_retains_report_task_and_verdict_binding(mutation):
    reply, raw = rework_packet()
    raw["issues"][0]["report_excerpt"] = {"claim_id": "C2"}
    statement = reply.resume_state["claims"][1]["statement"]
    if mutation == "repeated_in_body":
        reply.payload.arguments["content"] += "\n" + statement
    elif mutation == "missing_from_body":
        reply.payload.arguments["content"] = reply.payload.arguments["content"].replace(statement, "")
    elif mutation == "foreign_criterion":
        raw["issues"][0]["criterion"] = "An unrelated criterion."
    else:
        raw["verdict"] = "pass"
    execute, _, _ = audit(reply, [raw])
    with pytest.raises(ProposalAuditUnavailable, match="INVALID_JUDGMENT"):
        execute()


def test_separate_issues_can_select_separate_current_statements():
    reply, raw = rework_packet()
    raw["issues"][0]["report_excerpt"] = {"claim_id": "C2"}
    raw["issues"].append({**raw["issues"][0], "report_excerpt": {"claim_id": "C1"}})
    execute, _, _ = audit(reply, [raw])
    with pytest.raises(ProposalAuditRejected) as rejected:
        execute()
    assert [i["report_excerpt"] for i in rejected.value.judgment["issues"]] == [
        c["statement"] for c in reversed(reply.resume_state["claims"])]


def test_two_archived_spliced_issues_remain_invalid_without_an_explicit_selection():
    path = (Path(__file__).resolve().parents[3] / "docs/reports/role_b_python_acceptance_20261120"
            / "trial-2-followup/live")
    request = json.loads((path / "call-03-request.json").read_text(encoding="utf8"))
    full = json.loads(request["messages"][1]["content"])
    report = full["proposed_report"]
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content": report["content"]}),
                            resume_state={"claims": report["claims"], "handoff": report["handoff"]})
    raw = [json.loads((path / f"call-0{n}-result.json").read_text(encoding="utf8"))["result"]["content"]
           for n in (3, 4)]
    execute, _, records = audit(reply, raw, bound=TaskInput.model_validate(full["task"]), attempts=2)
    with pytest.raises(ProposalAuditUnavailable, match="INVALID_JUDGMENT"):
        execute()
    assert len(records) == 2 and all(rec["validation_diagnostic"]["reason"] == "ISSUE_BINDING" for rec in records)


def test_archived_exhausted_audit_uses_shorter_wire_with_every_original_part_and_quote():
    path = Path(__file__).resolve().parents[3] / "docs/reports/role_b_v44/python/results/author/call-02-request.json"
    old = json.loads(path.read_text(encoding="utf8"))
    full = json.loads(old["messages"][-1]["content"])
    report = full["proposed_report"]
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content": report["content"]}),
                            resume_state={"claims": report["claims"], "handoff": report["handoff"]})
    execute, model, _ = audit(reply, [{}], bound=TaskInput.model_validate(full["task"]))
    with pytest.raises(ProposalAuditUnavailable, match="INVALID_JUDGMENT"):
        execute()
    messages = model.prompts[0]
    sent = json.loads(messages[1]["content"])
    assert sent["proposed_report"] == report and sent["claim_fragment_catalog"] == full["claim_fragment_catalog"]
    old_bytes = len(canonical_json([old["messages"], old["schema"]]).encode())
    new_bytes = len(canonical_json([messages, FactProposalJudgment.model_json_schema()]).encode())
    assert new_bytes < old_bytes * .75
