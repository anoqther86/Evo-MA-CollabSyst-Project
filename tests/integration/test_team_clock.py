from datetime import datetime, timezone

import pytest

from evo_ma.integration.team_clock import TimeBudgetExhausted, allocate, project, remaining_for_action, status_line, sync_clock


def utc(seconds):
    return datetime.fromtimestamp(seconds,timezone.utc).isoformat()


def entry(run, seconds, prior=None):
    value = {"run_id":run,"assigned_at":utc(seconds),"options":{}}
    if prior:
        value["revision_of"] = prior
    return value


@pytest.mark.parametrize(("now","work_limit","work_used","expected"),
                         [(1880,900,450,2.), (1780,900,450,8.), (1780,600,590,1.)])
def test_interactive_correction_returns_inside_original_wall_without_spending_work_credit(now,work_limit,work_used,expected,monkeypatch):
    from types import SimpleNamespace
    from evo_ma.runtime import dispatcher
    state={"runs":[], "require_delivery_approval":True,"workflow_policy":{"task_count":1,"session_seconds":900}}
    old=entry("first",1000)
    old["options"]["budget"]={"timeout_s":work_limit}
    allocate(state,old,None)
    state["runs"].append(old)
    previous={"started_epoch":1000,"status":"DONE","execution_time_s":work_used,"finished_at":utc(1000+work_used)}
    change=entry("requested-correction",now,"first")
    change["continuation_kind"]="requester_revision"
    allocate(state,change,lambda *_: previous)
    plan=change["clock_plan"]
    assert plan["return_reserve_s"]==expected
    assert plan["previous_work_s"]==work_used and plan["task_work_limit_s"]==work_limit and plan["session_deadline"]==1900
    snapshot={"started_epoch":now,"status":"RUNNING","tasks":{},"requests":{},"messages":[],
              "budget":{"timeout_s":900,"max_steps":20},
              "team_options":{"clock_plan":plan}}
    for tick in (now,now+1):
        sync_clock(snapshot,None,tick)
        assert snapshot["deadline_epoch"]==min(1900-expected,now+work_limit-work_used)
        assert remaining_for_action(snapshot,None,tick)==snapshot["deadline_epoch"]-tick
        monkeypatch.setattr(dispatcher.time,"time",lambda:tick)
        task={"input":{"scope_id":"group:test"},"accepted":True,"observations":[],"resume_state":{},"step_seq":3}
        role_budget=dispatcher.Dispatcher._context(SimpleNamespace(state=snapshot,memory=None),task).remaining_budget
        assert role_budget.steps_remaining==17 and role_budget.remaining_seconds==snapshot["deadline_epoch"]-tick


@pytest.mark.parametrize(("interactive","limit","continuation"),[
    (True,None,"requester_revision"),(False,900,"requester_revision"),(True,900,"recovery")])
def test_return_reserve_does_not_apply_to_ordinary_or_untimed_teams(interactive,limit,continuation):
    state={"runs":[],"require_delivery_approval":interactive,"workflow_policy":{"session_seconds":limit}}
    old=entry("first",1000)
    allocate(state,old,None)
    assert "return_reserve_s" not in old["clock_plan"]
    state["runs"].append(old)
    change=entry("followup",1200,"first")
    change["continuation_kind"]=continuation
    previous={"started_epoch":1000,"status":"DONE","execution_time_s":100,"finished_at":utc(1100)}
    allocate(state,change,lambda *_: previous)
    assert "return_reserve_s" not in change["clock_plan"]


