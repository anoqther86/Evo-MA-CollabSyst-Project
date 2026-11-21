"""Pre-critic repairs for a visibly clipped attributed preference or its rationale."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.evidence import source_evidence
from evo_ma.agents.researcher.evidence_choices import omitted_recommendation_context
from evo_ma.contracts import AgentContext, ErrorInfo, ModelResult, TaskInput
from test_evidence_choices import choices
from test_proposal_audit import audits, judgment, run
from test_researcher_v2 import URL, claim, fetched, write


OPTIONS = "Either store the original ticket or store its checksum."
PREFERENCE = "The latter is recommended"
REASON = " because it requires less storage."
SOURCE = OPTIONS + " " + PREFERENCE + REASON
STATEMENT = "The manual recommends storing the checksum because it requires less storage."


def action(statement, quote):
    row = dict(claim(), statement=statement, quote=quote)
    return write(claims=[row], content=statement + "\nSource: " + URL)


@pytest.mark.parametrize("cut", [OPTIONS, OPTIONS + " " + PREFERENCE])
def test_before_critic_author_receives_visible_alternate_and_keeps_the_previous_proposal(cut):
    context = AgentContext(observations=[fetched(text=SOURCE)])
    truncated = action(STATEMENT, cut)
    original = deepcopy(truncated)
    corrected = action(STATEMENT, SOURCE)
    reply, model, logs = run([truncated, corrected, judgment(statement=STATEMENT, quote=SOURCE)], context=context)
    assert reply.kind == "tool" and model.calls == 3
    assert truncated == original
    assert reply.resume_state["claims"][0]["quote"] == SOURCE
    repair = model.prompts[1][-1]["content"]
    visible = next(row for row in choices(context.observations) if row["quote"] == SOURCE)
    assert visible["evidence_choice_id"] in repair
    assert "RECOMMENDATION_CONTEXT_CUT" in repair and "prior_proposal" in repair
    assert len(audits(logs)) == 1 and audits(logs)[0]["verdict"] == "pass"


def test_narrowing_without_borrowing_another_quote_is_valid():
    context = AgentContext(observations=[fetched(text=SOURCE)])
    reply, model, logs = run([action(STATEMENT, OPTIONS), action(OPTIONS, OPTIONS),
        judgment(statement=OPTIONS, quote=OPTIONS)], context=context)
    assert reply.kind == "tool" and model.calls == 3
    assert reply.resume_state["claims"][0]["statement"] == OPTIONS and len(audits(logs)) == 1


@pytest.mark.parametrize("text,statement,quote", [
    (SOURCE, "We recommend storing a checksum.", OPTIONS),
    (SOURCE, "The manual lists two options.", OPTIONS),
    (SOURCE, STATEMENT, SOURCE),
    (SOURCE + " " + SOURCE, STATEMENT, OPTIONS),
    (OPTIONS + " The server accepts an empty ticket.", STATEMENT, OPTIONS),
    (OPTIONS + " Use a checksum to reduce storage. The latter method is recommended.", STATEMENT,
     OPTIONS + " Use a checksum to reduce storage."),
    ("The first option is preferable, but either option is valid. " + SOURCE, STATEMENT,
     "The first option is preferable, but either option is valid. " + OPTIONS),
])
def test_ambiguous_or_unrelated_evidence_is_left_to_semantic_audit(text, statement, quote):
    source = source_evidence(AgentContext(observations=[fetched(text=text)]))[0]
    assert omitted_recommendation_context(dict(claim(), statement=statement, quote=quote), source, []) is None


def test_literal_line_breaks_match_the_provenance_policy_and_keep_receipt_offsets():
    context = AgentContext(observations=[fetched(text=SOURCE.replace("original ticket", "original\n  ticket"))])
    source = source_evidence(context)[0]
    shown = choices(context.observations)
    issue = omitted_recommendation_context(dict(claim(), statement=STATEMENT, quote=OPTIONS), source, shown)
    assert issue["nearby_visible_choice_ids"]


def test_actual_archived_python_draft_all_six_claims_preflight_only_c4_and_selectable_repair():
    directory = Path(__file__).resolve().parents[3] / "docs/reports/role_b_v44/python"
    packet = json.loads((directory / "inputs/author.json").read_text(encoding="utf-8"))
    old = json.loads((directory / "results/author/final.json").read_text(encoding="utf-8"))
    raw = json.loads((directory / "results/author/call-01-result.json").read_text(encoding="utf-8"))["result"]["content"]
    proposal = next(e["data"]["audit_input"]["proposed_report"] for e in old["events"]
                    if e["event"] == "researcher_proposal_audit")
    raw["resume_state"]["claims"] = deepcopy(proposal["claims"])
    reply, model, logs = run([raw, ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="local stop"))],
        public_task=TaskInput.model_validate(packet["task"]), context=AgentContext.model_validate(packet["context"]))
    repair = model.prompts[1][-1]["content"]
    assert "RECOMMENDATION_CONTEXT_CUT" in repair and not audits(logs)
    issue = json.JSONDecoder().raw_decode(repair.split("Diagnostic DATA: ", 1)[1])[0]
    assert [row["claim_id"] for row in issue] == ["C4"]
    choices_seen = next(json.loads(message["content"])["evidence_choice_catalog"]["choices"]
        for message in model.prompts[0] if message["role"] == "user" and message["content"].startswith('{"evidence_choice_catalog"'))
    offered = {row["evidence_choice_id"]: row for row in choices_seen}
    for candidate_id in issue[0]["nearby_visible_choice_ids"]:
        assert "either make sure" in offered[candidate_id]["quote"]
        assert "The latter approach is recommended as it provides assistance" in offered[candidate_id]["quote"]
    assert issue[0]["nearby_visible_choice_ids"]
