from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.researcher.antecedent import unsupported_case_exclusivity
from evo_ma.contracts import AgentContext, ErrorInfo, ModelResult, TaskInput
from test_proposal_audit import audits, run


def finding(statement, quote):
    return unsupported_case_exclusivity({"claim_id": "C1", "statement": statement, "quote": quote})


CLAIM = "When active=true and cached=false, receipts expire only after successful delivery."
SOURCE = "If cached is false and active is true, receipts expire on delivery only."


@pytest.mark.parametrize("statement,quote", [
    (CLAIM, SOURCE),
    (CLAIM, "If active is true and cached is true, receipts stay current. " + SOURCE),
    ("当 active=true 且 cached=false 时，登记时点仅为正常交接或归档。", "If cached is false and active is true, records are created upon handover only, or else on archiving."),
    ("当 sealed 为 true 时，设备仅在正常交接时记录。", "当 sealed=true 时，设备仅在交接时记录。"),
])
def test_unqualified_unique_matching_case_supplies_a_bound_objection(statement, quote):
    issue = finding(statement, quote)
    assert issue["code"] == "CASE_EXCLUSIVITY_UNSUPPORTED" and issue["claim_id"] == "C1"
    assert issue["matched_source_sentence"] in quote and issue["assertion"] in statement


@pytest.mark.parametrize("statement,quote", [
    (CLAIM, SOURCE.replace("on delivery only", "only after successful deliveries")),
    (CLAIM, SOURCE + " In this case delivery specifically means successful delivery."),
    (CLAIM, SOURCE + " This requires success."),
    (CLAIM, SOURCE + " Here delivery means reaching the destination intact."),
    (CLAIM, SOURCE.replace("active is true", "active is false")),
    (CLAIM, SOURCE.replace("active is true", "Active is true")),
    (CLAIM, SOURCE.replace(" and active is true", "")),
    (CLAIM, SOURCE.replace(" and active is true", " or active is true")),
    (CLAIM, SOURCE + " " + SOURCE),
    (CLAIM, SOURCE + " When active=true, the event is recorded."),
    (CLAIM, SOURCE.replace("on delivery only", "only after delivery or collection")),
    (CLAIM, SOURCE.replace("on delivery only", "on delivery only; refund is available on collection only")),
    (CLAIM.replace("When active=true and cached=false, ", ""), SOURCE),
    (CLAIM.replace("only after successful delivery", "after successful delivery"), SOURCE),
    (CLAIM, "Receipt expiry is documented elsewhere."),
])
def test_ambiguous_or_supported_cases_defer_to_the_independent_audit(statement, quote):
    assert finding(statement, quote) is None


def real_action(index):
    root = Path(__file__).resolve().parents[3] / "docs/reports/role_b_scope_coverage_20261120/final-source-followup/live"
    def load(name):
        return json.loads((root / name).read_text(encoding="utf8"))
    original = load(f"call-0{index}-result.json")["result"]["content"]
    action = deepcopy(original)
    for item in action["resume_state"]["claims"]:
        if "evidence_choice_id" in item:
            catalog = next(json.loads(m["content"])["evidence_choice_catalog"]["choices"]
                           for m in load(f"call-0{index}-request.json")["messages"]
                           if m["content"].startswith('{"evidence_choice_catalog"'))
            identity = item.pop("evidence_choice_id")
            choice = next(c for c in catalog if c["evidence_choice_id"] == identity)
            item.update({key: choice[key] for key in ("source_url", "quote", "evidence_event_id")})
    return load("public/input.json"), action


def run_action(public, action):
    return run([action, ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="offline boundary"))],
               public_task=TaskInput.model_validate(public["task"]), context=AgentContext.model_validate(public["context"]))


@pytest.mark.parametrize("index,expected", [
    (1, {("C2", "CASE_EXCLUSIVITY_UNSUPPORTED"), ("C3", "CASE_ANTECEDENT_OMITTED")}),
    (2, {("C2", "CASE_EXCLUSIVITY_UNSUPPORTED")}),
])
def test_actual_initial_and_revised_drafts_get_all_bound_repairs_before_critic(index, expected):
    public, action = real_action(index)
    _, model, logs = run_action(public, action)
    assert not audits(logs)
    diagnostic = json.JSONDecoder().raw_decode(model.prompts[1][-1]["content"].split("Diagnostic DATA: ", 1)[1])[0]
    assert {(issue["claim_id"], issue["code"]) for issue in diagnostic} == expected
    issue = next(i for i in diagnostic if i["claim_id"] == "C2")
    assert "正常" in issue["message"] and issue["matched_source_sentence"] in action["resume_state"]["claims"][1]["quote"]


def test_same_corrected_real_draft_reaches_normal_independent_critic():
    public, action = real_action(2)
    c2 = action["resume_state"]["claims"][1]
    c2["statement"] = c2["statement"].replace("仅为正常退出 with", "仅为退出 with")
    _, _, logs = run_action(public, action)
    assert audits(logs) and audits(logs)[0]["model_called"]
