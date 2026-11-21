from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.researcher.proposal_audit import ProposalAuditRejected, ProposalAuditUnavailable
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.providers import MockModelClient
from test_fact_audit_packet import audit, packet


def confirmation(decision="approve_after_recheck"):
    return {"decision":decision, "rationale":"The passage supports both assignments.",
            "blocking_criterion":None, "issue":None}


def inputs():
    reply, first = packet()
    first["verdict"] = "revise"
    return reply, first


def test_explicit_second_verdict_retains_complete_original_support_rows():
    reply, first = inputs()
    call, model, events = audit(reply, [first, confirmation()], attempts=2, local=True)
    assert call()["verdict"] == "pass" and model.calls == 2
    assert events[0]["error"] == "INVALID_JUDGMENT"
    final = events[1]
    assert final["confirmed_original_judgment_sha256"] and final["raw_judgment"] == confirmation()
    assert final["judgment"]["report_checks"] == first["report_checks"]
    assert final["judgment"]["criterion_checks"] == first["criterion_checks"]
    assert [r["support_excerpt"] for r in final["judgment"]["claim_checks"]] == [
        c["assertion_checks"][0]["quote_excerpt"] for c in first["claim_checks"]]


def test_actual_hkgai_multicriterion_confirmation_authorizes_only_the_recorded_report():
    archive = (Path(__file__).resolve().parents[3]
               / "docs/reports/course_internal_audit/verified/campus-good/researcher")
    packet = json.loads((archive / "public/input.json").read_bytes())
    answers = [json.loads((archive / f"call-{n:02d}-result.json").read_bytes())["content"] for n in (1, 2, 3)]
    assert len(answers[2]["rationale"]) == 544
    model = MockModelClient(answers)
    role = ResearcherAgentV4(proposal_audit=True, cache_layout=True, source_mode=packet["source_mode"],
                             temporal_policy=TemporalPolicy(packet["as_of"]))
    result = role.step(TaskInput.model_validate(packet["task"]), AgentContext.model_validate(packet["context"]),
                       AgentServices(model=model, tool_catalog=["files.write"]))
    previous = json.loads((archive / "final.json").read_bytes())
    failed = next(event["data"] for event in previous["events"]
                  if event["event"] == "researcher_proposal_audit" and event["data"].get("error") == "UNCONFIRMED_VERDICT")
    assert result.kind == "tool" and result.payload.tool_name == "files.write"
    assert result.resume_state["proposal_audit"]["report_sha256"] == failed["report_sha256"]
    assert model.calls == 3


def test_independent_veto_must_specify_actual_blocking_criterion_and_literal_repair():
    reply, first = inputs()
    check = {**first["criterion_checks"][0],"assessment":"revise", "coverage":"unresolved",
             "rationale":"The report leaves the reader's decision unspecified."}
    issue = {"criterion":check["criterion"], "report_excerpt":reply.resume_state["claims"][0]["statement"],
             "problem":"The decision is unclear.", "correction":"Name the decision explicitly.",
             "counterexample_or_check":"Could the reader identify the intended choice?"}
    veto = {**confirmation("return_for_revision"), "issue":issue, "blocking_criterion":check}
    call, _, _ = audit(reply, [first, veto], attempts=2, local=True)
    with pytest.raises(ProposalAuditRejected) as rejected:
        call()
    assert rejected.value.judgment["issues"] == [issue]
    veto["issue"] = {**issue, "report_excerpt":"An invented quote."}
    call, _, _ = audit(reply, [first, veto], attempts=2, local=True)
    with pytest.raises(ProposalAuditUnavailable):
        call()


@pytest.mark.parametrize("last", [{"verdict":"pass"}, confirmation("withhold"),
                                   confirmation("return_for_revision"),
                                   {**confirmation(), "rationale":" " * 544},
                                   {**confirmation(), "rationale":"a" * 32769}])
def test_missing_or_contradictory_confirmation_leaves_report_unaccepted(last):
    reply, raw = inputs()
    call, model, _ = audit(reply, [raw,last], attempts=2, local=True)
    with pytest.raises(ProposalAuditUnavailable, match="UNCONFIRMED_VERDICT|RESPONSE_LIMIT") as ex:
        call()
    assert not ex.value.can_retry_draft and model.calls == 2


