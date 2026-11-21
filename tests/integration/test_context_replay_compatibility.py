"""The session roster is an optional extension to archived v1 role packets."""

import json

from evo_ma.contracts import AgentContext, Budget, RoleExecutionRequest, TaskInput


def test_archived_context_has_an_exact_round_trip_including_empty_fields():
    archived = {"phase": "work", "messages": [], "observations": [], "memories": [],
                "resume_state": {"cursor": 1}, "remaining_budget": Budget().model_dump()}
    context = AgentContext.model_validate(archived)
    assert context.scenario == {}
    assert context.model_dump() == archived
    assert json.loads(context.model_dump_json()) == archived
    assert AgentContext.model_validate({**archived, "scenario": {}}).model_dump(mode="json") == archived


def test_real_scenario_survives_nested_serialization_and_restoration():
    roster = {"actor_id": "desk_lead", "scope_id": "group:records", "open_children": []}
    task = TaskInput(run_id="batch", task_id="lead", assigned_agent="coordinator",
                     scope_id="group:records", goal="Check the packing list.")
    request = RoleExecutionRequest(execution_id="e1", step_seq=1, revision=0, task=task,
                                   context=AgentContext(scenario=roster))
    packet = request.model_dump(mode="json")
    assert packet["context"]["scenario"] == roster
    assert RoleExecutionRequest.model_validate(packet).context.scenario == roster
