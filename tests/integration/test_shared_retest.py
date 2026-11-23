import hashlib

import pytest

from evo_ma.contracts import AgentContext,AgentServices,Observation,TaskInput
from evo_ma.integration.coder import TeamCoder
from evo_ma.providers import MockModelClient

OLD = hashlib.sha256(b"old application").hexdigest()
MANIFEST = hashlib.sha256(b"declaration").hexdigest()
NEW = hashlib.sha256(b"corrected application").hexdigest()


def test_coder_export_and_retest_include_real_new_reference_and_preserve_other_inputs():
    decision, model, context, task, current, original = scenario(NEW)
    assert decision.kind == "tool" and decision.payload.tool_name == "artifacts.export"
    assert decision.payload.arguments == {"paths":["inventory.py"]}
    # The writer has not yet exported these bytes; only this authentic, later export
    # can supply the ref used by the next code.test action.
    context.observations.append(observation("new-export","artifacts.export",artifact_refs=[current],paths=["inventory.py"],
                                               file_sha256={"inventory.py":NEW}))
    fresh = step(task,context,model)
    assert fresh.payload.tool_name == "code.test" and fresh.payload.arguments["artifact_refs"] == [current, original[1]]
    context.observations.append(observation("new-test","code.test",passed=True,exit_code=0,tests_run=2,
        sandbox_verification_id="offline",artifact_refs=[current,original[1]]))
    # A successful retest is followed by the author's normal decision. No automatic loop or submission.
    finish = step(task,context,model)
    assert finish.kind == "fail" and finish.payload.message == "Finish manually"


@pytest.mark.parametrize("case",["identical","other_path","other_snapshot","unverified_write","human","missing_export_grant"])
def test_coder_ignores_unrelated_or_unverified_writes_and_human_interruption(case):
    result,_,_,_,_,original = scenario(OLD if case=="identical" else NEW,case)
    assert result.payload.tool_name=="code.test"
    assert result.payload.arguments["artifact_refs"] == (original[:1] if case=="other_snapshot" else original)


def observation(key, tool, *, artifact_refs=None, **data):
    exported=artifact_refs if tool=="artifacts.export" else []
    if artifact_refs is not None and not exported:
        data["artifact_refs"]=artifact_refs
    return Observation(type="tool",status="success",request_id=key,evidence_event_ids=["evt-"+key],
        payload={"ok":True,"request_id":key,"artifact_refs":exported,"data":{"tool_name":tool,**data}})


def step(task,ctx,model,catalog=("artifacts.export","code.test")):
    return TeamCoder().step(task,ctx,AgentServices(model=model,tool_catalog=list(catalog)))


def scenario(written, case=""):
    def ref(name,digest,media):
        return {"artifact_id":name,"version":1,"sha256":digest,"media_type":media}
    base=[ref("source",OLD,"text/x-python"),ref("check",MANIFEST,"application/json")]
    updated=ref("corrected",written,"text/x-python")
    file_hashes={"inventory.py":OLD,"shared-check.json":MANIFEST}
    assigned=TaskInput(run_id="r",scope_id="group:r",task_id="writer",assigned_agent="coder",
                       goal="Fix the normal shared inventory use and test the corrected files.")
    write=observation("write","files.write",path="other.py" if case=="other_path" else "inventory.py",sha256=written)
    if case=="unverified_write":
        write.payload["request_id"]="another"
    ctx=AgentContext(scenario={"requires_shared_contention":"exclusive"},observations=[
        observation("original","artifacts.export",artifact_refs=base,paths=list(file_hashes),file_sha256=file_hashes),
        observation("failed","code.test",artifact_refs=base,exit_code=1,tests_run=1,passed=False,
            sandbox_verification_id="offline",shared_contention={"clients":2,"entry":"inventory.py","mode":"exclusive",
                "status":"failed","reason":"The other user crashed.","file_hashes":file_hashes}),write])
    if case=="human":
        ctx.observations.append(Observation(type="human",status="success",request_id="amendment",
                                           payload={"message":"Switch to another implementation"}))
    model=MockModelClient([{"kind":"tool","payload":{"tool_name":"code.test",
                          "arguments":{"artifact_refs":base[:1] if case=="other_snapshot" else base}}},
                         {"kind":"fail","payload":{"error_code":"DEPENDENCY_FAILED","message":"Finish manually","recoverable":True}}])
    tools=["code.test"] if case=="missing_export_grant" else ["artifacts.export","code.test"]
    return step(assigned,ctx,model,tools),model,ctx,assigned,updated,base
