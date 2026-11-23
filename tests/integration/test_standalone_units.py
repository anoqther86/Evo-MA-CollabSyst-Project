from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.integration import standalone_units as channel
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.supplied import pinned_read
from evo_ma.integration.team import TeamReviewer
from evo_ma.providers import MockModelClient
import pytest


def test_confirmed_defect_survives_an_incomplete_check_without_releasing_other_files():
    source = "The survey combined teams from four wards. Four wards jointly restored 12 bridges."
    title = "North Ward Restored 12 bridges"
    other = "The river crossing opens on Tuesday."
    units = {"u1":{"target":"r1","unit":"headline","text":title},
             "u2":{"target":"r1","unit":"newsletter","text":other},
             "u3":{"target":"r2","unit":"caption","text":other}}
    def unanchored(q):
        return [{"relation":"qualified","quote":q,"source":"","evidence":"","finding":"Locally qualified."}]
    checks = {"u1":[{"relation":"no_claim","quote":title,"source":"","evidence":"","finding":"A label."}],
              "u2":unanchored(other),"u3":unanchored(other)}
    votes = {r:{"verdict":"pass","excerpt":other,"reason":"Completed."} for r in ("r1","r2")}
    channel.apply(checks,units,{"field":source},{"r1":title+"\n"+other,"r2":other},votes)
    assert votes["r1"]["verdict"] == "changes_requested" and title in votes["r1"]["excerpt"]
    assert votes["r2"]["verdict"] == "unread"
    with pytest.raises(ValueError, match="local qualification"):
        channel.apply({"u3":checks["u3"]},{"u3":units["u3"]},{},{"r2":other},votes)


def test_unit_blocker_survives_whole_file_pass_and_corrected_copy_passes(tmp_path):
    source = "Four wards jointly restored 12 bridges. The proposed reopening date is not confirmed."
    wrong = "# North Ward restores 12 bridges\n\n## Caption\n27 bridges open tomorrow.\n\n## Verification\nThe 27 openings are unconfirmed."
    corrected = "# Four wards jointly restore 12 bridges\n\n## Caption\nThe reopening date is not confirmed."
    task = TaskInput(run_id="field",task_id="review",scope_id="group:water",
                     assigned_agent="reviewer",goal="Check the headline and caption of the public bulletin for release.")
    gateway = PhaseToolGateway(tmp_path)
    support = gateway.supplied_file("field","group:water","log.txt",source,"material")
    for i,body in enumerate((wrong,corrected)):
        ref = gateway.supplied_file("field","group:water","bulletin.md",body,"current"+str(i))
        current = task.model_copy(update={"inputs":TaskInput.model_validate({**task.model_dump(),"inputs":[support,ref]}).inputs})
        ctx = AgentContext(scenario={"review_target_refs":[ref["artifact_id"]],"review_support_refs":[support["artifact_id"]],
            "input_filenames":{ref["artifact_id"]:"bulletin.md",support["artifact_id"]:"log.txt"}},
            observations=[pinned_read(gateway,current,r) for r in (support,ref)])
        title,caption = (body.splitlines()[0][2:],body.splitlines()[3])
        rows = {"ref1":{"verdict":"reference","reason":"The inspection record.","excerpt":""},
                "ref2":{"verdict":"pass_with_notes","reason":"The scope is discussed elsewhere.","excerpt":title}}
        rows["unit_checks"] = {
            "u1":{"relation":"supported" if i else "revise","quote":title,"source":"ref1","evidence":source.split(".")[0],
                  "finding":"Check the title attributes all 12 bridges to the four wards jointly, rather than just North Ward."},
            "u2":{"relation":"qualified" if i else "no_claim","quote":caption,"source":"","evidence":"",
                  "finding":"Inspected the caption separately."}}
        rows["unit_checks"] = {key:[row] for key,row in rows["unit_checks"].items()}
        result = TeamReviewer(source_mode="local_only").step(current,ctx,
            AgentServices(model=MockModelClient([rows]),tool_catalog=["files.read"]))
        assert result.kind=="submit", result.payload
        assert result.payload.artifact_refs[0].model_dump()==ref
        finding = result.resume_state["file_verdicts"]["ref2"]
        if i:
            assert finding["verdict"]=="pass"
        else:
            assert finding["verdict"]=="changes_requested"
            assert all(word in finding["reason"] for word in ("headline","North Ward","caption","27","this unit"))


