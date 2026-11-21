from hashlib import sha256
import importlib.util
from pathlib import Path

import pytest


path = Path(__file__).resolve().parents[2] / "scripts/integration/four_release_lineage.py"
spec = importlib.util.spec_from_file_location("four_release_lineage", path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def replay(control=None):
    scope, filename = "group:museum", "program.py"
    def ref(name, version, text):
        return {"artifact_id":name, "version":version, "sha256":sha256(text.encode()).hexdigest(),
                "media_type":"text/x-python"}
    base, fixed, final = ref("first",1,"original"), ref("first",2,"fixed"), ref("later",1,"fixed")
    public, qa = {"public": "test digest"}, {"public": "test digest", "qa": "acceptance digest"}
    state = {"run_id":"museum", "status":"DONE", "root_task_id":"root", "events":[], "requests":{}, "artifacts":{},
             "tasks":{}, "scenario":{"scope_id":scope, "actors":[{"slot":"coder","actor_id":"dev"}]}}
    for task, role, parent, inputs, outputs, status in (
        ("root","coordinator",None,[],[final],"DONE"), ("a","coder","root",[],[fixed],"BLOCKED"),
        ("b","coder","root",[fixed],[final],"DONE"), ("q1","reviewer",None,[fixed],[],"BLOCKED"),
        ("q2","reviewer",None,[final],[],"DONE")):
        state["tasks"][task] = {"input":{"run_id":"museum","task_id":task,"assigned_agent":role,"scope_id":scope,
                                         "parent_task_id":parent,"inputs":inputs},
                                "status":status,"artifact_refs":outputs,"observations":[]}
    tasks = state["tasks"]
    tasks["a"].update(revision=1, review_task_id="q1")
    tasks["b"].update(review_task_id="q2")
    tasks["q1"].update(review_of="a", formal_review={"verdict":"blocked","reviewed_artifacts":[fixed]})
    tasks["q2"].update(review_of="b", formal_review={"verdict":"pass","reviewed_artifacts":[final],
                                                    "evidence_event_ids":["final-qa"]})
    tasks["a"]["observations"] = [{"type":"review","request_id":"q1","payload":{
        "verdict":"changes_requested","reviewed_artifacts":[base],"issues":[{"evidence_event_ids":["fail"]}]}}]
    for r, owner in ((base,"a"), (fixed,"a"), (final,"b")):
        state["artifacts"][f"{r['artifact_id']}:{r['version']}"] = {"ref":r,"owner_agent":"coder","scopes":[scope],
                                                                    "artifact_io":"gateway","source_task_id":owner}
    def event(id, task, kind, data):
        seq = len(state["events"])+1
        state["events"].append({"seq":seq,"event_id":id,"task_id":task,"scope_id":scope,"type":kind,
                                "data":data,"timestamp":f"2026-01-01T00:00:{seq:02d}Z"})
    def tool(id, task, name, args, data, exported=None):
        event(id, task, "tool_receipt", {"ok":True, "request_id":id})
        state["requests"][id] = {"type":"tool","status":"DONE","scope_id":scope,"request_id":id,"task_id":task,
            "payload":{"tool_name":name,"arguments":args},
            "result":{"request_id":id,"ok":True,"truncated":False,"artifact_refs":exported or [],
                      "data":{"tool_name":name,**data}}}
    def export(id, task, r):
        tool(id,task,"artifacts.export",{"paths":[filename]},
             {"paths":[filename],"artifact_refs":[r],"file_sha256":{filename:r["sha256"]}},[r])
    def execution(id,task,r,suite=None,passed=True):
        data = {"artifact_refs":[r],"sandbox_verification_id":"verified","source_sha256":r["sha256"],
                "exit_code":0 if passed else 1}
        if suite:
            tool(id,task,"code.test",{"artifact_refs":[r]},
                 {**data,"suite_hashes":suite,"tests_run":8 if suite == qa else 5,"passed":passed})
        else:
            tool(id,task,"code.run",{"artifact_refs":[r],"entry":filename},{**data,"output":"HOLD"})
    export("base","a",base)
    execution("public-baseline","a",base,public)
    execution("fail","q1",base,qa,False)
    event("reject","q1","action",{"kind":"submit"})
    tool("fix","a","files.write",{"mode":"update","path":filename,"expected_hash":base["sha256"],"content":"fixed"},
         {"path":filename,"sha256":fixed["sha256"]})
    export("revision","a",fixed)
    execution("public-revision","a",fixed,public)
    execution("original-demo","a",fixed)
    execution("old-qa","q1",fixed,qa)
    event("blocked","q1","task_terminal",{"status":"BLOCKED"})
    event("registered","b","task_registered",{"agent":"coder","parent_task_id":"root"})
    tool("read","b","files.read",{"artifact_ref":fixed},
         {"artifact_ref":fixed,"path":filename,"text":"fixed","truncated":False,"sha256":fixed["sha256"]})
    tool("import","b","artifacts.import",{"artifact_ref":fixed,"destination":"."},{"artifact_ref":fixed,"paths":[filename]})
    export("repack","b",final)
    execution("public-final","b",final,public)
    execution("new-demo","b",final)
    execution("final-qa","q2",final,qa)
    event("pass","q2","task_terminal",{"status":"DONE"})
    event("deliver","root","task_terminal",{"status":"DONE"})
    if control == "identical-unrelated":
        unrelated = {**fixed,"artifact_id":"unrelated"}
        state["requests"]["read"]["payload"]["arguments"]["artifact_ref"] = unrelated
        state["requests"]["read"]["result"]["data"]["artifact_ref"] = unrelated
    if control == "unread":
        del state["requests"]["read"]
    if control == "qa-scope":
        state["requests"]["final-qa"]["scope_id"] = "group:elsewhere"
    if control == "qa-version":
        state["requests"]["final-qa"]["result"]["data"]["artifact_refs"] = [fixed]
    if control == "out-of-order":
        next(e for e in state["events"] if e["event_id"] == "read")["seq"] = 1
    def contents(r):
        if control == "changed-content" and r == final:
            return {filename:"different content"}
        return {filename:"original" if r == base else "fixed"}
    return module.release_lineage(state,[final],contents,filename,base["sha256"],public,qa)


def test_verified_redispatched_version():
    result = replay()
    assert result["verified"] and result["actor"] == "dev" and len(result["events"]) == 19
    assert result["first_formal_review"] == "blocked"
    assert result["repaired"]["artifact_id"] != result["delivered"]["artifact_id"]


@pytest.mark.parametrize("control", ["identical-unrelated","unread","qa-scope","qa-version","out-of-order","changed-content"])
def test_unproven_redispatch_is_not_accepted(control):
    assert not replay(control)["verified"]
