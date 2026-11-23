import json

from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.integration import percentage_totals
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.supplied import pinned_read
from evo_ma.integration.team import TeamReviewer
from evo_ma.providers import MockModelClient


def review(tmp_path, draft, support="Read the allocation record.", original=None):
    gateway = PhaseToolGateway(tmp_path)
    files = [gateway.supplied_file("run","group:math","notes.txt",support,"source")]
    current = gateway.supplied_file("run","group:math","allocation.md",draft,"author")
    files.append(current)
    task = TaskInput(run_id="run",task_id="review",scope_id="group:math",assigned_agent="reviewer",
                     goal="Independently review the requested operating allocation.",inputs=files)
    ctx = AgentContext(scenario={"review_target_refs":[current["artifact_id"]],"review_support_refs":[files[0]["artifact_id"]],
        "input_filenames":dict(zip([f["artifact_id"] for f in files],["notes.txt","allocation.md"]))},
        observations=[pinned_read(gateway,task,f) for f in files])
    vote = {"ref1":{"verdict":"reference","reason":"Opened the identified source.","excerpt":""},
            "ref2":{"verdict":"pass","reason":"Consistent with the record.","excerpt":draft.splitlines()[0][:100]}}
    if original:
        vote["ref2"].update(original)

    class Recorded(MockModelClient):
        evidence = None
        def generate_json(self,messages,*args,**kwargs):
            self.evidence = json.loads(messages[1]["content"]).get("verified_percentage_inputs",{})
            return super().generate_json(messages,*args,**kwargs)

    model = Recorded([vote])
    result = TeamReviewer(source_mode="local_only").step(task,ctx,AgentServices(model=model,tool_catalog=["files.read"]))
    assert result.kind=="submit",result.payload
    return result.resume_state["file_verdicts"]["ref2"],model.evidence


def test_correct_and_incorrect_rationed_machine_time(tmp_path):
    body = "Shift schedule\nMorning reserves a total of 65.5% (milling 40.5% + inspection 15%)."
    wrong,evidence = review(tmp_path/"wrong",body)
    assert wrong["verdict"]=="changes_requested" and "40.5% + 15% = 55.5%" in wrong["reason"]
    assert evidence["ref2"]["calculations"][0]["computed"]=="55.5"
    right,_ = review(tmp_path/"right",body.replace("65.5%","55.5%"))
    assert right["verdict"]=="pass"


def test_approximate_parts_and_source_file_are_not_delivery_obligations(tmp_path):
    wrong_source = "Outreach total of 70% (visits 20% + letters 30%)."
    body = "Coverage note\nAn approximate total of 40% (coast 20.2% + inland 20.2%)."
    result,evidence = review(tmp_path,body,wrong_source)
    assert result["verdict"]=="pass" and evidence["ref1"]["calculations"][0]["computed"]=="50"
    assert not evidence["ref2"]["calculations"][0]["exact"]
    assert not percentage_totals._calculations("The total of 70% (including 20% and 30% of another population).",[])


def test_limited_scope_and_unclassified_table():
    def file(text, use, alias):
        return {"filename":"dispatch.md","text":text,"alias":alias,"use":use}
    claim="Combined total of 70% (25% base + 35% reserve)."
    current=file(claim+"\nNew depot opens May 8.","target","ref2")
    prior=file(claim+"\nNew depot opens May 7.","previous version for comparison","ref1")
    assert not percentage_totals.inspect([prior,current],True,"Change the depot opening date.")
    changed = file(claim.replace("70%","75%"),"target","ref2")
    assert percentage_totals.inspect([prior,changed],True,"Edit our schedule.")["ref2"]["calculations"]
    table = "| Weight | Route |\n|---|---|\n|45%|A|\n|35%|B|\n|20%|C|"
    evidence=percentage_totals.inspect([file(table,"target","s")],False,"")
    votes={"s":{"verdict":"changes_requested","reason":"Correct the split to 95/5 according to the table.","excerpt":"|45%|A|"}}
    percentage_totals.apply(evidence,votes)
    assert "95/5" not in votes["s"]["reason"] and "which entries" in votes["s"]["reason"]
