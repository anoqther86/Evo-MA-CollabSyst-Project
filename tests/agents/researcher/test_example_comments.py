import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.agents.researcher.example_comments import omitted_example_comment
from evo_ma.contracts import AgentContext, ErrorInfo, ModelResult, TaskInput
from test_proposal_audit import audits, run


OLD = ">>> with Sender() as s: ... s.release() >>> # package has arrived "
NEW = ">>> with Receiver() as r: ... r.read() ... "
TAIL = "r.confirm() >>> # delivery is confirmed "
NEXT = ">>> with Printer() as p: ... p.print() >>> # report printed"
TEXT = OLD + NEW + TAIL + NEXT


def issue(statement, quote, text=TEXT):
    return omitted_example_comment({"claim_id":"C7", "statement":statement, "quote":quote},
                                   SimpleNamespace(text=text, request_id="fetched-sample"))


def test_distinguishes_cut_completion_from_earlier_examples_result():
    after = issue("The Receiver() comment reads 'delivery is confirmed'.", OLD + NEW)
    assert after["code"] == "EXAMPLE_COMMENT_BOUNDARY" and after["example_call"] == "Receiver"
    assert "after" in after["message"]
    assert after["candidate_source_excerpt"] == (NEW + TAIL).strip()
    before = issue("The Receiver() comment reads 'package has arrived'.", OLD + NEW)
    assert "earlier" in before["message"]
    assert "candidate_source_excerpt" not in before


def test_exact_single_region_only_even_if_neighbor_uses_identical_comment():
    earlier = OLD.replace("package has arrived", "delivery is confirmed")
    text = earlier + NEW + TAIL + NEXT
    statement = "The Receiver() comment reads 'delivery is confirmed'."
    cut = issue(statement, earlier + NEW, text)
    assert cut["candidate_source_excerpt"] == (NEW + TAIL).strip()
    long = NEW + ("... r.advance() " * 40) + TAIL + NEXT
    assert "candidate_source_excerpt" not in issue(statement, NEW, long)


@pytest.mark.parametrize("log_value", ["delivery is confirmed", ">>> # delivery is confirmed # logged text"])
def test_code_string_with_same_words_is_not_the_attributed_result_comment(log_value):
    sample = NEW.replace("r.read()", f"r.log('{log_value}')")
    statement = "The Receiver() comment reads 'delivery is confirmed'."
    text = sample + TAIL + NEXT
    assert issue(statement, sample, text)["candidate_source_excerpt"] == (sample + TAIL).strip()
    assert issue(statement, sample + TAIL, text) is None


def test_qualified_name_disambiguates_two_apis_with_the_same_terminal_name():
    sample = NEW.replace("Receiver()", "inbound.Receiver()")
    other = NEXT.replace("Printer()", "outbound.Receiver()")
    text = sample + TAIL + other
    bare = "The Receiver() comment reads 'delivery is confirmed'."
    assert issue(bare, sample, text) is None
    assert issue(bare.replace("Receiver()", "inbound.Receiver()"), sample, text)["example_call"] == "inbound.Receiver"


@pytest.mark.parametrize("statement,quote,text", [
    ("The Receiver() comment reads 'delivery is confirmed'.", NEW + TAIL, TEXT),
    ("It is unclear whether the Receiver() comment reads 'delivery is confirmed'.", NEW, TEXT),
    ("The Receiver() is shown; another example's comment reads 'delivery is confirmed'.", NEW, TEXT),
    ("The Sender() and Receiver() examples show the comment 'delivery is confirmed'.", OLD + NEW, TEXT),
    ("The Receiver() comment reads 'delivery is confirmed'.", NEW, TEXT + " " + TEXT),
    ("The Receiver() comment reads 'delivery is confirmed'.", NEW, NEW + ">>> elsewhere() >>> # delivery is confirmed"),
    ("The Receiver() comment reads 'package has arrived'.", OLD + NEW, OLD + NEW),
    ("The Receiver() comment reads 'report printed'.", NEW, TEXT),
    ("The Receiver() comment reads 'package has arrived'.", NEW, TEXT),
])
def test_accepted_and_ambiguous_examples_are_left_to_independent_review(statement, quote, text):
    assert issue(statement, quote, text) is None


def test_historical_live_c6_quote_filter_and_uncut_control():
    folder = Path(__file__).resolve().parents[3] / "docs/reports/role_b_scope_coverage_20261120/scope-addendum/live"
    action = json.loads((folder / "call-02-result.json").read_text(encoding="utf-8"))["result"]["content"]
    claim = next(c for c in action["resume_state"]["claims"] if c["claim_id"] == "C6")
    messages = json.loads((folder / "call-02-request.json").read_text(encoding="utf-8"))["messages"]
    catalog = next(json.loads(m["content"])["evidence_choice_catalog"] for m in messages
                   if m["content"].startswith('{"evidence_choice_catalog"'))
    choice = next(r for r in catalog["choices"] if r["evidence_choice_id"] == claim["evidence_choice_id"])
    source = json.loads((folder / "public/input.json").read_text(encoding="utf-8"))["context"]["observations"][0]["payload"]["data"]["text"]
    found = issue(claim["statement"], choice["quote"], source)
    assert found["example_call"] == "tempfile.NamedTemporaryFile"
    assert found["attributed_comment"] == "file is now removed"
    start = source.index(">>> with tempfile . NamedTemporaryFile ( delete_on_close = False )")
    end = source.index("file is now removed", start) + len("file is now removed")
    assert found["candidate_source_excerpt"] == source[start:end] and end-start <= 600
    assert issue(claim["statement"], source[start:end], source) is None
    selections = {s["evidence_choice_id"]: s for s in catalog["choices"]}
    for row in action["resume_state"]["claims"]:
        if "evidence_choice_id" in row:
            chosen = selections[row.pop("evidence_choice_id")]
            row.update({k:chosen[k] for k in ("source_url", "evidence_event_id", "quote")})
    public = json.loads((folder / "public/input.json").read_text(encoding="utf8"))
    _, model, logs = run([action, ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="offline stop"))],
                         public_task=TaskInput.model_validate(public["task"]), context=AgentContext.model_validate(public["context"]))
    assert not audits(logs)
    feedback = model.prompts[1][-1]["content"]
    diagnostics, _ = json.JSONDecoder().raw_decode(feedback.partition("Diagnostic DATA: ")[2])
    real_issue = next(d for d in diagnostics if d.get("claim_id") == "C6" and d["code"] == "EXAMPLE_COMMENT_BOUNDARY")
    assert real_issue["candidate_source_excerpt"] == source[start:end]