def test_requester_reserve_only_admits_feedback_with_original_work_credit():
    from evo_ma.integration.team_clock import requester_checkpoint_due
    state={"runs":[], "require_delivery_approval":True, "workflow_policy":{"task_count":2,"session_seconds":900}}
    first=entry("initial",1000)
    allocate(state,first,None)
    assert first["clock_plan"]["requester_reserve_s"] == 135
    snap={"started_epoch":1000,"status":"RUNNING","team_options":{"clock_plan":first["clock_plan"]},
          "clock_ledger":{"human_seconds":20},"budget":{"timeout_s":900}}
    assert not requester_checkpoint_due(snap,None,1334)
    assert requester_checkpoint_due(snap,None,1335)
    state["runs"].append(first)
    snap.update(status="BLOCKED",execution_time_s=342,finished_at=utc(1342))
    with pytest.raises(TimeBudgetExhausted,match="reserved"):
        allocate(state,entry("ordinary",1343,"initial"),lambda *_:snap)
    edit=entry("amended",1343,"initial")
    edit.update(continuation_kind="requester_revision",requester_replan={"feedback":"Include comparison."})
    allocate(state,edit,lambda *_:snap)
    ep=edit["clock_plan"]
    assert ep["previous_work_s"]==322 and ep["task_work_limit_s"]==450 and ep["requester_reserve_s"]==0
    edited={"started_epoch":1343,"budget":{"timeout_s":900},"status":"DONE","execution_time_s":60,
            "finished_at":utc(1403),"team_options":{"clock_plan":ep}}
    assert not requester_checkpoint_due(edited,None,1403)
    state["runs"].append(edit)
    more=entry("second-amendment",1404,"amended")
    more["continuation_kind"]="requester_revision"
    allocate(state,more,lambda *_:edited)
    assert more["clock_plan"]["previous_work_s"]==382
    second=entry("task2",1404)
    allocate(state,second,None)
    assert second["clock_plan"]["task_work_limit_s"]==496 and second["clock_plan"]["session_deadline"]==1900


def test_dispatch_checkpoint_keeps_exported_customer_file_before_next_role_step(tmp_path,monkeypatch):
    from evo_ma.config import Settings
    from evo_ma.integration import team_clock
    from evo_ma.integration.engine import TeamEngine
    from evo_ma.integration.scenarios import build_scenario
    from evo_ma.integration.session import Sessions
    from test_coordinator_recovery import plan
    team=Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    team.create(build_scenario("museum"),"offline",task_count=2,session_seconds=900)
    steps=plan("display",goal="Produce and export exhibit.md.",acceptance=["Deliver exhibit.md."])
    steps["payload"]["customer_products"]=[{"requested_item":"exhibit label","filename":"exhibit.md",
                                            "owner":"coder","sources":[]}]
    def call(name,args):
        return {"kind":"tool","payload":{"tool_name":name,"arguments":args}}
    writer=[call("files.write",{"path":"exhibit.md","content":"Red boat"}),
            call("artifacts.export",{"paths":["exhibit.md"]})]
    # Simulate crossing the soft boundary while the actual export operation is in flight.
    monkeypatch.setattr(team_clock,"requester_checkpoint_due",lambda snap,_:
        any(x.get("filename")=="exhibit.md" for x in snap["artifacts"].values()))
    status=team.post("museum","Prepare an exhibit label.",options={"scripts":{"coordinator":[steps],"coder":writer}})
    assert status["status"]=="BLOCKED",status
    doc,=status["current_result"]["documents"]
    assert doc["name"]=="exhibit.md" and doc["review_verdict"]=="unverified"
    assert team.artifact("museum",doc["ref"]["artifact_id"],doc["ref"]["version"])["files"]["exhibit.md"]=="Red boat"
    assert status["progress"]["requester_reserve_s"]==135
    assert any("reserved" in s for s in status["current_result"]["unresolved"])


def test_split_by_actual_remaining_time_and_share_one_allowance_across_revisions():
    state = {"runs":[], "workflow_policy":{"task_count":3,"session_seconds":600}}
    first = entry("one",1000)
    old = {"status":"DONE","started_epoch":1000,"finished_at":utc(1110),"execution_time_s":110,
           "budget":{"timeout_s":1200},"clock_ledger":{"human_seconds":65}}
    load = lambda state, previous:old
    allocate(state,first,load)
    assert first["clock_plan"]["task_work_limit_s"] == 200
    first["delivery_decision"] = {"status":"CHANGES_REQUESTED","decided_at":utc(1130)}
    state["runs"].append(first)
    revision = entry("two",1130,"one")
    allocate(state,revision,load)
    plan = revision["clock_plan"]
    assert plan["task_number"] == 1 and plan["task_work_limit_s"] == 200
    assert (plan["previous_work_s"],plan["previous_inspection_s"],plan["session_deadline"]) == (45,20,1600)
    state["runs"].append(revision)
    following = entry("three",1240)
    allocate(state,following,load)
    assert following["clock_plan"]["task_number"] == 2 and following["clock_plan"]["task_work_limit_s"] == 180
    with pytest.raises(TimeBudgetExhausted, match="wall time"):
        allocate(state,entry("late",1601),load)