def test_scoped_review_rechecks_named_or_changed_unit_only():
    def record(text, use, alias):
        return {"filename":"bulletin.md","alias":alias,"text":text,"use":use}
    baseline = "# Public bulletin\n\n## Caption\nUnchanged caption.\n\n## Social post\nOld social copy."
    latest = baseline.replace("Old social","Revised social")
    files = [record(baseline,"previous version for comparison","ref1"),record(latest,"target","ref2")]
    units = channel.identify(files,"Review each headline and caption.")
    affected = channel.affected(units,files,"Please correct the headline.")
    assert [v["unit"] for v in affected.values()]==["headline","social post"]


@pytest.mark.parametrize("addition, relation, expected", [
    ("Consult the original timetable before leaving.", "no_claim", "pass"),
    ("Every visitor is guaranteed a seat.", "revise", "changes_requested"),
])
def test_scoped_append_assesses_requested_reader_text_and_embedded_facts(tmp_path, addition, relation, expected):
    gateway = PhaseToolGateway(tmp_path)
    task = TaskInput(run_id="transport", task_id="check", assigned_agent="reviewer", scope_id="group:rail",
                     goal="Check the requested edits only. Compare the current web article with its baseline.")
    name = "web-article.md"
    text = "# Service guide\n\nRoute conventions are listed in the timetable."
    old = gateway.supplied_file(task.run_id, task.scope_id, name, text, "previous")
    updated = gateway.supplied_file(task.run_id, task.scope_id, name, text+"\n\n"+addition, "current")
    task = TaskInput.model_validate({**task.model_dump(), "inputs":[old, updated]})
    context = AgentContext(scenario={"revision_targets":[updated], "revision_baselines":[old],
        "revision_amendment":"Append this exact sentence to the end of the web article: "+addition,
        "input_filenames":{ref["artifact_id"]:name for ref in (old,updated)}},
        observations=[pinned_read(gateway,task,ref) for ref in (old,updated)])
    unit_row={"relation":"supported","quote":addition,"source":"","evidence":"","finding":"Checked."}
    correction = "The added wording is a reader instruction." if relation=="no_claim" else "Remove the unsupported guarantee."
    vote={"ref1":{"verdict":"reference","excerpt":"","reason":"Comparison version."},
          "ref2":{"verdict":"pass","excerpt":addition,"reason":"The requested sentence is in its required place."}}
    def response(row):
        return {**vote,"unit_checks":{"u1":[row]}}
    model = MockModelClient([response(unit_row),response({**unit_row,"relation":relation,"finding":correction})])
    result = TeamReviewer(source_mode="local_only").step(task,context,AgentServices(model=model,tool_catalog=["files.read"]))
    assert result.kind == "submit", result.payload
    assert result.resume_state["file_verdicts"]["ref2"]["verdict"] == expected
    assert result.resume_state["review_scope"] == "requested_edits"


def test_standalone_html_caption_and_unsupported_anchor():
    html = "<article><h1>March pilot update</h1><figure><figcaption>Every shop joined.</figcaption></figure></article>"
    units = channel.identify([{"alias":"A","filename":"march.html","text":html,"use":"target"}],"")
    assert {v["unit"] for v in units.values()}=={"caption","headline"}
    votes={"A":{"verdict":"pass","reason":"Fine.","excerpt":"March pilot update"}}
    checks={k:{"relation":"supported","quote":v["text"],"source":"records","evidence":"Every shop joined.",
               "finding":"Same group."} for k,v in units.items()}
    with pytest.raises(ValueError, match="quote it literally"):
        channel.apply({k:[v] for k,v in checks.items()},units,{"records":"Only three shops joined."},{"A":html},votes)
    for key, unit in units.items():
        if unit["unit"] == "caption":
            checks[key].update(relation="revise",finding="Replace 'every shop' with the three participants in the record.")
        else:
            checks[key].update(relation="no_claim")
    channel.apply({k:[v] for k,v in checks.items()},units,{"records":"Only three shops joined."},{"A":html},votes)
    assert votes["A"]["verdict"]=="changes_requested" and "caption" in votes["A"]["reason"]


