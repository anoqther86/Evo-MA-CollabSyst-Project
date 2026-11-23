from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace

import pytest

from evo_ma.integration.acceptance_recovery import blocked_product_edits, dispatch_owner_edit, required_input_gaps


def file(name):
    return {"artifact_id":name, "version":1, "sha256":("a" if name=="wind" else "b")*64, "media_type":"text/plain"}


def fixture():
    scope, wind, card = "group:garden", file("wind"), file("card")
    def worker(key,role,refs):
        return {"input":{"task_id":key,"goal":"Prepare handover materials.", "assigned_agent":role,
                         "scope_id":scope,"inputs":refs}, "status":"DONE", "children":[], "dependencies":[]}
    root = worker("lead","coordinator",[])
    root.update(children=["source","inspection","writer"],step_seq=4)
    tasks = {"lead":root, "source":worker("source","researcher",[]),
             "inspection":worker("inspection","reviewer",[wind]), "writer":worker("writer","coder",[wind])}
    tasks["writer"]["dependencies"] = ["source","inspection"]
    def record(ref, owner, path):
        return {"ref":ref, "scopes":[scope], "owner_agent":tasks[owner]["input"]["assigned_agent"],
                "source_task_id":owner, "filename":path}
    row = {"ref":wind,"path":"forecast.txt","verdict":"changes_requested","reason":"The wind unit is missing."}
    state = {"root_task_id":"lead","mode":"real","scopes":{scope:["researcher","reviewer","coder","coordinator"]},
             "tasks":tasks,"budget":{"max_tasks":12,"max_steps":20},
             "scenario":{"actors":[{"slot":"reviewer","instructions":"Check suitability against the operating conditions."}]},
             "artifacts":{"wind:1":record(wind,"source","forecast.txt"),"card:1":record(card,"writer","garden.txt")},
             "events":[{"type":"artifact_review_recorded","scope_id":scope,"task_id":"inspection","data":{"items":[row]}}]}
    return state,root,wind,card


def test_declared_failed_review_cannot_be_hidden_behind_a_different_export():
    state,root,wind,card = fixture()
    proposed = {"artifact_refs":[card]}
    gaps = required_input_gaps(state,root,proposed)
    assert len(gaps)==1 and gaps[0]["ref"]==wind and "wind unit" in gaps[0]["detail"]
    state["tasks"]["writer"]["dependencies"] = ["source"]
    assert not required_input_gaps(state,root,proposed)  # no independent approval imposed
    state["tasks"]["writer"]["dependencies"].append("inspection")
    passed = deepcopy(state["events"][0])
    deferred = deepcopy(passed)
    deferred["data"]["items"][0].update(verdict="unread",reason="Read the revised statement first.")
    state["events"].append(deferred)
    assert required_input_gaps(state,root,proposed)[0]["status"] == "reread"
    assert "Read the revised statement" in required_input_gaps(state,root,proposed)[0]["detail"]
    passed["data"]["items"][0].update(verdict="pass", read_event="verified-reread")
    state["events"].append(passed)
    assert not required_input_gaps(state,root,proposed)


def test_leader_repairs_own_product_as_author_with_exact_review_finding_and_evidence():
    state,root,wind,card = fixture()
    state["artifacts"]["card:1"]["owner_agent"] = "coordinator"
    state["tasks"]["writer"]["input"]["assigned_agent"] = "coordinator"
    reason = 'The notice says “all plots open”. Cite the clearance or mark the closed plot in the notice itself.'
    gap = {"ref":card, "name":"garden.txt", "status":"revise", "origin":"inspection", "detail":reason}
    plans = []
    engine = SimpleNamespace(state=state, _plan=lambda t,p:plans.append(p), _event=lambda *a,**k:None,
                             tools=SimpleNamespace(catalog=lambda role:[]))
    assert dispatch_owner_edit(engine,root,[gap],"ruling")
    [item] = plans[0]["items"]
    assert item["proposed_agent"] == "coordinator" and item["work_order"]["capability"] == "author"
    assert item["input_refs"] == [card,wind] and reason in item["acceptance"][0]
    assert card["sha256"][:12] in item["acceptance"][0] and plans[0]["wait_for"] == [{"local_key":"repair"}]


