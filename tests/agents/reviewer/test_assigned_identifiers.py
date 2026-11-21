"""Keep an identifiable missing answer actionable with its own authenticated source."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.reviewer.document_coverage import UnitCoverage, disputed_units
from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.providers import MockModelClient


def test_exact_identifier_can_share_topic_words_with_an_existing_answer():
    units = [{"id": "U1", "text": "Give the shipment tracking code."}]
    excerpt = "The winter delivery shipment has tracking code CX-471."
    row = UnitCoverage(unit_id="U1", assessment="missing", witnesses=[], reason="Tracking code absent.",
                       correction="Add tracking code CX-471.", source_claim_id="material/1", source_excerpt=excerpt)
    lines = [{"line": 1, "text": "The winter delivery shipment leaves Monday.", "claim_ids": []}]
    sources = {"material/1": SimpleNamespace(text=excerpt)}
    assert not disputed_units([row], units, lines, {}, sources)
    lines[0]["text"] += " The tracking reference is CX-471."
    assert disputed_units([row], units, lines, {}, sources) == {"U1"}


@pytest.mark.parametrize("case", ["original", "wrong_source", "unsupported_passage", "missing_source_grant"])
def test_team_omission_replay_binds_edit_to_reviewed_bytes_and_assigned_notice(case):
    archived = Path(__file__).resolve().parents[3] / "docs/reports/team_cli_role_b_v51/omission-replay.json"
    packet = json.loads(archived.read_bytes())
    task = TaskInput.model_validate(packet["task"])
    ctx = AgentContext.model_validate(packet["context"])
    audit, judgment = packet["responses"]
    missing = [r for r in judgment["unit_checks"] if r["assessment"] == "missing"]
    gap = judgment["issues"][0]["coverage_gap"]
    if case == "wrong_source":
        for row in [*missing, gap]:
            row["source_claim_id"] = "S1"
    if case == "unsupported_passage":
        for row in [*missing, gap]:
            row["source_excerpt"] = "A passage not present in either assigned notice."
    if case == "missing_source_grant":
        ctx.scenario["delivered_source_receipts"] = []

    model = MockModelClient([audit, judgment])
    reply = ReviewerAgentV4(source_mode="local_only").step(task, ctx, AgentServices(model=model))
    assert reply.payload.reviewed_artifacts == task.inputs
    if case == "original":
        assert reply.payload.verdict == "changes_requested" and model.calls == 2
        issue, = reply.payload.issues
        source_read, = [ob for ob in ctx.observations if "rampdesk@orchard.example" in
                        ob.payload.get("data", {}).get("text", "") and ob.payload["data"].get("material_kind") == "artifact"]
        assert "rampdesk@orchard.example" in issue.expected and "visitor desk" in issue.expected
        assert set(source_read.evidence_event_ids) <= set(issue.evidence_event_ids)
        assert reply.resume_state["review_checks"][0]["assessment"] == "supported"
    else:
        assert reply.payload.verdict == "blocked"