def test_reviewer_misquote_never_adds_an_author_defect_or_erases_a_confirmed_one():
    title = "West Clinic Researchers Build 34 Devices"
    copy = "The engineers demonstrated the devices on Tuesday."
    records = "Researchers from 6 clinics jointly built 34 devices. " + copy
    units = {"u1":{"unit":"caption","text":copy,"target":"guide"}}
    checks = {"u1":[{"relation":"supported","quote":copy,"source":"records",
                     "evidence":"They showed the devices on Tuesday.","finding":"The day is correct."}]}
    files = {"guide":title+"\n"+copy}
    vote = {"guide":{"verdict":"pass","reason":"Checked.","excerpt":copy}}
    with pytest.raises(ValueError, match="your supporting excerpt"):
        channel.apply(checks,units,{"records":records},files,vote)
    checks["u1"][0]["evidence"] = copy
    channel.apply(checks,units,{"records":records},files,vote)
    assert vote["guide"]["verdict"] == "pass"

    checks["u1"][0]["evidence"] = "A different paraphrase."
    units["u2"] = {"unit":"headline","text":title,"target":"guide"}
    checks["u2"] = [{"relation":"revise","quote":title,"source":"records","evidence":records,
                     "finding":"Credit the six participating clinics."}]
    channel.apply(checks,units,{"records":records},files,vote)
    assert vote["guide"]["verdict"] == "changes_requested"
    assert title in vote["guide"]["reason"] and copy not in vote["guide"]["reason"]


def test_filename_channel_with_another_missing_section_remains_reviewable():
    text = "# Schedule\n## Caption\n## Contacts\nDispatch keeps the timetable."
    units = channel.identify([{"alias":"a","use":"target","filename":"newsletter.md","text":text}],"")
    assert any(u["unit"]=="caption" and u["missing_copy"] for u in units.values())
    assert any(u["unit"]=="newsletter" and u["text"]==text for u in units.values())


def test_separate_sources_for_two_findings_and_no_hedge_leak():
    places="On Thursday, 18 shelters opened."
    buses="The county dispatched 24 buses."
    source={"field":places,"county":buses,"supply":"The county dispatched 24 doses."}
    text=places+" "+buses
    def run(text,rows):
        units={"u1":{"unit":"bulletin","text":text,"target":"A"}}
        votes={"A":{"verdict":"pass","excerpt":text[:18],"reason":"All checks complete."}}
        channel.apply({"u1":rows},units,source,{"A":text+"\nEarlier figures of 18 and 24 were unconfirmed."},votes)
        return votes["A"]["verdict"]
    def row(q, src, relation="supported"):
        return {"relation":relation,"quote":q,"source":src,"evidence":source.get(src,""),
                "finding":"Checked quantity, unit and coverage."}
    assert run(text,[row(places,"field"),row(buses,"county")])=="pass"
    assert run(text,[row(places,"field"),row(buses,"supply")])=="changes_requested"
    partial="The centre may open, but South County dispatched 24 buses."
    assert run(partial,[row("The centre may open","","qualified")])=="changes_requested"
    source["joint"] = "Four wards jointly restored 12 bridges."
    sole = "North Ward Restores 12 bridges"
    assert run(sole,[row(sole,"joint")])=="changes_requested"
    source["gate"] = "There were 1,000 participants at the gate."
    paraphrased = "The gate count was 1000 attendees."
    assert run(paraphrased,[row(paraphrased,"gate")])=="pass"
    unknown = "The bulletin lists 1000 registrations."
    assert run(unknown,[row(unknown,"gate")])=="pass"
    mistyped = "The gate count was 1000 devices."
    assert run(mistyped,[row(mistyped,"gate")])=="changes_requested"


