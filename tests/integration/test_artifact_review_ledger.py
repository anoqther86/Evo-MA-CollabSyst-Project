from copy import deepcopy
from hashlib import sha256

from types import SimpleNamespace
from unittest.mock import Mock

from evo_ma.integration.review_ledger import (dispatch_reread, missing_inspection, pending_file_reviews,
    record_export_names, review_delivery_gap, review_rows, reviewed_leader_handoff, unanchored_decision)


SCOPE = "group:archive"


def candidate(key, name, text, version=1):
    ref = {"artifact_id":key,"version":version,"sha256":sha256(text.encode()).hexdigest(),"media_type":"text/plain"}
    manifest = {"ref":ref,"scopes":[SCOPE],"artifact_io":"gateway","owner_agent":"coder","filename":name}
    data = {"tool_name":"files.read","path":name,"sha256":ref["sha256"],"artifact_ref":ref,"text":text}
    receipt = {"request_id":key,"payload":{"request_id":key,"data":data,"ok":True},
               "evidence_event_ids":["evt-"+key],"type":"tool","status":"success"}
    return ref,manifest,receipt


def fixture(*files):
    state = {"root_task_id":"lead","events":[],"artifacts":{f"{r['artifact_id']}:{r['version']}":m for r,m,_ in files}}
    root = {"input":{"task_id":"lead","assigned_agent":"coordinator","scope_id":SCOPE}}
    return state,root


def assessment(state, files, reads, rows, goal, summary="See the individual findings.", scope=SCOPE):
    task = {"input":{"assigned_agent":"reviewer","task_kind":"work","inputs":files,"goal":goal,"scope_id":scope},
            "resume_state":{"file_verdicts":rows},"observations":reads}
    items = review_rows(state,task,{"summary":summary})
    state["events"].append({"type":"artifact_review_recorded","scope_id":scope,"data":{"items":items}})
    return items


def approved(n):
    return {f"ref{i+1}":{"verdict":"pass","reason":"Dates and quantities agree with the readings."} for i in range(n)}


def test_two_products_require_their_own_read_and_latest_decision():
    a,b = candidate("a","manual.md","How to store records."),candidate("b","log.tsv","date\tquantity")
    state,root = fixture(a,b)
    targets = [a[0],b[0]]
    proposed = {"artifact_refs":targets}
    rows = assessment(state,targets,[a[2]],approved(2),"Check manual.md and log.tsv.")
    assert [r["verdict"] for r in rows] == ["pass","unread"]
    assert "log.tsv" in review_delivery_gap(state,root,proposed)
    assert "manual.md" not in review_delivery_gap(state,root,proposed)
    assessment(state,[b[0]],[b[2]],approved(1),"Reread log.tsv.")
    assert review_delivery_gap(state,root,proposed) is None
    assessment(state,[b[0]],[b[2]],approved(1),"Inspect log.tsv.",summary="log.tsv is NOT YET CLEARED.")
    assert "NOT YET CLEARED" in review_delivery_gap(state,root,proposed)
    state["events"].append({"type":"human_update_applied","scope_id":SCOPE})
    assert "requester amended" in review_delivery_gap(state,root,proposed)


def test_named_missing_product_reexport_and_truncated_reads():
    old = candidate("inventory-old","stock.tsv","a")
    new = candidate("inventory-new","stock.tsv","b")
    letter = candidate("letter","notice.md","Revised opening hours.")
    state,root = fixture(old,new,letter)
    assessment(state,[old[0]],[old[2]],approved(1),"Verify stock.tsv and notice.md.")
    assert "notice.md" in review_delivery_gap(state,root,{"artifact_refs":[letter[0]]})
    assert "exact exported bytes" in review_delivery_gap(state,root,{"artifact_refs":[new[0]]})
    partial = deepcopy(new[2])
    partial["payload"]["data"]["truncated"] = True
    assessment(state,[new[0]],[partial],approved(1),"Check stock.tsv.")
    assert review_delivery_gap(state,root,{"artifact_refs":[new[0]]})
    assessment(state,[new[0]],[new[2]],approved(1),"Check stock.tsv.",scope="private:other")
    assert review_delivery_gap(state,root,{"artifact_refs":[new[0]]})
    assessment(state,[new[0]],[new[2]],approved(1),"Check stock.tsv.")
    assert review_delivery_gap(state,root,{"artifact_refs":[new[0]]}) is None


