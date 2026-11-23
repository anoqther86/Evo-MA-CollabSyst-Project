from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, AgentServices, Message, TaskInput, canonical_json
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.supplied import _source_passages, citation_sources, pinned_read, receipt_digest
from evo_ma.integration.team import TeamReviewer
from evo_ma.providers import MockModelClient
import pytest


def test_review_format_feedback_names_the_field_and_preserves_the_verdict():
    from evo_ma.integration.document_review import _validate
    text = "Turn left at the flag."
    reads = {"ref1":{"payload":{"data":{"text":text}}}}
    row = {"verdict":" CHANGES_REQUESTED ","reason":"Correct the direction.","excerpt":text}
    assert _validate({"ref1":row}, reads, set(), {"ref1"})["ref1"]["verdict"] == "changes_requested"
    for key, value in (("verdict","uncertain"),("reason","x"*601),("excerpt",None)):
        with pytest.raises(ValueError, match=f"ref1[.]{key}"):
            _validate({"ref1":{**row,key:value}}, reads, set(), {"ref1"})


def assess(tmp_path, source, title, response, goal="Check the visitor bulletin against the signed source."):
    gateway = PhaseToolGateway(tmp_path)
    task = TaskInput(run_id="museum",task_id="inspection",scope_id="group:conservation",
                     assigned_agent="reviewer",goal=goal)
    refs = [gateway.supplied_file(task.run_id,task.scope_id,name,text,"material") for name,text in
            [("permit.md",source),("bulletin.md",title)]]
    task = TaskInput.model_validate({**task.model_dump(),"inputs":refs})
    context = AgentContext(scenario={"review_support_refs":[refs[0]["artifact_id"]],
        "review_target_refs":[refs[1]["artifact_id"]],"input_filenames":{ref["artifact_id"]:name for ref,name in
        zip(refs,["permit.md","bulletin.md"])}},observations=[pinned_read(gateway,task,ref) for ref in refs])
    reviewer = TeamReviewer(source_mode="local_only",temporal_policy=TemporalPolicy(as_of="2030-11-22"))
    votes = {"ref1":{"verdict":"reference","excerpt":"","reason":"Signed permit."},
             "ref2":{"verdict":"pass","excerpt":title.splitlines()[0],"reason":"The notice matches the source."}}
    model = MockModelClient([{**votes, **({"source_alignment":response} if response else {})}]*2)
    result = reviewer.step(task,context,AgentServices(model=model,tool_catalog=["files.read"]))
    return result,model.calls


def judgment(relation,quote,reason,frame=""):
    return {"relation":relation,"source_alias":"ref1","source_quote":quote,"frame_quote":frame,"reason":reason}


def test_museum_whole_and_relative_date_override_a_superficial_pass(tmp_path):
    composition = "The restoration plan comprises three inspections."
    start = "Effective in 2030, all galleries must implement the restoration plan."
    article = "# Museum mandates one inspection\nAll galleries must comply from next year onward."
    result,calls = assess(tmp_path,start+" "+composition,article,{
        "c1":judgment("same_event",start,"Both identify the same change."),
        "c2":judgment("equivalent_whole",composition,"The headline calls an inspection the complete plan.")})
    assert calls==1 and result.kind=="submit"
    vote = result.resume_state["file_verdicts"]["ref2"]
    assert vote["verdict"]=="changes_requested"
    assert "2030" in vote["reason"] and "next year" in vote["reason"] and composition[:-1].lower() in vote["reason"].lower()


def test_correct_summary_and_actual_single_unit_remain_publishable(tmp_path):
    start = "Starting in 2031, tenants will receive a water audit."
    composition = "The inspection includes three stages."
    result,calls = assess(tmp_path,start+" "+composition,"# One inspection for the building\nTenants can book it next year.",{
        "c1":judgment("same_event",start,"Relative date resolves to 2031."),
        "c2":judgment("same_unit",composition,"The inspection itself has stages.")})
    assert calls==1 and result.resume_state["file_verdicts"]["ref2"]["verdict"]=="pass"
    result,calls = assess(tmp_path,composition,"# How the building inspection works",{
        "c1":judgment("same_unit",composition,"The source names the same inspection.")})
    assert result.resume_state["file_verdicts"]["ref2"]["verdict"]=="pass"
    result,calls = assess(tmp_path,composition,"# Safer buildings in three stages",{})
    assert calls==1 and result.resume_state["file_verdicts"]["ref2"]["verdict"]=="pass"


def test_named_member_and_historically_anchored_voice_remain_publishable(tmp_path):
    source = "Starting in 2030, service resumes. The package includes two workshops. The first workshop is about glazing."
    frame = 'In the 2029 letter the curator wrote: “We reopen next year.”'
    result,calls = assess(tmp_path,source,"# First workshop covers glazing\n"+frame,{
        "c1":judgment("separately_anchored","Starting in 2030, service resumes.","Curator spoke in 2029.",frame),
        "c2":judgment("one_member","The first workshop is about glazing.","Bulletin describes only the first workshop.")})
    assert calls==1 and result.resume_state["file_verdicts"]["ref2"]["verdict"]=="pass"


