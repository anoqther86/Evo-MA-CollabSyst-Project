from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.evidence_choices import omitted_call_member
from evo_ma.contracts import AgentContext, ErrorInfo, ModelResult, TaskInput
from test_proposal_audit import audits, run


def check(statement, quote, text):
    claim = {"claim_id": "C2", "statement": statement, "quote": quote}
    before = deepcopy(claim)
    issue = omitted_call_member(claim, SimpleNamespace(text=text, request_id="source-1"))
    assert claim == before
    return issue


@pytest.mark.parametrize("receiver,member", [("db", "commit"), ("audio.mixer", "finish"), ("doc", "save_as")])
def test_cut_before_attributed_member_returns_exact_request_for_rework(receiver, member):
    spaced = receiver.replace(".", " . ")
    quote = f"The example calls {spaced} ."
    claim = f"The example calls {receiver}.{member}(item)."
    result = check(claim, quote, quote.replace("example calls", "example\n  calls") + f" \n{member} ( item ).")
    assert result["code"] == "QUALIFIED_CALL_CUT" and result["source_request_id"] == "source-1"
    assert f"{receiver}.{member}" in result["message"] and "contiguous" in result["message"]


@pytest.mark.parametrize("statement,quote,text", [
    ("Calls store.put(x).", "The example calls store . put (x).", "The example calls store . put (x)."),
    ("Calls store.put(x).", "Calls store .", "Calls store . put(x). Calls store . put(y)."),
    ("Calls store.put(x).", "Calls store .", "Calls store . put_many(x)."),
    ("Calls store.put(x).", "Calls store .", "Calls store . Put(x)."),
    ("Calls left.cache.put(x).", "Calls right.cache .", "Calls right.cache . put(x)."),
    ("Calls store.put(x).", "Calls store .", "Calls store . put is not an operation here."),
    ("Calls store.put(x).", "Calls store .", "The source says something different."),
    ("Calls store.put(x).", "Calls store.put(x); then store .", "Calls store.put(x); then store . put(y)."),
    ("There is no claim about calling a particular method.", "Calls store .", "Calls store . put(x)."),
    ("It is unclear whether the example calls store.put(x).", "Calls store .", "Calls store . put(x)."),
    ("示例没有调用 store.put(x)。", "Calls store .", "Calls store . put(x)."),
    ("Calls store.put(x).", "Adds data to the store.", "Adds data to the store. See the next example."),
])
def test_ambiguous_already_supported_or_unattributed_calls_do_not_trigger(statement, quote, text):
    assert check(statement, quote, text) is None


def test_actual_fresh_draft_returns_cut_c4_for_revision_without_rewriting_the_author_action():
    root = Path(__file__).resolve().parents[3] / "docs/reports/role_b_scope_coverage_20261120/fresh"
    load = lambda name: json.loads((root / name).read_text(encoding="utf8"))
    public = load("public/input.json")
    raw = load("call-01-result.json")["result"]["content"]
    catalog = next(json.loads(m["content"])["evidence_choice_catalog"]["choices"] for m in load("call-01-request.json")["messages"]
                   if m["content"].startswith('{"evidence_choice_catalog"'))
    claim = raw["resume_state"]["claims"][3]
    quote = next(c["quote"] for c in catalog if c["evidence_choice_id"] == claim["evidence_choice_id"])
    assert "os.unlink(" in claim["statement"] and quote.endswith("os .")
    # Supply the exact choices from the actual request; catalog IDs may change
    # when a different policy generated the surrounding author instructions.
    action = deepcopy(raw)
    by_id = {row["evidence_choice_id"]: row for row in catalog}
    for item in action["resume_state"]["claims"]:
        selection = by_id[item.pop("evidence_choice_id")]
        item.update({k: selection[k] for k in ("source_url", "evidence_event_id", "quote")})
    _, model, logs = run([action, ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="offline stop"))],
                         public_task=TaskInput.model_validate(public["task"]), context=AgentContext.model_validate(public["context"]))
    feedback = model.prompts[1][-1]["content"]
    assert not audits(logs)
    issues = json.JSONDecoder().raw_decode(feedback.split("Diagnostic DATA: ", 1)[1])[0]
    by_claim = {row["claim_id"]: row for row in issues}
    assert {key: row["code"] for key, row in by_claim.items()} == {
        "C3": "CASE_ANTECEDENT_OMITTED", "C4": "QUALIFIED_CALL_CUT"}
    assert "os.unlink" in by_claim["C4"]["message"] and quote == action["resume_state"]["claims"][3]["quote"]