def test_source_only_opinion_does_not_clear_an_existing_hold():
    file = candidate("brief","input.md","Source data.")
    state,root = fixture(file)
    assessment(state,[file[0]],[file[2]],{"ref1":{"verdict":"reference","reason":"Reference for a separate target."}},
               "Inspect the announcement against input.md.")
    assert review_delivery_gap(state,root,{"artifact_refs":[file[0]]}) is None
    assessment(state,[file[0]],[file[2]],{"ref1":{"verdict":"changes_requested","reason":"Wrong date."}},
               "Check input.md.")
    assessment(state,[file[0]],[file[2]],{"ref1":{"verdict":"reference","reason":"Source for a later draft."}},
               "Check another attachment.")
    assert "Wrong date" in review_delivery_gap(state,root,{"artifact_refs":[file[0]]})


def test_only_verified_export_metadata_names_version():
    r,m,_ = candidate("file","letter.md","Notice")
    state,_ = fixture((r,m,{}))
    m.pop("filename")
    packet = {"ok":True,"artifact_refs":[r],"data":{"tool_name":"artifacts.export","paths":["updates/letter.md"],
              "file_sha256":{"updates/letter.md":r["sha256"]}}}
    record_export_names(state,packet,"private:other")
    assert "filename" not in m
    record_export_names(state,packet,SCOPE)
    assert m["filename"] == "updates/letter.md"


def test_bounded_leader_handoff_needs_independently_cleared_current_product():
    ref,manifest,read = candidate("timetable","openings.html","The doors open at ten.")
    state,root = fixture((ref,manifest,read))
    manifest["source_task_id"] = "writer"
    state["tasks"] = {"lead":root,
        "writer":{"status":"DONE","input":{"scope_id":SCOPE,"inputs":[]}, "accepted_writer_products":[ref]},
        "reader":{"status":"DONE","input":{"assigned_agent":"reviewer","scope_id":SCOPE},"observations":[read]}}
    root["input"].update(goal="Deliver the timetable.",acceptance=[])
    task = {"input":{"task_id":"send","assigned_agent":"coordinator","parent_task_id":"lead","scope_id":SCOPE,"inputs":[ref]},
            "work_order":{"capability":"author"}}
    offered = {"result_type":"answer","artifact_refs":[ref]}
    rows = assessment(state,[ref],[read],approved(1),"Check the timetable.")
    state["events"][-1]["task_id"] = "reader"
    assert reviewed_leader_handoff(state,task,offered) == rows
    clone, clone_manifest, _ = candidate("copy","openings.html","The doors open at ten.")
    clone_manifest.update(owner_agent="coordinator", source_task_id="send")
    state["artifacts"]["copy:1"] = clone_manifest
    copied = {**offered,"artifact_refs":[clone]}
    assert reviewed_leader_handoff(state,task,copied) == rows
    state["events"][-1]["data"].update(requirement_version=1, root_acceptance=[])
    root["requirement_version"] = 2
    assert not reviewed_leader_handoff(state,task,copied)
    root["requirement_version"] = 1
    root["input"]["acceptance"] = ["Approve the revised access time."]
    assert not reviewed_leader_handoff(state,task,copied)
    root["input"]["acceptance"] = []
    clone_manifest["filename"] = "new-guide.html"
    assert not reviewed_leader_handoff(state,task,copied)
    clone_manifest["filename"] = "openings.html"
    changed, changed_manifest, _ = candidate("changed","openings.html","The doors open at eleven.")
    changed_manifest.update(owner_agent="coordinator", source_task_id="send")
    state["artifacts"]["changed:1"] = changed_manifest
    assert not reviewed_leader_handoff(state,task,{**offered,"artifact_refs":[changed]})
    rows[0]["review_scope"] = "requested_edits"
    assert not reviewed_leader_handoff(state,task,offered)
    rows[0].pop("review_scope")
    rows[0]["verdict"] = "changes_requested"
    assert not reviewed_leader_handoff(state,task,offered)
    rows[0]["verdict"] = "pass"
    state["tasks"]["writer"]["accepted_writer_products"] = []
    assert not reviewed_leader_handoff(state,task,offered)
    state["tasks"]["writer"]["accepted_writer_products"] = [ref]
    state["events"].append({"type":"human_update_applied","scope_id":SCOPE})
    assert not reviewed_leader_handoff(state,task,offered)