def test_fabricated_source_evidence_cannot_clear_an_unexamined_date(tmp_path):
    result,calls = assess(tmp_path,"Effective in 2030, all lockers must close.","# Locker access\nLockers close next year.",{
        "c1":judgment("same_event","Effective in 2031, all lockers must close.","It matches.")})
    assert calls==2 and result.kind=="submit" and result.resume_state["file_verdicts"]["ref2"]["verdict"]=="unread"


def test_source_dateline_alone_does_not_make_the_effective_year_relative(tmp_path):
    source = "Effective on 2030-03-24, the east gate closes."
    frame = "A notice published in 2030 describes the new gate."
    result,calls = assess(tmp_path,source,"# Gate opening hours\n"+frame+" The closure starts next year.",{
        "c1":judgment("separately_anchored",source,"Using the year of the cited notice.",frame)})
    row = result.resume_state["file_verdicts"]["ref2"]
    assert calls==1 and row["verdict"]=="changes_requested" and "2030-03-24" in row["reason"]


def test_component_count_and_lower_bound_in_a_non_news_document(tmp_path):
    source = "The schedule comprises at least three deliveries."
    header = "# Schedule for deliveries\n"
    for incorrect in ("The schedule comprises four deliveries.", "The schedule comprises three deliveries."):
        result,calls = assess(tmp_path,source,header+incorrect,{"c1":judgment("same_total",source,
            "Both counts describe the same contract schedule.")})
        row = result.resume_state["file_verdicts"]["ref2"]
        assert calls==1 and row["verdict"]=="changes_requested" and "at least three deliveries" in row["reason"]
    result,calls = assess(tmp_path,source,header+"The schedule comprises at least two deliveries.",{})
    assert calls==1 and result.resume_state["file_verdicts"]["ref2"]["verdict"]=="pass"


def test_limited_edit_comparison_cannot_certify_facts_or_be_forced_to_research(tmp_path):
    from evo_ma.integration.document_scope import edits_only
    goal = "Compare the revised notice with the old notice. Check the requested edits only."
    source = "Effective in 2030, the plan comprises two inspections. The old notice included a spare-copy section."
    article = "# Mandatory gallery inspection\nAll galleries must comply from next year onward."
    result,calls = assess(tmp_path,source,article,None,goal)
    assert calls==1 and result.resume_state["review_scope"]=="requested_edits"
    assert result.payload.summary.startswith("Requested edit compliance only")
    assert not edits_only("Check the requested edits and verify factual accuracy.")


def test_failed_semantic_annotation_returns_other_verified_findings_immediately(tmp_path):
    source = ("Effective in 2030, all museum galleries must implement the restoration plan. "
              "The plan comprises three inspections.")
    article = ("# Museum mandates one inspection\nEffective in 2030 all museum galleries adopt the restoration plan. "
               "Restoration work for all museum galleries starts next year.")
    malformed = {"c1":judgment("separately_anchored",source,"The claimed alternate frame lacks a year.","Restoration work"),
                 "c2":judgment("same_unit","The plan comprises three inspections.","One inspection is the whole.")}
    result,calls = assess(tmp_path,source,article,malformed)
    verdict = result.resume_state["file_verdicts"]["ref2"]
    assert calls==1 and verdict["verdict"]=="changes_requested"
    assert "2030" in verdict["reason"] and "complete plan" in verdict["reason"]


def test_same_claim_can_use_a_verified_passage_id(tmp_path):
    source = "Effective in 2031, the northern entrance closes."
    result,calls = assess(tmp_path,source,"# Entry times\nThe northern entrance will close next year.",{
        "c1":judgment("same_event","p1","2031 is the next calendar year.")})
    assert calls==1 and result.resume_state["file_verdicts"]["ref2"]["verdict"]=="pass"

def test_verified_source_context_carries_the_continuation_and_excludes_foreign_quotes():
    source = "Inspection register. " + "Archive heading. "*75
    quote = "Beginning in 2030, the plan comprises two stages."
    description = " The first is restoration. The second includes several inspections."
    url,event = "https://example.org/register","evidence-1"
    body = source+quote+description
    claims = [dict(quote=quote,source_url=url,evidence_event_id=event),
              dict(quote="Private unreleased plans.",source_url=url,evidence_event_id=event)]
    researcher = {"observations":[{"type":"tool","status":"success","payload":{"ok":True,
        "data":{"tool_name":"files.write","sha256":"verified","validated_claims":claims}}}]}
    verified = _source_passages(researcher,{"sha256":"verified"},event,url,body)
    assert verified==[quote+description]
    assert not _source_passages(researcher,{"sha256":"other"},event,url,body)
    assert not _source_passages(researcher,{"sha256":"verified"},"other-event",url,body)
    entry = [{"url":url,"retrieval_event":event,"page_excerpt":"Inspection register.","cited_passages":verified}]
    message = Message(sender="system",scope_id="group:museum",message_id="review-citations-"+receipt_digest(entry)[:24],
                      content="Retrieval receipts.\n"+canonical_json(entry))
    assert citation_sources([message])["fetch1"]["text"].endswith(description)
    assert not citation_sources([message.model_copy(update={"sender":"human"})])