def test_nested_channel_copy_inline_titles_and_unrelated_navigation():
    text = ("# Trail notices\n\n- [Newsletter brief](#newsletter)\n\n## Web story\n"
            "### Three routes reopened\nThe rangers have cleared the paths.\n\n"
            "## Newsletter brief\n*Footbridge repairs complete*\nAccess resumes today.\n\n"
            "## Social post: Follow the marked route\nUse the lower trail.\n\n"
            "## Caption\n## Contact details\nReach the ranger station.")
    units = channel.identify([{"use":"target","filename":"guide.md","alias":"a","text":text}],"")
    assert [(u["unit"],u["text"]) for u in units.values()]==[
        ("headline","Trail notices"),("web story headline","Three routes reopened"),
        ("web story","The rangers have cleared the paths."),
        ("newsletter brief headline","Footbridge repairs complete"),("newsletter brief","Access resumes today."),
        ("social post headline","Follow the marked route"),("social post","Use the lower trail."),("caption","## Caption")]
    checks = {k:[{"relation":"no_claim","quote":v["text"],"source":"","evidence":"","finding":"Read in isolation."}]
              for k,v in units.items()}
    votes = {"a":{"verdict":"pass","reason":"Whole-file approval.","excerpt":text[:30]}}
    channel.apply(checks,units,{},{"a":text},votes)
    assert votes["a"]["verdict"]=="changes_requested" and "promised by this channel" in votes["a"]["reason"]
    nav="# Contents\n## How we choose newsletter stories\n- [Newsletter brief](#newsletter)"
    assert not channel.identify([{"use":"target","filename":"index.md","alias":"a","text":nav}],"")


def test_printed_channel_title_retains_its_own_attribution_check_beside_a_kicker():
    title = "West Clinic Researchers Build 34 Devices"
    source = ("180 researchers built 34 devices. " + "Installation details were documented. " * 16
              + "The 180 who participated came from 6 clinics.")
    text = "# Weekly newsletter: "+title+"\n**May field report**\n\nA report from the teams."
    units = channel.identify([{"use":"target","text":text,"filename":"brief.md","alias":"a"}],"Check the newsletter.")
    assert title in [row["text"] for row in units.values() if "headline" in row["unit"]]
    assert channel._pooled_evidence(title,{"source":source})
    assert not channel._pooled_evidence(title,{"source":source.replace("The 180 who", "The 90 who")})
    assert not channel._pooled_evidence(title,{"source":source.replace("The 180 who", "https://elsewhere.example\nThe 180 who")})


def test_manual_review_with_executable_evidence_uses_document_verdict(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    task = TaskInput(run_id="cli",task_id="check",assigned_agent="reviewer",scope_id="group:tool",
                     goal="Verify the usage guide against the supplied program.")
    guide = gateway.supplied_file(task.run_id,task.scope_id,"guide.md","Run the inventory command.","booklet")
    program = gateway.supplied_file(task.run_id,task.scope_id,"inventory.py","print('inventory')","code")
    task = TaskInput.model_validate({**task.model_dump(),"inputs":[guide,program]})
    ctx = AgentContext(scenario={"review_target_refs":[guide["artifact_id"]],"review_support_refs":[program["artifact_id"]],
          "input_filenames":{guide["artifact_id"]:"guide.md",program["artifact_id"]:"inventory.py"}},
          observations=[pinned_read(gateway,task,r) for r in (guide,program)])
    decision = {"ref1":{"verdict":"changes_requested","excerpt":"inventory command","reason":"Show the actual invocation python inventory.py."},
                "ref2":{"verdict":"reference","excerpt":"","reason":"The submitted executable."}}
    result=TeamReviewer(source_mode="local_only").step(task,ctx,AgentServices(model=MockModelClient([decision]),tool_catalog=["files.read"]))
    assert result.kind == "submit", result.payload
    assert result.resume_state["review_scope"] == "document" and result.payload.artifact_refs == task.inputs[:1]