def test_exact_reread_is_dispatched_once_with_current_target_and_source():
    new = candidate("r","revised.md","Afternoon session is at 16:30.")
    source = candidate("s","hours.md","It starts at 16:30.")
    state,root = fixture(new,source)
    root["input"].update(goal="Independently review both files before delivery.",acceptance=[])
    root["step_seq"] = 3
    state.update(scopes={SCOPE:["coordinator","reviewer"]},budget={"max_tasks":10,"max_steps":20},
                 tasks={"check":{"input":{"scope_id":SCOPE,"inputs":[new[0],source[0]],"goal":"Check the hours."}}})
    state["events"].append({"type":"artifact_review_recorded","scope_id":SCOPE,"task_id":"check",
                            "data":{"items":[{"ref":new[0],"path":"revised.md","owner":"coder","verdict":"unread",
                                              "reason":"The target has not yet been inspected."}]}})
    engine=SimpleNamespace(state=state,_delegate=Mock(),_event=Mock())
    gaps=pending_file_reviews(state,root,{"artifact_refs":[new[0]]})
    assert dispatch_reread(engine,root,gaps,"request-1")
    (_, delegation),_ = engine._delegate.call_args
    assert delegation["input_refs"] == [new[0],source[0]] and delegation["target_agent"]=="reviewer"
    assert not dispatch_reread(engine,root,gaps,"request-1")
    state["events"][-1]["data"]["items"][0]["verdict"]="changes_requested"
    assert not dispatch_reread(engine,root,pending_file_reviews(state,root,{"artifact_refs":[new[0]]}),"later")
    engine._delegate.assert_called_once()


def test_explicit_request_for_final_review_is_preserved_without_earlier_review_task():
    file=candidate("release","shift.md","Published hours")
    state,root=fixture(file)
    root["input"]["goal"]="Please independently check each final file before release."
    assert pending_file_reviews(state,root,{"artifact_refs":[file[0]]})[0]["status"]=="reread"
    root["input"]["goal"]="Please forward the published hours."
    assert not pending_file_reviews(state,root,{"artifact_refs":[file[0]]})


def test_waiting_for_replacement_retains_quote_outcome_and_evidence_until_new_pass():
    old = candidate("old","hours.md","Everyone enters at noon.")
    new = candidate("new","hours.md","Staff enter at noon; visitors at one.",2)
    source = candidate("source","gate-record.md","Staff access only until 13:00.")
    state,root = fixture(old,new,source)
    root["input"].update(goal="Independently review every final file before release.", acceptance=[])
    root["step_seq"] = 2
    state.update(scopes={SCOPE:["coordinator","reviewer"]}, budget={"max_tasks":8,"max_steps":10},
                 tasks={"check":{"input":{"scope_id":SCOPE,"inputs":[old[0],source[0]],"goal":"Check public access."}}})
    votes = {"ref1":{"verdict":"changes_requested","excerpt":"Everyone enters at noon.",
                     "reason":"Check that a visitor reading the sign sees the correct public access time."}}
    assessment(state,[old[0]],[old[2]],votes,"Check hours.md.")
    state["events"][-1]["task_id"] = "check"
    gaps = pending_file_reviews(state,root,{"artifact_refs":[new[0]]})
    engine = SimpleNamespace(state=state,_delegate=Mock(),_event=Mock())
    assert dispatch_reread(engine,root,gaps,"ruling")
    order = engine._delegate.call_args.args[1]
    assert order["input_refs"] == [new[0],source[0]]
    assert old[0]["sha256"][:12] in order["acceptance"][-1]
    assert votes["ref1"]["excerpt"] in order["acceptance"][-1]
    assert votes["ref1"]["reason"] in order["acceptance"][-1]
    assessment(state,[new[0]],[new[2]],approved(1),"Check hours.md.")
    assert not pending_file_reviews(state,root,{"artifact_refs":[new[0]]})


