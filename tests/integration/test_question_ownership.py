from hashlib import sha256
from pathlib import Path

from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import read_roster, recognize_roster


def team_at(tmp_path):
    team = NativeTeam(Settings(tmp_path),"visitors")
    packet = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    team.create(recognize_roster(read_roster(packet)), [], 1, 780, "offline", "local_only", 2, 2)
    return team


def route(kind, guidance, source=""):
    return {"route":kind,"guidance":guidance,"source_order":source}


def test_internal_questions_resolved_and_exact_source_forwarded_without_requester(tmp_path):
    team = team_at(tmp_path)
    def writer(ident, actor, name):
        return {"id":ident,"actor_id":actor,"capability":"produce","goal":"Prepare "+name,"depends_on":[],
                "tools":["files.write","artifacts.export"],"outputs":[name],"acceptance":["Name the entrance."]}
    plan = {"deliverables":["notice.md"],"orders":[writer("evidence","bell","note.txt"),
            writer("publish","quill","notice.md"), {"id":"review","actor_id":"reed","capability":"review",
            "goal":"Check notice","depends_on":["publish"],"outputs":[],"tools":["files.read"],"acceptance":["Check entry."]}]}
    body = "Use the east entrance."
    def submit(name):
        return {"kind":"submit","summary":"Entry indicated.","files":[{"name":name,"text":body}]}
    script = [{"question":"Which format should the team choose?"}, route("team_work","Use a short notice."),
              plan,submit("note.txt"),{"kind":"ask","question":"Where can I find our completed entrance note?"},
              route("team_work","Read the available evidence file.","evidence"),submit("notice.md"),
              {"kind":"review","verdict":"pass","items":[{"name":"notice.md","sha256":sha256(body.encode()).hexdigest(),
               "verdict":"pass","reason":"Checked entrance."}]},{"decision":"deliver","reason":"All checks passed.","name":""}]
    result = team.start(goal="Prepare the entry notice.",delegate_routine=True,script=script)
    assert result["status"] == "AWAITING_HUMAN", result.get("error")
    actions = result["events"]
    assert sum(e["event"]=="leader_resolved_team_question" for e in actions) == 2
    assert not any(e["event"]=="ask_human" for e in actions)
    source = result["orders"][0]["files"][0]
    assert any(e["event"]=="member_action" and e["order"]=="publish" and source["sha256"] in e["opened"] for e in actions)
    assert read(team.path)["runs"][0]["clarification_count"] == 0


def test_only_real_authorization_goes_to_requester(tmp_path):
    team = team_at(tmp_path)
    state = team.start(goal="Prepare a draft for the school.", delegate_routine=True, script=[
        {"question":"May we send the draft to the newspaper?"},route("authorization","Do you authorize sending the draft?")])
    assert state["status"] == "WAITING_HUMAN" and state["question"]["text"] == "Do you authorize sending the draft?"
    assert any(e.get("reason")=="authorization" for e in state["events"])
    assert not state.get("delivery")


def test_next_task_may_select_draft_without_signing_the_earlier_task(tmp_path):
    team = NativeTeam(Settings(tmp_path),"follow-on")
    roster = recognize_roster(read_roster(Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"))
    team.create(roster, [], 2, 780, "offline", "local_only", 2, 2)
    name = "guide.txt"
    make = {"id":"produce","actor_id":"quill","capability":"produce","goal":"Write a guide.",
            "depends_on":[],"tools":["files.write","artifacts.export"],"outputs":[name],"acceptance":["Readable."]}
    review = {"id":"read","actor_id":"reed","capability":"review","goal":"Read it.","depends_on":["produce"],
              "outputs":[],"tools":["files.read"],"acceptance":["Readable."]}
    plan = {"orders":[make, review],"deliverables":[name]}
    first = team.start(goal="Write the guide.",script=[plan,{"kind":"submit","summary":"Guide.",
                       "files":[{"name":name,"text":"Pending entrance guide."}]}])
    assert first["status"]=="BLOCKED" and first["staged_files"]
    team.review_delivery(first["run_id"],first["partial_id"],"continue-unsigned")
    amended = {**make,"prior_drafts":[name]}
    second = team.start(goal="Extend the earlier guide.",script=[
        {"orders":[amended,review],"deliverables":[name]}, {"kind":"ask","question":"Which new entrance?"}])
    assert second["status"]=="WAITING_HUMAN"
    event = next(e for e in second["events"] if e["event"]=="member_action")
    assert event["opened"]==[first["staged_files"][0]["sha256"]]
    runs = read(team.path)["runs"]
    assert runs[0]["status"]=="CONTINUED_UNSIGNED" and runs[1]["unsigned_inputs"]["accepted"] is False
