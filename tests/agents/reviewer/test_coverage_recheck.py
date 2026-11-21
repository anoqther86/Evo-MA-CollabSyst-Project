import json

import pytest

from evo_ma.agents.evidence import FetchedSource
from evo_ma.agents.reviewer.coverage_recheck import reassess_units
from evo_ma.agents.reviewer.document_coverage import UnitCoverage
from evo_ma.contracts import AgentServices, Budget
from evo_ma.providers import MockModelClient


class RecordingClient(MockModelClient):
    def generate_json(self, messages, schema, budget):
        self.packet = json.loads(messages[-1]["content"])
        self.latest_budget = budget
        return super().generate_json(messages, schema, budget)


def setup(response, steps=1):
    source = FetchedSource(url="urn:test", urls=frozenset({"urn:test"}), text="The backup is Rowan.",
                           evidence_event_ids=frozenset({"e7"}), partial=False, request_id="read")
    client = RecordingClient([response])
    return client, dict(rows=[UnitCoverage(unit_id="U1", assessment="unresolved", reason="EARLIER_OPINION",
                                   witnesses=[])], disputed_ids=["U1"], units=[{"id":"U1","text":"Name the backup desk."}],
        lines=[{"line":3,"text":"The source lists Rowan as backup.","claim_ids":["C1"]}],
        sources={"C1":source,"C2":source}, remaining_budget=Budget(steps_remaining=steps, remaining_seconds=17),
        services=AgentServices(model=client), remaining_seconds=8)


def answer():
    return {"unit_id":"U1", "status":"found_in_report", "report_witnesses":[{"line":3, "excerpt":"Rowan as backup"}],
            "explanation":"The author explicitly identifies Rowan when attributing the backup location."}


def test_reinspection_cannot_see_source_only_wording_or_prior_opinion():
    client, kwargs = setup({"readings":[answer()]})
    row, = reassess_units(**kwargs)
    assert row.assessment == "answered" and row.witnesses[0].line == 3
    assert client.calls == 1 and client.latest_budget.remaining_seconds == 8
    assert "EARLIER_OPINION" not in str(client.packet)
    assert set(client.packet) == {"requirements","requested_ids","authored_report_lines"}
    assert "The backup is Rowan." not in str(client.packet)


@pytest.mark.parametrize("fault", ["source as author", "no edit", "foreign source", "missing decision", "no steps"])
def test_invalid_reinspection_cannot_authorize_release(fault):
    row = answer()
    if fault == "source as author":
        row["report_witnesses"][0]["excerpt"] = "The backup is Rowan."
    if fault in {"no edit", "foreign source"}:
        row.update(status="absent_from_report", report_witnesses=[])
        if fault == "foreign source":
            row.update(correction="Add the backup desk.", source_id="C3", source_excerpt="The backup is Rowan.")
    client, kwargs = setup({"readings":[] if fault == "missing decision" else [row]}, steps=0 if fault == "no steps" else 1)
    with pytest.raises(ValueError):
        reassess_units(**kwargs)
    assert client.calls == (0 if fault == "no steps" else 1)


@pytest.mark.parametrize("other_status", ["found_in_report", "absent_from_report"])
def test_independently_verified_omission_survives_another_unusable_recheck(other_status):
    missing = dict(unit_id="U1", status="absent_from_report", report_witnesses=[],
                   explanation="The handoff omits the backup desk.", criterion_index=0)
    other = dict(unit_id="U2", status=other_status, report_witnesses=[], explanation="Check the closing time.")
    _, args = setup({"readings":[missing, other]})
    args["lines"] = [{"line":3,"text":"Use the Indigo desk during opening hours.","claim_ids":["C1"]}]
    args["rows"][0] = UnitCoverage(unit_id="U1", assessment="missing", witnesses=[], reason="No backup is named.",
                                   correction="Identify the backup desk.", source_claim_id="C2",
                                   source_excerpt="The backup is Rowan.", criterion_index=0)
    args["rows"].append(UnitCoverage(unit_id="U2", assessment="unresolved", witnesses=[], reason="Closing time unclear."))
    args["units"].append({"id":"U2","text":"State the closing time.", "criterion_index":1})
    args["disputed_ids"].append("U2")
    gap, unknown = reassess_units(**args)
    assert gap.assessment == "missing" and gap.source_excerpt == "The backup is Rowan."
    assert unknown.assessment == "unresolved" and unknown.correction is None