def test_limited_and_publication_review_conditions_are_independent():
    file=candidate("museum","notice.md","Permit starts in 2030.")
    state,root=fixture(file)
    root["input"]["goal"]="Please independently check each final file before release."
    args=(state,[file[0]],[file[2]])
    limited="Check the requested edits only against the previous notice."
    final="Check the factual accuracy of the final document."
    proposed={"artifact_refs":[file[0]]}
    rows=assessment(*args,approved(1),limited)
    assert rows[0]["review_scope"]=="requested_edits" and pending_file_reviews(state,root,proposed)
    assessment(*args,approved(1),final)
    assert not pending_file_reviews(state,root,proposed)
    assessment(*args,{"ref1":{"verdict":"changes_requested","reason":"The withdrawn section still appears."}},limited)
    assessment(*args,approved(1),final)
    gaps=pending_file_reviews(state,root,proposed)
    assert len(gaps)==1 and gaps[0]["review_scope"]=="requested_edits" and gaps[0]["status"]=="revise"
    assessment(*args,approved(1),limited)
    assert not pending_file_reviews(state,root,proposed)


def test_group_documents_require_individual_review_even_if_the_plan_omits_the_reviewer():
    card = candidate("notice", "weather.txt", "Expect high winds.")
    guide = candidate("safety", "checklist.md", "Tie down loose tarps.")
    state, root = fixture(card, guide)
    for _, manifest, _ in (card, guide):
        manifest["source_task_id"] = "writer"
    refs = [card[0], guide[0]]
    state["tasks"] = {"writer":{"input":{"scope_id":SCOPE,"inputs":[]},"status":"DONE","accepted_writer_products":refs}}
    proposed = {"artifact_refs":refs}
    assert [g["ref"] for g in pending_file_reviews(state,root,proposed)] == refs
    assessment(state, [card[0]], [card[2]], approved(1), "Inspect the wind notice.")
    assert [g["ref"] for g in pending_file_reviews(state,root,proposed)] == [guide[0]]
    assessment(state, [guide[0]], [guide[2]], approved(1), "Check the safety checklist.")
    assert not pending_file_reviews(state,root,proposed)


def test_review_of_a_handoff_requires_reading_the_evidence_as_well_as_the_draft():
    card = candidate("label","sample.md","Certified to 50 °C.")
    source = candidate("certificate","cert.txt","Certified operating range is 15–50 °C.")
    state, _ = fixture(card, source)
    task = {"input":{"assigned_agent":"reviewer","scope_id":SCOPE,"task_kind":"work","goal":"Check the label.",
                     "inputs":[card[0],source[0]]}, "observations":[card[2]],
            "resume_state":{"file_verdicts":{"ref1":{"verdict":"pass","reason":"The range matches."},
                                            "ref2":{"verdict":"reference","reason":"Lab certificate."}}},
            "exact_review_targets":[card[0]],"review_support_refs":[source[0]]}
    assert missing_inspection(task,task["resume_state"]) == ("ref2",source[0])
    assert "cert.txt" in review_rows(state,task,{"summary":"Label ready."})[0]["reason"]
    task["observations"].append(source[2])
    assert missing_inspection(task,task["resume_state"]) is None
    assert [r["verdict"] for r in review_rows(state,task,{"summary":"Label ready."})] == ["pass","reference"]


def test_reviewer_must_issue_a_new_pass_after_receiving_requested_version():
    sheet = candidate("output","checklist.md","Always use two labels on this container.")
    state,_ = fixture(sheet)
    t = {"input":{"assigned_agent":"reviewer","scope_id":SCOPE,"task_kind":"work","goal":"Review checklist.md",
                  "inputs":[sheet[0]]},"resume_state":{"file_verdicts":approved(1)},"observations":[]}
    assert missing_inspection(t,t["resume_state"]) == ("ref1",sheet[0])
    t["requested_review_reads"] = [sheet[0]]
    t["observations"].append(sheet[2])
    assert missing_inspection(t,t["resume_state"]) is None
    assert unanchored_decision(t,t["resume_state"]) == "ref1"
    row = t["resume_state"]["file_verdicts"]["ref1"]
    row["excerpt"] = "three labels"
    assert review_rows(state,t,{"summary":"All pass."})[0]["verdict"]=="unread"
    row["excerpt"] = "use two labels"
    assert unanchored_decision(t,t["resume_state"]) is None
    assert review_rows(state,t,{"summary":"Labels match the signed instruction."})[0]["verdict"]=="pass"


