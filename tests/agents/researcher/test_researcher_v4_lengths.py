"""Exact shorter quote repairs retain the original schema and source bindings."""

from copy import deepcopy
import json

import pytest

from evo_ma.agents.evidence import quote_matches
from evo_ma.contracts import canonical_json
from test_researcher_v2 import OTHER, QUOTE, URL, claim, fetched, write
from test_researcher_v4 import invoke


LONG_QUOTE = " ".join([QUOTE] * 14)


def repair(model):
    return json.loads(model.prompts[1][-1]["content"].split("Repair data: ", 1)[1])


@pytest.mark.parametrize("enabled", [True, False])
def test_overlong_exact_quote_gets_one_specific_short_quote_repair(enabled):
    bad = write(claims=[claim(quote=LONG_QUOTE)])
    before = deepcopy(bad)
    result, model, logs = invoke([bad, write()], [fetched(text=LONG_QUOTE)], enabled=enabled)
    assert result.kind == "tool" and model.calls == 2 and bad == before
    issue = repair(model)["claim_issues"][0]
    assert issue["field_errors"] == [{"field": "quote", "actual_length": len(LONG_QUOTE),
        "max_length": 600, "violation": "string_too_long"}]
    assert quote_matches(issue["source_data"]["fragment"], LONG_QUOTE)
    assert len(issue["source_data"]["fragment"]) <= 250
    assert issue["source_data"]["evidence_event_id"] == "event-1"
    assert "100-250" in model.prompts[1][-1]["content"]
    assert repair(model)["previous_claim_statements"][0]["statement"] == claim()["statement"]
    assert len(model.prompts[1][-1]["content"].encode("utf-8")) <= 12288
    assert LONG_QUOTE not in canonical_json(logs)


def test_overlong_quote_is_never_accepted_or_auto_shortened():
    bad = write(claims=[claim(quote=LONG_QUOTE)])
    result, model, _ = invoke([bad, deepcopy(bad), write()], [fetched(text=LONG_QUOTE)])
    assert result.kind == "fail" and model.calls == 2
    assert "CLAIM_SCHEMA_INVALID" in result.payload.message
    assert bad["resume_state"]["claims"][0]["quote"] == LONG_QUOTE


@pytest.mark.parametrize("change,code", [({"source_url": OTHER}, "SOURCE_URL_INVALID"),
    ({"evidence_event_id": "event-2"}, "SOURCE_EVENT_INVALID")])
def test_invalid_source_binding_receives_no_copyable_fragment(change, code):
    bad = write(claims=[claim(quote=LONG_QUOTE, **change)])
    result, model, _ = invoke([bad, deepcopy(bad)], [fetched(text=LONG_QUOTE)])
    assert result.kind == "fail" and model.calls == 2
    issue = repair(model)["claim_issues"][0]
    assert code in issue["codes"] and "source_data" not in issue


@pytest.mark.parametrize("field,value,limit", [("statement", "s" * 601, 600), ("limitations", "c" * 301, 300)])
def test_other_supported_length_errors_keep_precise_limits(field, value, limit):
    bad = write(claims=[claim(**{field: value})], content=f"{value}\n{URL}" if field == "statement" else None)
    result, model, _ = invoke([bad, write()], [fetched()])
    assert result.kind == "tool" and model.calls == 2
    error = repair(model)["claim_issues"][0]["field_errors"][0]
    assert error["field"] == field and error["actual_length"] == len(value) and error["max_length"] == limit
    if field == "statement":
        assert repair(model)["previous_claim_statements"][0]["statement"] == value


def test_lengths_count_characters_and_missing_schema_fields_do_not_bypass_validation():
    long = "字" * 601
    bad = write(claims=[claim(quote=long)])
    result, model, _ = invoke([bad, deepcopy(bad)], [fetched(text=long)])
    assert result.kind == "fail"
    assert repair(model)["claim_issues"][0]["field_errors"][0]["actual_length"] == 601
    malformed = deepcopy(bad)
    malformed["resume_state"]["claims"][0].pop("source_url")
    result, model, _ = invoke([malformed, deepcopy(malformed)], [fetched(text=long)])
    assert result.kind == "fail" and model.calls == 2
    assert "Repair data:" not in model.prompts[1][-1]["content"]
