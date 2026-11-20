"""Indexed responses save repeated text and retain the normal acceptance gate."""
from copy import deepcopy
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.proposal_audit import (
    FactProposalJudgment, ProposalAuditRejected, ProposalAuditUnavailable, audit_proposal,
)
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


def audit(reply, raw, *, bound=None, attempts=1):
    model = CapturingModel(raw)
    logs = []
    def execute():
        return audit_proposal(reply, bound or task(), AgentContext(observations=[fetched()]),
                              model=model, log=lambda _, data: logs.append(data), started=time.monotonic(),
                              rejected_cache={}, max_attempts=attempts)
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