def test_required_draft_correction_tracks_the_actual_submitted_replacement_and_latest_review():
    state, root, old, replacement = fixture()
    text = "Wind cutoff: 15."
    old["sha256"] = sha256(text.encode()).hexdigest()
    replacement["sha256"] = sha256(b"Wind cutoff: 15 km/h.").hexdigest()
    producer = state["tasks"]["writer"]
    producer["input"]["goal"] = "Correct the missing unit on the wind notice and publish the revised notice."
    record = state["artifacts"]["card:1"]
    record.update(filename="forecast.txt",artifact_io="gateway")
    producer["artifact_refs"] = [replacement]
    producer["observations"] = [
        {"type":"tool","status":"success","request_id":"source","evidence_event_ids":["old-read"],
         "payload":{"ok":True,"request_id":"source","data":{"tool_name":"files.read","artifact_ref":old,
                  "text":text,"sha256":old["sha256"]}}},
        {"type":"tool","payload":{"ok":True,"data":{"tool_name":"files.write","path":"forecast.txt",
                                                   "sha256":replacement["sha256"]}}}]
    submitted = {"artifact_refs":[replacement]}
    gap, = required_input_gaps(state, root, submitted)
    assert (gap["ref"], gap["status"]) == (replacement, "reread")
    decision = deepcopy(state["events"][0])
    decision.update(task_id="second-opinion")
    decision["data"]["items"][0].update(ref=replacement, verdict="pass", read_event="new-read")
    state["events"].append(decision)
    assert not required_input_gaps(state, root, submitted)
    later = deepcopy(decision)
    later["data"]["items"][0].update(verdict="changes_requested", reason="Now check the conversion as well.")
    state["events"].append(later)
    gap, = required_input_gaps(state, root, submitted)
    assert gap["ref"] == replacement and gap["status"] == "revise" and "conversion" in gap["detail"]
    # A separately reviewed output may still rely on unresolved upstream evidence.
    record["filename"] = "visitor-guide.md"
    gap, = required_input_gaps(state, root, submitted)
    assert gap["ref"] == old and gap["status"] == "revise"
    # Even the same filename doesn't prove the original was used to make a replacement.
    record["filename"] = "forecast.txt"
    del producer["observations"][0]
    assert required_input_gaps(state, root, submitted)[0]["ref"] == old


def test_exact_rejected_writer_files_route_to_owner_with_existing_evidence_once():
    state,root,wind,card = fixture()
    blocked=deepcopy(state["tasks"]["writer"])
    blocked.update(status="BLOCKED",dependencies=["missing-sensor"])
    blocked["input"].update(task_id="blocked-writer",inputs=[card])
    state["tasks"]["blocked-writer"]=blocked
    root["children"].append("blocked-writer")
    rejected=deepcopy(state["events"][0])
    rejected["data"]["items"] = [{"ref":card, "path":"garden.txt","verdict":"changes_requested",
                                  "reason":"Omit the unsourced wind speed from the sign."}]
    state["events"].append(rejected)
    gap = blocked_product_edits(state,root)
    assert [g["ref"] for g in gap]==[card]
    sent = []
    engine=SimpleNamespace(state=state,_delegate=lambda t,p:sent.append(p),_event=lambda *a,**k:None)
    assert dispatch_owner_edit(engine,root,gap,"decision")
    assert sent[0]["target_agent"]=="coder" and sent[0]["input_refs"]==[card,wind]
    assert "Omit the unsourced wind speed" in sent[0]["goal"]
    assert not dispatch_owner_edit(engine,root,gap,"decision")
    other=deepcopy(rejected)
    other["scope_id"]="group:other"
    other["data"]["items"][0].update(verdict="pass",read_event="private")
    state["events"].append(other)
    assert blocked_product_edits(state,root)
    other=deepcopy(rejected)
    other["data"]["items"][0].update(verdict="pass",read_event="public")
    state["events"].append(other)
    assert not blocked_product_edits(state,root)


def renamed_notice():
    state, root, old, new = fixture()
    writer = state["tasks"]["writer"]
    old_text = "# Safety notice\nWear blue on the west deck.\n"
    new_text = old_text.replace("blue","green")
    old["sha256"] = sha256(old_text.encode()).hexdigest()
    new["sha256"] = sha256(new_text.encode()).hexdigest()
    writer.update(accepted_writer_products=[new], artifact_refs=[new])
    writer["input"]["goal"] = "Correct the reviewed safety notice and export the final public sign."
    state["events"][0]["data"]["items"][0].update(reason="Replace “blue” with “green” in the notice.",read_event="read-source")
    state["artifacts"]["card:1"].update(filename="public-sign.txt",artifact_io="gateway")
    def observation(req, data):
        return {"type":"tool","status":"success","request_id":req,"evidence_event_ids":["event-"+req],
                "payload":{"request_id":req,"ok":True,"data":data}}
    read = observation("read",{"tool_name":"files.read","artifact_ref":old,"sha256":old["sha256"],"text":old_text})
    write = observation("write",{"tool_name":"files.write","path":"public-sign.txt","sha256":new["sha256"]})
    writer["observations"] = [read, write]
    state["requests"] = {"write":{"task_id":"writer","scope_id":writer["input"]["scope_id"],"status":"DONE",
        "result":deepcopy(write["payload"]),"payload":{"tool_name":"files.write","arguments":{
            "mode":"create","path":"public-sign.txt","content":new_text}}}}
    return state, root, old, new