@pytest.mark.parametrize("mode", ["one_attempt","adverse","missing","legacy","web"])
def test_recheck_is_unavailable_outside_its_complete_unopposed_local_budget(mode):
    reply, first = inputs()
    if mode == "adverse":
        first["report_checks"][0]["assessment"] = "revise"
    if mode == "missing":
        first["claim_checks"].pop()
    if mode == "legacy":
        first["criterion_checks"][0].pop("coverage")
        first["criterion_checks"][0]["assessment"] = "addressed"
    attempts = 1 if mode == "one_attempt" else 2
    call, model, events = audit(reply, [deepcopy(first),confirmation()], attempts=attempts,local=mode!="web")
    with pytest.raises(ProposalAuditUnavailable):
        call()
    assert model.calls == attempts
    assert all("confirmed_original_judgment_sha256" not in e for e in events)
    assert all("Independently decide whether" not in m[0]["content"] for m in model.prompts)


def test_verbose_explanation_cannot_invalidate_an_otherwise_complete_confirmation():
    reply, first = inputs()
    confirmed = {**confirmation(), "rationale": "The source supports the assignments. " * 45}
    call, _, _ = audit(reply, [first, confirmed], attempts=2, local=True)
    assert call()["verdict"] == "pass"


def test_recorded_joint_failure_rechecks_the_corrected_witness_on_original_report():
    archive = (Path(__file__).resolve().parents[3]
               / "docs/reports/course_internal_audit/acceptance/campus-good/researcher")
    packet = json.loads((archive / "public/input.json").read_bytes())
    author, first, prior_retry = [json.loads((archive / f"call-{n:02d}-result.json").read_bytes())["content"]
                                 for n in (1, 2, 3)]
    assert first["verdict"] == prior_retry["verdict"] == "revise"
    # The literal correction is the model's real edit. The new explicit decision is scripted.
    claim = next(row for row in prior_retry["claim_checks"] if row["claim_id"] == "C3")
    part = claim["assertion_checks"][0]
    resolved = {**confirmation(), "witness":{"claim_id":claim["claim_id"], "part_index":0,
                "quote_excerpt":part["quote_excerpt"], "rationale":part["rationale"]}}
    model = MockModelClient([author, first, resolved])
    role = ResearcherAgentV4(proposal_audit=True, cache_layout=True, source_mode=packet["source_mode"],
                             temporal_policy=TemporalPolicy(packet["as_of"]))
    result = role.step(TaskInput.model_validate(packet["task"]), AgentContext.model_validate(packet["context"]),
                       AgentServices(model=model, tool_catalog=["files.write"]))
    assert result.kind == "tool" and result.payload.tool_name == "files.write" and model.calls == 3


@pytest.mark.parametrize("response", ["correct","wrong_part","absent","nonliteral","veto","other_defect"])
def test_joint_repair_binds_one_fresh_witness_and_the_independent_verdict(response):
    reply, raw = inputs()
    claim = raw["claim_checks"][1]
    correct = claim["assertion_checks"][0]["quote_excerpt"]
    claim["assertion_checks"][0]["quote_excerpt"] = "Missing text"
    edit = {"claim_id":claim["claim_id"], "part_index":0,"quote_excerpt":correct,
            "rationale":"This sentence specifies the option and its reason."}
    resolved = {**confirmation(), "witness":edit}
    if response == "other_defect":
        raw["report_checks"].pop()
    if response == "wrong_part":
        edit["part_index"] = 1
    if response == "absent":
        resolved["witness"] = None
    if response == "nonliteral":
        edit["quote_excerpt"] = "A different absent phrase."
    if response == "veto":
        criterion = {**raw["criterion_checks"][0], "assessment":"revise", "coverage":"unresolved",
                     "rationale":"The brief does not identify which option the customer asked for."}
        issue = {"criterion":criterion["criterion"], "report_excerpt":reply.resume_state["claims"][1]["statement"],
                 "problem":"Does not specify the customer choice.", "correction":"Identify that choice.",
                 "counterexample_or_check":"Which choice did the customer request?"}
        resolved.update(decision="return_for_revision", witness=None, blocking_criterion=criterion, issue=issue)
    call, model, events = audit(reply, [raw,resolved], attempts=2, local=True)
    if response == "correct":
        assert call()["verdict"] == "pass"
        result = events[-1]["judgment"]["claim_checks"][1]
        assert result["support_excerpt"] == result["assertion_checks"][0]["quote_excerpt"] == correct
    elif response == "veto":
        with pytest.raises(ProposalAuditRejected) as rejected:
            call()
        assert rejected.value.judgment["issues"] == [issue]
    else:
        with pytest.raises(ProposalAuditUnavailable):
            call()
    assert model.calls == 2
    assert ("Witness target:" in model.prompts[-1][-1]["content"]) == (response != "other_defect")
