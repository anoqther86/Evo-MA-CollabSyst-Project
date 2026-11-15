"""One bounded repair sees all report/claim mismatches without rewriting text."""

from copy import deepcopy
import json

import pytest

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.contracts import canonical_json
from test_researcher_v2 import OTHER, QUOTE, STATEMENT, URL, claim, fetched, write
from test_researcher_v4 import invoke, query


def repair_data(model):
    return json.loads(model.prompts[1][-1]["content"].split("Repair data: ", 1)[1])


@pytest.mark.parametrize("enabled", [True, False])
def test_same_claim_quote_and_statement_errors_are_reported_in_one_repair(enabled):
    wrong = claim(statement="A differently phrased sentence absent from this report.",
        quote=QUOTE.replace("exporter", "exporter!"))
    bad = write(claims=[wrong])
    before = deepcopy(bad)
    result, model, logs = invoke([bad, write()], [fetched()], enabled=enabled)
    assert result.kind == "tool" and model.calls == 2 and bad == before
    data = repair_data(model)
    assert data["claim_issues"][0]["codes"] == ["QUOTE_NOT_EXACT", "CLAIM_STATEMENT_NOT_IN_REPORT"]
    assert data["previous_claim_statements"] == [{"claim_index": 0, "claim_id": "C1",
        "statement": wrong["statement"], "statement_in_report": False}]
    assert wrong["statement"] not in canonical_json(logs)


def test_multiple_claims_with_different_errors_are_checked_together():
    second_statement = "Serial mode supports 8 records."
    second_quote = "The exporter supports 8 records only in serial mode."
    second = claim(claim_id="C2", statement=second_statement, source_url=OTHER,
        evidence_event_id="event-2", quote=second_quote, limitations="Serial mode only.")
    bad = write(claims=[claim(quote=QUOTE.replace("exporter", "exporter!")), second],
        content=f"{STATEMENT}\nSources: {URL}\n{OTHER}")
    good = write(claims=[claim(), second], content=f"{STATEMENT}\n{second_statement}\nSources: {URL}\n{OTHER}")
    result, model, _ = invoke([bad, good], [fetched(), fetched(number=2, url=OTHER, text=second_quote)])
    assert result.kind == "tool" and model.calls == 2
    data = repair_data(model)
    assert [item["code"] for item in data["claim_issues"]] == ["QUOTE_NOT_EXACT", "CLAIM_STATEMENT_NOT_IN_REPORT"]
    assert [item["statement_in_report"] for item in data["previous_claim_statements"]] == [True, False]


def test_already_matching_long_statement_is_preserved_completely():
    statement = "MODEL_STATEMENT_MARKER " + "完整条件" * 100
    assert len(statement.encode("utf-8")) > 360
    correct = claim(statement=statement)
    wrong = {**correct, "quote": QUOTE.replace("exporter", "exporter!")}
    content = f"{statement}\nSource: {URL}"
    result, model, logs = invoke([write(claims=[wrong], content=content), write(claims=[correct], content=content)], [fetched()])
    assert result.kind == "tool" and model.calls == 2
    record = repair_data(model)["previous_claim_statements"][0]
    assert record["statement"] == statement and record["statement_in_report"] is True
    assert "statement_preview" not in canonical_json(repair_data(model))
    assert "MODEL_STATEMENT_MARKER" not in canonical_json(logs)
    assert all("MODEL_STATEMENT_MARKER" not in msg["content"] for msg in model.prompts[1] if msg["role"] == "system")


@pytest.mark.parametrize("statement,body", [
    ("Limit: 64 records.", "**Limit:** 64 records."),
    ("批量支持64条记录。", "批量允许64条记录。"),
    ("f(x) returns 64.", "f (x) returns 64."),
])
def test_body_format_wording_and_punctuation_are_not_silently_normalized(statement, body):
    bad = write(claims=[claim(statement=statement)], content=f"{body}\n{URL}")
    result, model, _ = invoke([bad, deepcopy(bad), write()], [fetched()])
    assert result.kind == "fail" and model.calls == 2
    assert "CLAIM_STATEMENT_NOT_IN_REPORT" in result.payload.message
    assert repair_data(model)["previous_claim_statements"][0]["statement_in_report"] is False


def test_only_whitespace_normalization_remains_allowed():
    result, model, _ = invoke([write(content=f"Batch mode supports\n 64 records.\n{URL}")], [fetched()])
    assert result.kind == "tool" and model.calls == 1


def test_new_statement_drift_on_second_call_is_rejected_without_third_call():
    bad_quote = write(claims=[claim(quote=QUOTE.replace("exporter", "exporter!"))])
    changed_body = write(content=f"Batch mode supports sixty-four records.\n{URL}")
    result, model, _ = invoke([bad_quote, changed_body, write()], [fetched()])
    assert result.kind == "fail" and model.calls == 2
    assert "CLAIM_STATEMENT_NOT_IN_REPORT" in result.payload.message
    assert repair_data(model)["previous_claim_statements"][0]["statement_in_report"] is True


def test_complete_statements_take_priority_over_optional_fragment_size():
    body = " ".join([QUOTE] * 30)
    claims = [claim(claim_id=f"C{index}", statement=f"S{index}: " + '"' * 450,
        quote=QUOTE.replace("exporter", "exporter!")) for index in range(6)]
    content = "\n".join(item["statement"] for item in claims) + "\n" + URL
    bad = write(claims=claims, content=content)
    result, model, _ = invoke([bad, deepcopy(bad)], [fetched(text=body)])
    assert result.kind == "fail" and model.calls == 2
    data = repair_data(model)
    assert len(model.prompts[1][-1]["content"].encode("utf-8")) <= 12288
    assert [item["statement"] for item in data["previous_claim_statements"]] == [item["statement"] for item in claims]
    assert all(item["statement_in_report"] for item in data["previous_claim_statements"])
    assert len(data["claim_issues"]) == 6


def test_previous_statement_data_is_not_kept_on_a_reused_agent():
    agent = ResearcherAgentV4()
    marker = "A unique MODEL_STATEMENT_MARKER absent from the report."
    _, first, _ = invoke([write(claims=[claim(statement=marker)]), write()], [fetched()], agent=agent)
    _, second, _ = invoke([query()], agent=agent)
    assert marker in canonical_json(first.prompts[1])
    assert marker not in canonical_json(second.prompts)
    assert not hasattr(agent, "_repair_channel") and not hasattr(agent, "_step_context")
