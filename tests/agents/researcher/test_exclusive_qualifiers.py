import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.exclusive_scope import missing_exclusive_qualifier
from evo_ma.agents.researcher.proposal_audit import ProposalAuditRejected, validate_judgment
from evo_ma.contracts import TaskInput
from test_fact_audit_packet import audit
from test_proposal_audit import judgment
from test_proposal_witness_alignment import proposed
from test_researcher_v2 import task


@pytest.mark.parametrize("claim,quote", [
    ("Refunds issue only after successful delivery.", "Refunds issue after delivery."),
    ("服务仅在正常交接时记账。", "The service records a charge on handover only."),
    ("Tokens are sent after successful registration only.", "Tokens are sent after registration."),
    ("只有审核成功才会登记。", "An entry is recorded after the review."),
    ("A receipt is sent only on successful submission.", "A receipt is sent on successful submission."),
    ("A receipt is sent only on successful submission.", "Submission success is not required for sending receipts."),
    ("The receipt expires only after a successful upload.", "The receipt expires after an upload. Only successful downloads qualify for a refund."),
])
def test_unsupported_necessary_qualification_generates_bound_author_rework(claim, quote):
    raw = judgment(quote=quote, statement=claim)
    outcome = validate_judgment(raw, proposed(claim, quote), task())
    assert outcome["verdict"] == "revise" and outcome["judgment_is_model_based"] is False
    assert outcome["issues"][0]["criterion"] == task().goal
    assert outcome["issues"][0]["report_excerpt"] == claim
    assert "C1" in outcome["issues"][0]["correction"]
    assert raw["verdict"] == "pass"


@pytest.mark.parametrize("claim,quote", [
    ("服务在正常交接时记账。", "The service records a charge on handover."),
    ("服务仅在正常交接时记账。", "The service records a charge only on handover without an exception."),
    ("The service records a charge only on normal handover.", "仅在正常交接时记账。"),
    ("Tokens are sent only on successful registration.", "Success is required for sending tokens."),
    ("A receipt is sent only on successful submission.", "On successful submission a receipt is sent; otherwise no receipt is sent."),
    ("Files close only at exit.", "The files close at exit only."),
    ("The service logs only warnings during normal operation.", "The service logs warnings during operation."),
    ("Only on delivery does the service normally log the signature.", "A signature is logged upon delivery."),
    ("The rule applies not only on normal exit.", "The rule applies on exit."),
    ("The rule applies not on normal exit only.", "The rule applies on exit."),
    ("It is unclear whether the rule applies only on normal exit.", "The documented event is exit."),
    ("仅在退出时正常记账。", "Accounts are updated on exit."),
    ("The receipt expires only after a successful upload.", "The receipt expires only after successful uploads."),
    ("The receipt expires only after a successful upload.", "A transfer must reach its destination intact before the receipt expires."),
])
def test_supported_equivalent_or_nonexclusive_subtype_is_left_to_critic(claim, quote):
    assert missing_exclusive_qualifier(claim, quote, quote) is None


def test_unrelated_usage_of_the_qualifier_does_not_license_an_exclusive_trigger():
    quote = "The receipt is signed on delivery only. The normal processing fee is waived."
    assert missing_exclusive_qualifier("It is signed only on normal delivery.", quote, "signed on delivery only")


@pytest.mark.parametrize("joiner", [" and ", ", ", ", and ", " but "])
@pytest.mark.parametrize("other", ["only successful downloads qualify for a refund.",
                                   "a refund applies only after a successful download.",
                                   "only successful downloads qualify for this refund."])
def test_coordinated_predicate_cannot_lend_its_qualification(joiner, other):
    claim = "The receipt expires only after a successful upload."
    quote = "The receipt expires after an upload" + joiner + other
    outcome = validate_judgment(judgment(quote=quote, statement=claim), proposed(claim, quote), task())
    assert outcome["verdict"] == "revise" and outcome["issues"][0]["report_excerpt"] == claim


@pytest.mark.parametrize("quote", [
    "Receipts and invoices expire only after successful uploads.",
    "Receipts expire only after successful uploads and successful registration.",
    "Only successful uploads and confirmed deliveries authorize receipt expiry.",
    "Receipts expire after upload, and only after the upload succeeds.",
    "Receipts expire after upload, but only if that upload succeeds.",
    "Receipts expire only after successful uploads, and a refund applies only after successful downloads.",
])
def test_coordinated_nouns_and_supported_shared_restrictions_remain_eligible(quote):
    claim = "A receipt expires only after a successful upload."
    assert not missing_exclusive_qualifier(claim, quote, quote)


@pytest.mark.parametrize("claim", [
    "登记时点仅为正常交接或最终归档。", "登记条件只有正常交接或最终归档。", "只有正常交接或最终归档才会登记。",
    "The only possible events are normal handover or archiving.",
])
def test_exclusive_event_list_does_not_borrow_normal_from_an_unrelated_noun(claim):
    quote = "This is a normal document. Entry occurs on handover only, or else on archiving."
    assert missing_exclusive_qualifier(claim, quote, "Entry occurs on handover only")
    supported = "Entry occurs on normal handover only, or else on archiving."
    assert not missing_exclusive_qualifier(claim, supported, supported)


def test_actual_revised_author_event_list_against_its_selected_citation():
    from evo_ma.agents.quote_entailment import statement_fragments
    root = Path(__file__).resolve().parents[3] / "docs/reports/role_b_scope_coverage_20261120/fresh"
    request = json.loads((root / "call-02-request.json").read_text(encoding="utf8"))
    claim = json.loads((root / "call-02-result.json").read_text(encoding="utf8"))["result"]["content"]["resume_state"]["claims"][1]
    rows = next(json.loads(m["content"])["evidence_choice_catalog"]["choices"] for m in request["messages"]
                if m["content"].startswith('{"evidence_choice_catalog"'))
    quote = next(r["quote"] for r in rows if r["evidence_choice_id"] == claim["evidence_choice_id"])
    part = next(p for p in statement_fragments(claim["statement"]) if "仅为" in p)
    assert "normal file" in quote and "context manager exit only" in quote
    assert missing_exclusive_qualifier(part, quote, quote)


def test_archived_false_positive_routes_to_author_on_the_first_ordinary_audit():
    root = (Path(__file__).resolve().parents[3] / "docs/reports/role_b_python_acceptance_20261120"
            / "trial-2-final-diagnosis/live")
    request = json.loads((root / "call-03-request.json").read_text(encoding="utf8"))
    view = json.loads(request["messages"][1]["content"])
    raw = json.loads((root / "one-provider-result.json").read_text(encoding="utf8"))["result"]["content"]
    report = view["proposed_report"]
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content": report["content"]}),
                            resume_state={"claims": report["claims"], "handoff": report["handoff"]})
    execute, model, records = audit(reply, [raw], bound=TaskInput.model_validate(view["task"]), attempts=2)
    with pytest.raises(ProposalAuditRejected) as rejected:
        execute()
    assert model.calls == 1 and records[0]["raw_judgment"] == raw and raw["verdict"] == "pass"
    assert records[0]["verdict"] == "revise" and not records[0]["judgment_is_model_based"]
    issues = rejected.value.repair_data()["issues"]
    assert len(issues) == 1 and "仅在正常退出" in issues[0]["report_excerpt"] and "C3" in issues[0]["problem"]
    assert issues[0]["report_excerpt"] in report["content"] and issues[0]["criterion"] in view["task"]["acceptance"]
