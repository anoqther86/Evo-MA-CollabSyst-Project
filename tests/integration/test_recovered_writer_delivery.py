"""An intact prior hand-in may be submitted for fresh review after a verified current re-export."""
import hashlib
import pytest
from evo_ma.integration.output_receipts import current_authored_files, file_inventory, output_gap
from evo_ma.integration.review_ledger import pending_file_reviews


def group_run():
    scope = "group:library"
    writer = {"input":{"task_id":"binder","run_id":"retry","task_kind":"work","parent_task_id":"lead",
                       "scope_id":scope,"assigned_agent":"coder","goal":"Revise the two documents and export each corrected file.",
                       "acceptance":["Deliver notice.md and leaflet.md with the confirmed dates."],"inputs":[]},
              "revision_working_files":[], "observations":[], "status":"READY"}
    state = {"root_task_id":"lead","tasks":{"binder":writer},"artifacts":{},"events":[],"requests":{},
             "retry_candidates":[{"origin":"returned-bundle","slot":"coder","files":{}}]}
    returned, texts = [], {}
    def record(key, data, refs=()):
        receipt = {"request_id":key,"ok":True,"data":data,"artifact_refs":list(refs)}
        state["requests"][key] = {"task_id":"binder","scope_id":scope,"status":"DONE","result":receipt}
        writer["observations"].append({"request_id":key,"evidence_event_ids":["evt-"+key],
                                       "type":"tool","status":"success","payload":receipt})
    for i,path in enumerate(["notice.md","leaflet.md"]):
        text = f"Confirmed schedule for service {i}: 14 October"
        src = {"artifact_id":f"prior-{i}","version":3,"sha256":hashlib.sha256(text.encode()).hexdigest(),
               "media_type":"text/markdown"}
        out = {**src,"artifact_id":f"new-{i}","version":1}
        older = f"proof-{i}.md"
        manifest = {"owner_agent":"coder","scopes":[scope]}
        state["artifacts"][f"prior-{i}:3"] = {**manifest, "ref":src, "source_task_id":"prior-returned-bundle",
            "artifact_io":"revision_input","revision_origin":"returned-bundle","filename":older}
        state["artifacts"][f"new-{i}:1"] = {**manifest, "ref":out, "source_task_id":"binder",
            "artifact_io":"gateway","filename":path}
        writer["input"]["inputs"].append(src)
        writer["revision_working_files"].append({"ref":src,"source":older,"path":path})
        state["retry_candidates"][0]["files"][older] = src
        record("import-"+str(i),{"tool_name":"artifacts.import","artifact_ref":src,"paths":[path]})
        record("export-"+str(i),{"tool_name":"artifacts.export","paths":[path],"file_sha256":{path:out["sha256"]}},[out])
        returned.append(out)
        texts[out["artifact_id"]] = {path:text}
    class Gateway:
        def inspect(self,ref,scope):
            return texts[ref["artifact_id"]]
    return state,writer,returned,Gateway()


def test_complete_recovered_bundle_can_reach_independent_check_only():
    state,writer,returned,gateway=group_run()
    scope = writer["input"]["scope_id"]
    files = file_inventory(state,scope,returned,gateway,writer=True)
    assert len(current_authored_files(writer,files,[]))==2
    assert output_gap(writer,{"summary":"Delivered the revised versions."},files,root=False) is None
    assert "accepted_writer_products" not in writer
    # Even a subsequent leader checkpoint cannot clear the current IDs without an independent review.
    writer.update(status="DONE",accepted_writer_products=returned)
    root = {"input":{"task_id":"lead","assigned_agent":"coordinator","scope_id":scope,"goal":"Deliver two guides."}}
    gaps=pending_file_reviews(state,root,{"artifact_refs":returned})
    assert len(gaps)==2 and all(g["status"]=="reread" for g in gaps)


@pytest.mark.parametrize("invalid", ["omission","other-owner","other-scope","never-submitted","not-assigned",
                                    "no-import","no-export","stale-write","no-acceptance","input-ref"])
def test_unverified_or_partial_recovered_bundle_does_not_count_as_new_authorship(invalid):
    state,writer,returned,gateway=group_run()
    scope=writer["input"]["scope_id"]
    if invalid=="omission": returned=returned[:1]
    if invalid=="other-owner": state["artifacts"]["prior-0:3"]["owner_agent"]="researcher"
    if invalid=="other-scope": state["artifacts"]["prior-0:3"]["scopes"]=["group:neighbor"]
    if invalid=="never-submitted": state["retry_candidates"][0]["files"].pop("proof-0.md")
    if invalid=="not-assigned": writer["revision_working_files"]=[]
    if invalid=="no-import": state["requests"]["import-0"]["status"]="CANCELLED"
    if invalid=="no-export": state["requests"]["export-0"]["status"]="CANCELLED"
    if invalid=="stale-write":
        data={"tool_name":"files.write","path":"notice.md","sha256":"e"*64}
        receipt={"request_id":"later","ok":True,"data":data}
        state["requests"]["later"]={"task_id":"binder","scope_id":scope,"status":"DONE","result":receipt}
        writer["observations"].append({"type":"tool","status":"success","request_id":"later","payload":receipt,
                                       "evidence_event_ids":["evt-edit"]})
    if invalid=="no-acceptance": writer["input"]["acceptance"]=[]
    if invalid=="input-ref": returned[0]=writer["input"]["inputs"][0]
    files = file_inventory(state,scope,returned,gateway,writer=True)
    assert not current_authored_files(writer,files,[])
    assert output_gap(writer,{"summary":"Delivered notice.md and leaflet.md."},files,root=False) is not None
