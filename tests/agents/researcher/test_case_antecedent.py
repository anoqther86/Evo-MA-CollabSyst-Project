import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.antecedent import omitted_case_antecedent
from evo_ma.contracts import AgentContext, ErrorInfo, ModelResult, TaskInput
from test_proposal_audit import audits, run


def test_conditional_antecedent_is_required_only_when_the_claim_uses_it():
    condition = "If flush is false and staged is true, the service defers acknowledgments."
    reference = "In this case delivery can fail."
    other = "If flush is true, records are committed immediately."
    source = SimpleNamespace(text=" ".join([condition, reference, other]))
    claim = {"claim_id":"B", "statement":"当 flush=false 且 staged=true 时，这种情况下投递可能失败。", "quote":reference}
    assert omitted_case_antecedent(claim, source)["preceding_source_sentence"] == condition
    assert omitted_case_antecedent(dict(claim, quote=condition + " " + reference), source) is None
    assert omitted_case_antecedent(dict(claim, statement="If flush is true, records are committed immediately.",
                                        quote=reference + " " + other), source) is None
    assert omitted_case_antecedent(claim, SimpleNamespace(text=source.text + " " + reference)) is None


def test_actual_fresh_draft_binds_the_caveat_to_a_setting_absent_from_its_quotation():
    root = Path(__file__).resolve().parents[3] / "docs/reports/role_b_scope_coverage_20261120/fresh"
    def read(name):
        return json.loads((root / name).read_text(encoding="utf-8"))
    view = json.loads(read("call-03-request.json")["messages"][1]["content"])
    source = SimpleNamespace(text=read("public/input.json")["context"]["observations"][0]["payload"]["data"]["text"])
    claims = view["proposed_report"]["claims"]
    assert [c["claim_id"] for c in claims if omitted_case_antecedent(c, source)] == ["C3"]


CASE = "If batch is true and durable is false, the archive is queued."
CAVEAT = "Delivery is not always guaranteed in this case."


@pytest.mark.parametrize("statement,quote", [
    ("文档说明 batch=True 且 durable=False 时投递并不总能得到保证。", CAVEAT),
    ("When durable=false and batch=true, delivery is guaranteed.", "Delivery is guaranteed in this case."),
    ("Delivery cannot be guaranteed when batch=true and durable=false.", CAVEAT),
    ("若 batch=true 且 durable=false，文档无法保证投递。", CAVEAT),
    ("当 batch=true 且 durable=false 时，文档确保送达。", "在这种情况下，送达有保证。"),
])
def test_direct_guarantee_still_requires_the_source_case(statement, quote):
    claim = {"claim_id": "A", "statement": statement, "quote": quote}
    source = SimpleNamespace(text=CASE + " " + quote)
    assert omitted_case_antecedent(claim, source)["preceding_source_sentence"] == CASE
    assert omitted_case_antecedent(dict(claim, quote=source.text), source) is None


@pytest.mark.parametrize("statement", [
    "If batch=true and durable=true, delivery is not guaranteed.",
    "If batch=true or durable=false, delivery is not guaranteed.",
    "If Batch=true and durable=false, delivery is not guaranteed.",
    "If batch=true and durable=false, records are queued. Other transports cannot guarantee delivery.",
    "No delivery guarantee is stated. (batch=true and durable=false-archive)",
    "The archive is queued if batch=true and durable=false.",
])
def test_unbound_settings_separate_assertions_and_parameter_labels_are_not_attributions(statement):
    claim = {"claim_id": "A", "statement": statement, "quote": CAVEAT}
    assert omitted_case_antecedent(claim, SimpleNamespace(text=CASE + " " + CAVEAT)) is None


def test_direct_guarantee_abstains_on_ambiguous_receipts_and_reference_free_source():
    claim = {"claim_id": "A", "statement": "When batch=true and durable=false, delivery is not guaranteed.", "quote": CAVEAT}
    assert omitted_case_antecedent(claim, SimpleNamespace(text=f"{CASE} {CAVEAT} {CASE} {CAVEAT}")) is None
    direct = "The public archive has no delivery guarantee."
    assert omitted_case_antecedent(dict(claim, quote=direct), SimpleNamespace(text=f"{CASE} {direct}")) is None


def test_actual_addendum_action_returns_c3_and_c6_and_rechecking_corrected_c3_preserves_c6():
    root = Path(__file__).resolve().parents[3] / "docs/reports/role_b_scope_coverage_20261120/scope-addendum/live"
    def read(name):
        return json.loads((root / name).read_text(encoding="utf8"))
    public = read("public/input.json")
    raw = read("call-02-result.json")["result"]["content"]
    choices = next(json.loads(m["content"])["evidence_choice_catalog"]["choices"]
                   for m in read("call-02-request.json")["messages"] if m["content"].startswith('{"evidence_choice_catalog"'))
    by_id = {row["evidence_choice_id"]: row for row in choices}
    for item in raw["resume_state"]["claims"]:
        if "evidence_choice_id" in item:
            selected = by_id[item.pop("evidence_choice_id")]
            item.update({k: selected[k] for k in ("source_url", "quote", "evidence_event_id")})
    def replay():
        return run([raw, ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="offline boundary"))],
                   public_task=TaskInput.model_validate(public["task"]), context=AgentContext.model_validate(public["context"]))
    _, model, logs = replay()
    assert not audits(logs)
    feedback = model.prompts[1][-1]["content"]
    issues = json.JSONDecoder().raw_decode(feedback.split("Diagnostic DATA: ", 1)[1])[0]
    c3_issue = next(row for row in issues if row["claim_id"] == "C3" and row["code"] == "CASE_ANTECEDENT_OMITTED")
    c6_issue = next(row for row in issues if row["claim_id"] == "C6" and row["code"] == "EXAMPLE_COMMENT_BOUNDARY")
    c3 = raw["resume_state"]["claims"][2]
    c3["quote"] = c3_issue["preceding_source_sentence"] + " " + c3["quote"].split(" If delete is false,")[0]
    _, model, logs = replay()
    assert not audits(logs)
    feedback = model.prompts[1][-1]["content"]
    remaining = json.JSONDecoder().raw_decode(feedback.split("Diagnostic DATA: ", 1)[1])[0]
    assert not any(row["claim_id"] == "C3" for row in remaining) and c6_issue in remaining
