"""Recover missing source labels without inferring statements or changing their evidence."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from evo_ma.agents.researcher.research_renderer import render_research_report
from evo_ma.contracts import AgentContext
from test_proposal_audit import audits, judgment, run
from test_researcher_v2 import OTHER, QUOTE, STATEMENT, URL, claim, fetched, write


def render(body, claims, context=None):
    context = context or AgentContext(observations=[fetched()])
    return render_research_report(body, claims, enabled=True, context=context)


def test_genuine_four_paragraph_repair_restores_each_bound_source_without_changing_the_claims():
    directory = Path(__file__).resolve().parents[3] / "docs/reports/role_b_python_acceptance_20261120/trial-2"
    packet = json.loads((directory / "public/input.json").read_text(encoding="utf-8"))
    action = json.loads((directory / "call-02-result.json").read_text(encoding="utf-8"))["result"]["content"]
    body, claims = action["payload"]["arguments"]["content"], action["resume_state"]["claims"]
    original = deepcopy(claims)
    cited = render(body, claims, AgentContext.model_validate(packet["context"]))
    assert len(claims) == 4 and claims == original
    assert cited == "\n\n".join(row["statement"] + "\nSource: " + row["source_url"] for row in claims)


def test_original_paragraph_order_separators_and_multisource_binding_are_preserved():
    second = claim(claim_id="C2", statement="Other mode.", source_url=OTHER,
                   evidence_event_id="event-2", quote="Other mode.")
    ctx = AgentContext(observations=[fetched(), fetched(number=2, url=OTHER, text=second["quote"])])
    body = second["statement"] + "\r\n\r\n\r\n" + STATEMENT
    assert render(body, [claim(), second], ctx) == (
        second["statement"] + "\r\nSource: " + OTHER + "\r\n\r\n\r\n" + STATEMENT + "\r\nSource: " + URL)


@pytest.mark.parametrize("body,rows", [
    (STATEMENT + "\n\nAn extra fact.", [claim()]),
    (STATEMENT + "\n\n" + STATEMENT, [claim(), claim(claim_id="C2")]),
    (STATEMENT, [claim(quote="Fabricated quote.")]),
    (STATEMENT, [claim(evidence_event_id="unobserved")]),
    (STATEMENT, [claim(source_url=OTHER)]),
    (STATEMENT, [claim(quote="")]),
    (STATEMENT, []),
    (STATEMENT + "\n\nSource: " + URL, [claim()]),
    ("# Heading", [claim(statement="# Heading")]),
    ("Claim [1].", [claim(statement="Claim [1].")]),
    ("About https://unbound.example", [claim(statement="About https://unbound.example")]),
])
def test_unsourced_ambiguous_malformed_or_already_formatted_body_is_left_for_normal_validation(body, rows):
    assert render(body, rows) == body


def test_normal_write_requires_semantic_audit_of_the_final_sourced_bytes():
    action = write(content=STATEMENT)
    accepted, model, logs = run([action, judgment()])
    assert accepted.kind == "tool" and model.calls == 2
    assert accepted.payload.arguments["content"].startswith(STATEMENT + "\nSource: " + URL)
    assert audits(logs)[0]["audit_input"]["proposed_report"]["content"] == accepted.payload.arguments["content"]
    bad = write(content=STATEMENT, claims=[claim(quote=QUOTE + " Invented.")])
    failed, _, logs = run([bad, bad])
    assert failed.kind == "fail" and not audits(logs)