def test_only_human_idle_time_pauses_clock_and_explanation_work_uses_allocation(monkeypatch):
    state = {"runs":[], "workflow_policy":{"task_count":2,"session_seconds":120}}
    first = entry("one",1000)
    allocate(state,first,None)
    plan = first["clock_plan"]
    snap = {"run_id":"one","started_epoch":1000,"team_options":{"clock_plan":plan},
            "status":"RUNNING","budget":{"timeout_s":1200},"requests":{"q":{"type":"human","status":"PENDING"}},
            "tasks":{"author":{"status":"WAITING_HUMAN"},"other":{"status":"READY"}}}
    sync_clock(snap,None,1010)
    assert snap["deadline_epoch"] == 1060 and "paused_since" not in snap["clock_ledger"]
    snap["status"] = "WAITING_HUMAN"
    snap["tasks"]["other"]["status"] = "DONE"
    sync_clock(snap,None,1015)
    assert snap["requests"]["q"]["deadline_epoch"] == 1120
    from evo_ma.integration import question_dialogue
    monkeypatch.setattr(question_dialogue,"work_intervals",lambda *args:[(1020,1027),(1024,1029)])
    result = {"status":"WAITING_HUMAN","tasks":[],"pending_requests":[{"actor_id":"publisher","request_id":"q",
              "dialogue":{"stage":"CONFIRM_ANSWER"}}]}
    project(state,first,snap,result,object(),1065)
    p = result["progress"]
    assert (p["task_work_elapsed_s"],p["task_work_remaining_s"],p["session_remaining_s"]) == (24,36,55)
    assert p["waiting_on"][0]["activity"] == "confirm answer" and p["work_clock_paused"]
    assert remaining_for_action(snap,object(),1065) == 36
    snap["status"] = "RUNNING"
    sync_clock(snap,object(),1065)
    assert snap["deadline_epoch"] == 1101 and snap["clock_ledger"]["human_seconds"] == 41


def test_live_review_shows_distinct_fully_opened_exact_inputs_and_human_gate():
    first, second = {"version":1}, {"version":2}
    state = {"runs":[], "workflow_policy":{"task_count":1,"session_seconds":600}, "require_delivery_approval":True}
    e = entry("check",1000)
    allocate(state,e,None)
    snap = {"started_epoch":1000,"status":"RUNNING","budget":{}}
    report = {"status":"RUNNING","tasks":[{"actor_id":"curator","slot":"reviewer","task_id":"inspect",
              "inputs":[first,second],"status":"RUNNING"}],"tool_receipts":[
        {"task_id":"inspect","tool_name":"files.read","ok":True,"truncated":cut,"opened_artifact":ref}
        for ref,cut in [(first,False),(first,False),(second,True)]]}
    report["tool_receipts"].append({"task_id":"earlier-review","tool_name":"files.read","ok":True,
                                  "truncated":False,"opened_artifact":second})
    report["revision_workflow"] = {"stage":"reviewing", "round":2, "review_task_id":"inspect",
                                   "candidate_refs":[second], "source_refs":[first]}
    project(state,e,snap,report,now=1015)
    assert "curator (running) 1/2 files opened" in status_line(report)
    assert "0/1 candidates opened, 1/1 sources opened" in status_line(report)
    snap.update(status="DONE",finished_at=utc(1020),execution_time_s=20)
    report.update(status="DONE",tasks=[],delivery_review={"status":"AWAITING_HUMAN"})
    project(state,e,snap,report,now=1050)
    assert report["progress"]["task_human_wait_s"] == 30
    assert report["progress"]["session_remaining_s"] == 550 and "inspect delivery" in status_line(report)
    e["delivery_decision"] = {"status":"APPROVED","decided_at":utc(1050)}
    report["delivery_review"]["status"] = "APPROVED"
    project(state,e,snap,report,now=2050)
    assert report["progress"]["session_elapsed_s"] == 50


