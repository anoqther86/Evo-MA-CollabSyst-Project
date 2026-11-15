"""Optional text substitution preserves the unchanged factual evidence guards."""
from copy import deepcopy

import pytest

from evo_ma.agents.researcher.research_renderer import ClaimRenderError, render_claim_placeholders
from evo_ma.contracts import canonical_json
from test_researcher_v2 import URL, OTHER, QUOTE, claim, fetched, write
from test_researcher_v4 import invoke


def template(claims=None, body=None):
    return write(claims=claims, content=(body or "- {{claim:C1}}") + "\n\nSource: " + URL)


@pytest.mark.parametrize("statement", ["批量最多64项；仅适用于批量模式。", "f(x) returns `64` — only in batch mode."])
def test_statement_is_expanded_exactly_without_mutating_claim_or_model_action(statement):
    proposed = template([claim(statement=statement)])
    before = deepcopy(proposed)
    result, model, _ = invoke([proposed], [fetched()])
    assert result.kind == "tool" and model.calls == 1 and proposed == before
    assert "- " + statement in result.payload.arguments["content"]
    assert "{{claim:C1}}" not in result.payload.arguments["content"]
    assert result.resume_state["claims"][0]["statement"] == statement


@pytest.mark.parametrize("body,claims,code", [
    ("{{claim:C2}}", [claim()], "UNKNOWN"),
    ("{{claim:C1}} {{claim:C1}}", [claim()], "DUPLICATE"),
    ("{{claim:C1}}", [claim(), claim(claim_id="C2")], "MISSING"),
    ("{{claim:C1}}", [claim(), claim()], "DUPLICATE"),
    ("{{claim: C1}}", [claim()], "MALFORMED"),
    ("{{claim:C1", [claim()], "MALFORMED"),
    ("{{claim:C1}}", None, "SCHEMA"),
])
def test_unknown_duplicate_missing_and_malformed_references_reject(body, claims, code):
    with pytest.raises(ClaimRenderError, match=".") as error:
        render_claim_placeholders(body, claims)
    assert error.value.code == "CLAIM_TEMPLATE_" + code


def test_no_recursive_evaluation_or_implicit_fact_creation():
    statement = "This literal example contains {{claim:UNDECLARED}} and $name."
    assert render_claim_placeholders("{{claim:C1}}", [claim(statement=statement)]) == statement
    plain = "An ordinary body with no template."
    assert render_claim_placeholders(plain, None) == plain
    values = [claim(claim_id="C" + str(i), statement="Fact " + str(i)) for i in range(6)]
    assert render_claim_placeholders(" ".join("{{claim:" + c["claim_id"] + "}}" for c in values), values) == " ".join(c["statement"] for c in values)


@pytest.mark.parametrize("change,source_text,code", [
    ({"quote": "Invented supporting quotation."}, QUOTE, "QUOTE_NOT_EXACT"),
    ({"quote": "q" * 601}, "q" * 601, "CLAIM_SCHEMA_INVALID"),
    ({"statement": "s" * 601}, QUOTE, "CLAIM_SCHEMA_INVALID"),
    ({"source_url": OTHER}, QUOTE, "SOURCE_URL_INVALID"),
    ({"evidence_event_id": "invented-event"}, QUOTE, "SOURCE_EVENT_INVALID"),
])
def test_rendering_never_waives_quotes_sources_events_or_schema_limits(change, source_text, code):
    bad = template([claim(**change)])
    result, model, _ = invoke([bad, deepcopy(bad)], [fetched(text=source_text)])
    assert result.kind == "fail" and model.calls == 2 and code in result.payload.message
    assert bad["resume_state"]["claims"][0] == claim(**change)


def test_longer_quote_preserving_a_condition_still_uses_original_600_character_cap():
    quote = "q" * 600
    result, model, _ = invoke([template([claim(quote=quote)])], [fetched(text=quote)])
    assert result.kind == "tool" and model.calls == 1
    assert result.resume_state["claims"][0]["quote"] == quote


def test_template_does_not_bypass_handoff_coverage_or_expanded_report_size():
    bad = template()
    bad["resume_state"]["handoff"] = {"status": "complete"}
    result, model, _ = invoke([bad, deepcopy(bad)], [fetched()])
    assert result.kind == "fail" and model.calls == 2 and "HANDOFF_INVALID" in result.payload.message
    huge = template(body="X" * 8100 + "{{claim:C1}}")
    result, model, _ = invoke([huge, deepcopy(huge)], [fetched()])
    assert result.kind == "fail" and model.calls == 2 and "REPORT_TOO_LARGE" in result.payload.message


def test_template_errors_log_only_fixed_diagnostics_not_unknown_id_or_proposal():
    bad = template(body="{{claim:SECRET_UNKNOWN_IDENTIFIER}}")
    result, model, logs = invoke([bad, deepcopy(bad)], [fetched()])
    assert result.kind == "fail" and model.calls == 2
    assert "CLAIM_TEMPLATE_UNKNOWN" in canonical_json(logs)
    assert "SECRET_UNKNOWN_IDENTIFIER" not in canonical_json(logs)