def test_renamed_literal_edit_needs_latest_exact_review_and_different_unrelated_source_stays_held():
    state, root, old, new = renamed_notice()
    proposed = {"artifact_refs":[new]}
    gap, = required_input_gaps(state,root,proposed)
    assert (gap["ref"],gap["name"],gap["status"]) == (new,"public-sign.txt","reread")
    verdict = deepcopy(state["events"][0])
    verdict.update(task_id="independent-check")
    verdict["data"]["items"][0].update(ref=new,verdict="pass",read_event="read-public-sign")
    state["events"].append(verdict)
    assert not required_input_gaps(state,root,proposed)
    later = deepcopy(verdict)
    later["data"]["items"][0].update(verdict="changes_requested",reason="Check the remaining deck.")
    state["events"].append(later)
    assert required_input_gaps(state,root,proposed)[0]["ref"] == new
    assert required_input_gaps(state,root,proposed)[0]["status"] == "revise"
    # A forwarded sign and a rejected evidence chart are independent obligations.
    chart = dict(old,artifact_id="chart",sha256="c"*64)
    state["artifacts"]["chart:1"] = dict(state["artifacts"]["wind:1"],ref=chart,filename="readings.csv")
    state["tasks"]["writer"]["input"]["inputs"].append(chart)
    state["events"][0]["data"]["items"].append(dict(state["events"][0]["data"]["items"][0],
        ref=chart, path="readings.csv", reason="The instrument calibration has not been checked."))
    assert {g["ref"]["artifact_id"] for g in required_input_gaps(state,root,proposed)} == {"chart",new["artifact_id"]}


@pytest.mark.parametrize("defect", ["partial", "late-read", "wrong-bytes", "sibling", "duplicate-source",
                                    "no-commission", "basis-only", "cross-scope", "unreviewed-source", "ambiguous-product"])
def test_renamed_output_requires_unique_verified_lineage(defect):
    state, root, old, new = renamed_notice()
    writer = state["tasks"]["writer"]
    if defect == "partial":
        writer["observations"][0]["payload"]["truncated"] = True
    elif defect == "late-read":
        writer["observations"].reverse()
    elif defect == "wrong-bytes":
        state["requests"]["write"]["payload"]["arguments"]["content"] += "Changed another assertion."
    elif defect == "sibling":
        state["requests"]["write"]["task_id"] = "another-writer"
    elif defect == "duplicate-source":
        writer["input"]["inputs"].append(dict(old,artifact_id="identical-sibling"))
    elif defect == "no-commission":
        writer["input"]["goal"] = "Prepare a public sign."
    elif defect == "basis-only":
        writer["input"]["goal"] = "Revise the reviewed visitor sign using forecast.txt as an evidence source."
    elif defect == "cross-scope":
        state["requests"]["write"]["scope_id"] = "private:user"
    elif defect == "unreviewed-source":
        state["events"][0]["data"]["items"][0]["read_event"] = None
    else:
        copy = dict(new,artifact_id="shadow")
        state["artifacts"]["shadow:1"] = dict(state["artifacts"]["card:1"],filename="another-sign.txt",ref=copy)
        writer["accepted_writer_products"].append(copy)
        writer["artifact_refs"].append(copy)
        second_write = deepcopy(writer["observations"][1])
        second_write["payload"]["data"]["path"] = "another-sign.txt"
        writer["observations"].append(second_write)
    assert required_input_gaps(state,root,{"artifact_refs":[new]})[0]["ref"] == old


def test_native_gateway_base_ref_proves_a_renamed_edit_without_prose_or_prior_full_read():
    state, root, old, new = renamed_notice()
    del state["tasks"]["writer"]["observations"][0]
    state["events"][0]["data"]["items"][0]["reason"] = "Correct the safety clothing guidance."
    args = state["requests"]["write"]["payload"]["arguments"]
    del args["content"]
    args.update(base_ref=old,edit={"old":"blue","new":"green"})
    assert required_input_gaps(state,root,{"artifact_refs":[new]})[0]["ref"] == new
    args["base_ref"] = dict(old, artifact_id="sibling")
    assert required_input_gaps(state,root,{"artifact_refs":[new]})[0]["ref"] == old