def test_relabeling_a_read_rejected_input_does_not_clear_it():
    rejected=candidate("early","hours.md","Open Monday")
    revised=candidate("late","opening_notice.md","Open Tuesday")
    state,root=fixture(rejected,revised)
    revised[1]["source_task_id"]="editor"
    state["tasks"]={"editor":{"input":{"scope_id":SCOPE,"inputs":[rejected[0]]},"observations":[rejected[2]]}}
    assessment(state,[rejected[0]],[rejected[2]],{"ref1":{"verdict":"changes_requested","reason":"Wrong day."}},
               "Inspect the published hours.")
    assert pending_file_reviews(state,root,{"artifact_refs":[revised[0]]})[0]["status"]=="reread"
    assessment(state,[revised[0]],[revised[2]],approved(1),"Check the new announcement.")
    assert not pending_file_reviews(state,root,{"artifact_refs":[revised[0]]})


def test_rejecting_without_opening_the_file_requests_inspection_instead_of_unfounded_rework():
    article = candidate("guide", "guide.md", "The collection closes on Wednesday.")
    state, _ = fixture(article)
    task = {"input":{"assigned_agent":"reviewer","task_kind":"work","inputs":[article[0]],
            "goal":"Check the collection date.","scope_id":SCOPE},"observations":[],
            "resume_state":{"file_verdicts":{"ref1":{"verdict":"changes_requested","reason":"Wrong closing day."}}}}
    assert missing_inspection(task, task["resume_state"]) == ("ref1", article[0])
    assert review_rows(state, task, {"summary":"Wrong day."})[0]["verdict"] == "unread"
    task["requested_review_reads"] = [article[0]]
    task["observations"] = [article[2]]
    assert unanchored_decision(task, task["resume_state"]) == "ref1"
    task["resume_state"]["file_verdicts"]["ref1"]["excerpt"] = "closes on Wednesday"
    assert review_rows(state, task, {"summary":"Correct the day to Thursday."})[0]["verdict"] == "changes_requested"


def test_public_retrieval_preview_requires_matching_citation_reads_and_scoped_completed_handoff():
    from evo_ma.contracts import TaskInput
    from evo_ma.integration.supplied import reviewed_citations
    url = "https://archive.example/bridge-opening"
    brief = candidate("brief", "notes.md", "Works have finished.")
    guide = candidate("guide", "access.md", "Construction has ended. [Archive](" + url + ")")
    state, _ = fixture(brief, guide)
    brief[1].update(owner_agent="researcher", source_task_id="author")
    guide[1]["source_task_id"] = "publisher"
    task = TaskInput(schema_version="1", run_id="bridge", task_id="check",assigned_agent="reviewer",
                     scope_id=SCOPE, goal="Verify the access guide.",inputs=[guide[0]])
    fetched = {"type":"tool","status":"success","evidence_event_ids":["fetch-evt"],"request_id":"fetch",
               "payload":{"request_id":"fetch","ok":True,"data":{"tool_name":"search.fetch","url":url,
               "source_origin":"public_web_fetch","body_fetched":True,"text":"Archive. 4 November. Works have finished."}}}
    state["tasks"] = {"author":{"input":{"scope_id":SCOPE},"status":"DONE","observations":[fetched],
                                "artifact_refs":[brief[0]]},
                      "publisher":{"input":{"scope_id":SCOPE,"inputs":[brief[0]]},"status":"DONE",
                                   "artifact_refs":[guide[0]],"observations":[brief[2]]},
                      "check":{"observations":[guide[2]]}}
    msg, = reviewed_citations(state, task)
    assert url in msg.content and "4 November" in msg.content and "fetch-evt" in msg.content
    fetched["payload"]["data"]["url"] = url + "-unrelated"
    assert not reviewed_citations(state, task)
    fetched["payload"]["data"]["url"] = url
    state["tasks"]["publisher"]["observations"].clear()
    assert not reviewed_citations(state, task)
    state["tasks"]["publisher"]["observations"] = [brief[2]]
    state["tasks"]["author"]["input"]["scope_id"] = "private:other"
    assert not reviewed_citations(state, task)
