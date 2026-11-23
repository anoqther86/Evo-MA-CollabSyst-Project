"""Validate a model-selected author action before executing it or accepting its state."""
from copy import deepcopy
import pytest
from pydantic import ValidationError

from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.integration.coder import TeamCoder
from evo_ma.integration.team import _contract_feedback
from evo_ma.providers import MockModelClient


def author(raw, state=None):
    context = AgentContext(resume_state=state or {}, scenario={"work_order":{"capability":"author","extra_tools":[]}})
    task = TaskInput(run_id="edit",task_id="writer",scope_id="group:archive",task_kind="work",
                     assigned_agent="coder",goal="Correct the inventory note and export your file.",acceptance=[])
    return TeamCoder().step(task,context,AgentServices(model=MockModelClient([raw]),tool_catalog=["files.write"]))


TOOL = {"kind":"tool","payload":{"tool_name":"files.write","arguments":{"path":"inventory.md","content":"Revised entry."}}}
SUBMIT = {"kind":"submit","payload":{"result_type":"answer","summary":"Return current version.",
                                   "artifact_refs":[],"evidence_event_ids":[]}}


@pytest.mark.parametrize("base",[TOOL,SUBMIT])
def test_only_bound_checkpoint_echo_can_be_relocated_and_action_fields_survive(base):
    old={"cursor":"edit 2","ids":["A","B"]}
    plain,echo,duplicate = (deepcopy(base) for _ in range(3))
    plain["resume_state"]=old
    echo["payload"]["resume_state"]=old
    duplicate.update(resume_state=old)
    duplicate["payload"]["resume_state"]=old
    expected=author(plain,old)
    assert author(echo,old) == author(duplicate,old) == expected
    assert expected.kind==base["kind"] and expected.resume_state==old
    assert echo["payload"]["resume_state"]==old
    if expected.kind=="tool":
        assert expected.payload.arguments==base["payload"]["arguments"]
        assert expected.payload.tool_name=="files.write"


@pytest.mark.parametrize("mutation",["new_state","conflicting_state","state_type","boolean_as_number","unknown","wrong_action","bad_arguments"])
def test_malformed_or_new_state_is_not_accepted_by_envelope_correction(mutation):
    old={"position":1}
    raw=deepcopy(TOOL)
    raw["payload"]["resume_state"]=old
    if mutation=="new_state": raw["payload"]["resume_state"]={"next_action":"unrequested write"}
    if mutation=="conflicting_state": raw["resume_state"]={"position":2}
    if mutation=="state_type": raw["payload"]["resume_state"]=["unrequested write"]
    if mutation=="boolean_as_number": raw["payload"]["resume_state"]={"position":True}
    if mutation=="unknown": raw["payload"]["untrusted_extra_instruction"]={"operation":"write a different file"}
    if mutation=="wrong_action": raw["kind"]="submit"
    if mutation=="bad_arguments": raw["payload"]["arguments"]=["unrequested write"]
    with pytest.raises(ValidationError) as error:
        author(raw,old)
    guidance=_contract_feedback(error.value)
    assert "unrequested write" not in guidance and "untrusted_extra_instruction" not in guidance
    if mutation in {"new_state","conflicting_state","state_type","boolean_as_number"}:
        assert "payload.resume_state" in guidance and "top level" in guidance and "arguments" in guidance


def test_legitimately_updated_top_level_checkpoint_remains_supported():
    raw={**deepcopy(TOOL),"resume_state":{"progress":"written"}}
    assert author(raw,{"progress":"editing"}).resume_state=={"progress":"written"}
