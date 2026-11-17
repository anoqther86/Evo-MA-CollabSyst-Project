"""The actual Researcher carries accepted human decisions without weakening citation guards."""
from copy import deepcopy

import pytest

from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.contracts import AgentContext, AgentServices
from test_researcher_v2 import CATALOG, claim, fetched, task, write
from test_researcher_v4 import CapturingModel, query


@pytest.mark.parametrize("bad_source", [False, True])
def test_search_to_write_reuses_current_human_ack_but_still_rejects_bad_source(bad_source):
    current, context = task(), AgentContext(observations=[fetched()])
    current, context = apply_human_update(current, context, message_id="mode", content="Keep the batch-only qualification.",
        expected_fingerprint=requirement_fingerprint(current, context), goal=current.goal + " Retain the batch-only qualification.")
    rows = [{"message_id": "mode", "disposition": "applied", "rationale": "The controller retained the documented condition.",
        "effect": "Keep batch-only applicability in the report and implementation handoff."}]
    search = query("exporter batch limit documentation")
    search["resume_state"]["human_decisions"] = rows
    first_model = CapturingModel([search])
    first = ResearcherAgentV4().step(current, context, AgentServices(model=first_model, tool_catalog=CATALOG))
    assert first.kind == "tool" and first.payload.tool_name == "search.query" and first_model.calls == 1
    context.resume_state = deepcopy(first.resume_state)
    proposal = write(claims=[claim(evidence_event_id="forged-event")] if bad_source else None)
    model = CapturingModel([proposal, deepcopy(proposal)])
    result = ResearcherAgentV4().step(current, context, AgentServices(model=model, tool_catalog=CATALOG))
    assert result.resume_state["human_decisions"] == rows
    if bad_source:
        assert result.kind == "fail" and model.calls == 2
        assert "SOURCE_EVENT_INVALID" in result.payload.message
    else:
        assert result.kind == "tool" and result.payload.tool_name == "files.write" and model.calls == 1