def test_cli_clock_pauses_only_until_real_answer_is_queued(tmp_path, monkeypatch, capsys):
    import json
    from evo_ma.cli import build_parser
    from evo_ma.config import Settings
    from evo_ma.integration.session_cli import dispatch_team

    parser = build_parser()
    settings = Settings(tmp_path / "store")
    def cli(*args):
        command = parser.parse_args(["team", args[0], "--session", "conservation", *args[1:]])
        return dispatch_team(command, settings)[0]

    question = {"kind":"ask_human", "payload":{"question_type":"clarification", "question":"Which edition?",
                                                "options":["first", "recent"]}}
    done = {"kind":"submit", "payload":{"result_type":"answer", "summary":"The edition is recorded.",
                                        "artifact_refs":[], "evidence_event_ids":[]}}
    case = tmp_path / "script.json"
    case.write_text(json.dumps({"scripts":{"coordinator":[question,done]}}), encoding="utf-8")
    cli("create", "--task-count","3", "--session-seconds","600", "--source-mode","local_only")
    active = cli("post", "--goal","Catalogue these archives.", "--case",str(case), "--run-id","archive")
    pending = active["pending_requests"][0]
    line = status_line(cli("status"))
    assert "Task 1/3" in line and "(paused)" in line and "human (reply) for " + pending["actor_id"] in line
    assert active["progress"]["task_work_limit_s"] == 200
    cli("reply", "--run-id","archive", "--request-id",pending["request_id"], "--answer","recent")
    admitted = cli("status")
    assert not admitted["progress"]["work_clock_paused"]
    assert "resume with queued reply" in status_line(admitted)
    finished = cli("resume")
    assert finished["status"] == "DONE" and "inspect delivery" in status_line(finished)
    # The work run is DONE while the requester reads it. Keep watching its wall clock.
    from evo_ma.integration import session_cli
    elapsed = {**finished, "progress": dict(finished["progress"], session_remaining_s=0, session_deadline_reached=True)}
    snapshots = iter([finished, elapsed])
    monkeypatch.setattr(session_cli.Sessions, "status", lambda *_: next(snapshots))
    monkeypatch.setattr(session_cli.time, "sleep", lambda _: None)
    assert cli("status", "--watch") == elapsed
    assert "session deadline reached" in capsys.readouterr().err


@pytest.mark.parametrize("answer_before_deadline", [False, True])
def test_watch_returns_actual_partial_file_at_wall_deadline_without_starting_next_task(
        tmp_path, monkeypatch, answer_before_deadline):
    import time
    from evo_ma.cli import build_parser
    from evo_ma.config import Settings
    from evo_ma.integration.engine import TeamEngine
    from evo_ma.integration.scenarios import build_scenario
    from evo_ma.integration.session import Sessions
    from evo_ma.integration.session_cli import dispatch_team
    from test_coordinator_recovery import plan
    from test_question_dialogue import QUESTION, DONE

    settings = Settings(tmp_path)
    team = Sessions(tmp_path, TeamEngine(settings))
    team.create(build_scenario("archive"), "offline", task_queue=["Draft exhibit label", "Package exhibits"],
                session_seconds=100)
    author = [{"kind":"tool","payload":{"tool_name":"files.write","arguments":{"path":"label.txt","content":"Object 1"}}},
              {"kind":"tool","payload":{"tool_name":"artifacts.export","arguments":{"paths":["label.txt"]}}},
              {"kind":"submit","payload":{"result_type":"answer","summary":"Object 1",
                                          "artifact_refs":"$LAST_EXPORT_ARTIFACTS","evidence_event_ids":[]}}]
    active = team.start("archive", options={"scripts":{"coordinator":[plan("label"), QUESTION, DONE], "coder":author}})
    run_id = active["run_id"]
    ticket = active["pending_requests"][0]["request_id"]
    deadline = team.engine.snapshot(run_id)["deadline_epoch"]
    if answer_before_deadline:
        team.reply("archive", ticket, answer="point-in-time")
        assert team.engine.snapshot(run_id)["deadline_epoch"] == deadline
    assert team.finish_expired("archive", run_id)["status"] == "WAITING_HUMAN"
    monkeypatch.setattr(time,"time",lambda:deadline + 1)
    args = build_parser().parse_args(["team","status","--watch","--session","archive"])
    result, _ = dispatch_team(args,settings)
    assert result["status"] == "TIMED_OUT"
    current = result["current_result"]
    assert current["status"] == "INCOMPLETE" and not current["independent_approval"]
    assert current["unresolved"] and len(current["documents"]) == 1
    ref = current["documents"][0]["ref"]
    assert team.artifact("archive", ref["artifact_id"], ref["version"])["files"] == {"label.txt":"Object 1"}
    assert len(team._load("archive")["runs"]) == 1 and result["progress"]["session_remaining_s"] == 0
