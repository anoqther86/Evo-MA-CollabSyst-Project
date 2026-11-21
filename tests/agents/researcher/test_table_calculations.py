"""Replay a recorded candidate with a scripted independent arithmetic witness."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.agents.evidence import source_evidence
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.table_calculations import CalculationCheck, derivation_table, verify_calculations
from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from test_proposal_audit import judgment
from test_researcher_v2 import CATALOG
from test_researcher_v4 import CapturingModel


ARCHIVE = (Path(__file__).resolve().parents[3] / "docs/reports/mid_hkgai_v44/course-live/"
           "s1t2/researcher/step-01")


def read(path):
    return json.loads((ARCHIVE / path).read_text(encoding="utf-8"))


def calc(operation, result, filter_value=None, value_column=None):
    return {"operation": operation, "result": result, "value_column": value_column,
            "subset": [] if filter_value is None else [{"column": 3, "equals": filter_value}]}


def setup():
    original = read("public/input.json")
    task = TaskInput.model_validate(original["task"])
    context = AgentContext.model_validate(original["context"])
    author = read("call-01-result.json")["content"]
    quote = source_evidence(context)[0].text
    audit = judgment(criteria=task.acceptance)
    audit["claim_checks"] = []
    for row in author["resume_state"]["claims"]:
        record = judgment(statement=row["statement"], quote=quote)["claim_checks"][0]
        record["claim_id"] = row["claim_id"]
        record.pop("support_excerpt")
        record["support_part_index"] = 0
        for index, part in enumerate(record["assertion_checks"]):
            part.pop("statement_part")
            part.update(part_index=index, quote_excerpt=quote if index == 0 else 0)
        audit["claim_checks"].append(record)
    scope = [{"column": 1, "equals": "Nov 16"}]
    audit["calculation_checks"] = [
        {"claim_id": "C4", "population": scope, "calculations": [calc("sum", "90 minutes", "active", 4)]},
        {"claim_id": "C5", "population": scope, "calculations": [calc("count", "1", "cancelled"),
            calc("count", "3"), calc("fraction", "33.3%", "cancelled")]},
    ]
    return task, context, author, audit


def test_recorded_dashboard_candidate_can_be_written_after_an_independent_checked_audit():
    task, context, author, audit = setup()
    model = CapturingModel([author, audit])
    logs = []
    agent = ResearcherAgentV4(proposal_audit=True)
    reply = agent.step(task, context, AgentServices(model=model, tool_catalog=CATALOG,
        log=lambda name, value: logs.append((name, value))))
    assert reply.kind == "tool", logs
    assert reply.payload.tool_name == "files.write"
    assert model.calls == 2
    packet = json.loads(model.prompts[1][-1]["content"])
    assert sorted(packet["calculation_tables"]) == ["C4", "C5"]
    assert len(packet["calculation_tables"]["C4"]) == 4
    assert reply.resume_state["proposal_audit"]["verdict"] == "pass"


@pytest.mark.parametrize("mutation", ["wrong_sum", "wrong_percentage", "wrong_denominator",
                                    "wrong_unit", "absent_proof", "wrong_day"])
def test_favorable_critic_verdict_cannot_override_bad_source_math(mutation):
    task, context, author, audit = setup()
    checks = audit["calculation_checks"]
    claims = author["resume_state"]["claims"]
    for item in claims:
        item["quote"] = source_evidence(context)[0].text
    if mutation == "wrong_sum":
        checks[0]["calculations"][0]["result"] = "91 minutes"
        claims[3]["statement"] = claims[3]["statement"].replace("90 minutes", "91 minutes")
    elif mutation == "wrong_percentage":
        checks[1]["calculations"][-1]["result"] = "50%"
        claims[4]["statement"] = claims[4]["statement"].replace("33.3%", "50%")
    elif mutation == "wrong_denominator":
        checks[1]["calculations"][-1]["result"] = "1/2"
        claims[4]["statement"] = claims[4]["statement"].replace("33.3%", "1/2")
    elif mutation == "wrong_unit":
        checks[0]["calculations"][0]["result"] = "90 hours"
        claims[3]["statement"] = claims[3]["statement"].replace("90 minutes", "90 hours")
    elif mutation == "absent_proof":
        checks.pop()
    else:
        checks[0]["population"] = [{"column": 1, "equals": "Nov 17"}]
    source = source_evidence(context)[0]
    tables = {c["claim_id"]: derivation_table(c["statement"], c["quote"], [source]) for c in claims[3:]}
    with pytest.raises(ValueError):
        verify_calculations([CalculationCheck.model_validate(row) for row in checks], tables, claims, task)


def test_truncated_or_selectively_quoted_table_cannot_enter_calculation_path():
    task, context, author, audit = setup()
    source = source_evidence(context)[0]
    claim = author["resume_state"]["claims"][-1]
    statement = claim["statement"]
    # A quotation may omit an unrelated day, but never an in-population row.
    claim["quote"] = source.text.rsplit("\n", 1)[0]
    checks = [CalculationCheck.model_validate(audit["calculation_checks"][-1])]
    table = derivation_table(statement, claim["quote"], [source])
    verify_calculations(checks, {"C5": table}, [claim], task)
    claim["quote"] = claim["quote"].rsplit("\n", 1)[0]
    table = derivation_table(statement, claim["quote"], [source])
    with pytest.raises(ValueError, match="omits"):
        verify_calculations(checks, {"C5": table}, [claim], task)
    context = deepcopy(context)
    context.observations[0].payload["truncated"] = True
    assert derivation_table(statement, source.text, source_evidence(context)) is None


def test_exact_constant_room_label_and_recomputed_fraction_cover_rounded_percentage_and_ordered_operands():
    task, context, author, audit = setup()
    claim = author["resume_state"]["claims"][-1]
    source = source_evidence(context)[0]
    claim.update(statement="On November 16 Cedar's cancelled share is 1 divided by 3 (33.3%).", quote=source.text)
    raw = audit["calculation_checks"][-1]
    raw["population"].append({"column": 0, "equals": "Room Cedar"})
    raw["calculations"] = [calc("fraction", "33.3%", "cancelled")]
    table = derivation_table(claim["statement"], claim["quote"], [source])
    checks = [CalculationCheck.model_validate(raw)]
    verify_calculations(checks, {"C5": table}, [claim], task)
    claim["statement"] = claim["statement"].replace("1 divided by 3", "3 divided by 1")
    with pytest.raises(ValueError, match="denominator"):
        verify_calculations(checks, {"C5": table}, [claim], task)


@pytest.mark.parametrize("display,valid", [
    ("1/3 (about 33.3%)", True), ("1/3 (approximately 33.33%)", True),
    ("1/3 (33.3%)", True), ("1/3 (exactly 33.3%)", False),
    ("1/3 (about 33.4%)", False), ("1/3 (50%)", False),
    ("1/3 and a separate metric of 33.3%", False),
])
def test_one_verified_fraction_supports_its_explicitly_rounded_display_only(display, valid):
    task, context, author, audit = setup()
    source = source_evidence(context)[0]
    claim = author["resume_state"]["claims"][-1]
    claim.update(statement=f"The cancelled share for Nov 16 is {display}.", quote=source.text)
    raw = audit["calculation_checks"][-1]
    raw["calculations"] = [calc("fraction", "1/3", "cancelled")]
    args = ([CalculationCheck.model_validate(raw)],
            {"C5": derivation_table(claim["statement"], claim["quote"], [source])}, [claim], task)
    if valid:
        verify_calculations(*args)
    else:
        with pytest.raises(ValueError):
            verify_calculations(*args)


def test_weekly_inventory_uses_quoted_shipments_not_a_header_or_another_week():
    task, _, _, _ = setup()
    text = ("| week | store | delivery | mass |\n| --- | --- | --- | --- |\n"
            "| W36 | East | delivered | 7 kg |\n| W36 | East | delivered | 11 kg |\n"
            "| W36 | East | delayed | 5 kg |\n| W37 | East | delivered | 10 kg |")
    claim = {"claim_id": "W", "statement": "W36 East delivered mass totals 18 kilograms. The delayed share was 1/3.",
             "quote": text.rsplit("\n", 1)[0]}
    table = derivation_table(claim["statement"], claim["quote"], [SimpleNamespace(text=text, partial=False)])
    assert len(table.quoted) == 3 and len(table.outside) == 1
    raw = {"claim_id": "W", "population": [{"column": 0, "equals": "W36"}, {"column": 1, "equals": "East"}],
           "calculations": [
               {"operation": "sum", "subset": [{"column": 2, "equals": "delivered"}], "value_column": 3, "result": "18 kilograms"},
               {"operation": "fraction", "subset": [{"column": 2, "equals": "delayed"}], "value_column": None, "result": "1/3"}]}
    verify_calculations([CalculationCheck.model_validate(raw)], {"W": table}, [claim], task)
    claim["statement"] = claim["statement"].replace("1/3", "1/2")
    raw["calculations"][1:] = [
        {"operation": "count", "subset": [{"column": 2, "equals": "delayed"}], "value_column": None, "result": "1"},
        {"operation": "count", "subset": [{"column": 2, "equals": "delivered"}], "value_column": None, "result": "2"}]
    with pytest.raises(ValueError, match="denominator"):
        verify_calculations([CalculationCheck.model_validate(raw)], {"W": table}, [claim], task)
