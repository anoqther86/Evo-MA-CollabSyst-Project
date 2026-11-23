from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from evo_ma.integration import completion_window as window


def utc(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def setup_window():
    incoming = {"artifact_id":"source","version":1,"sha256":"a"*64,"media_type":"text/plain"}
    final = {**incoming, "artifact_id":"final", "sha256":"b"*64}
    root = {"input":{"task_id":"root","scope_id":"group:test","assigned_agent":"coordinator",
                     "goal":"Publish", "inputs":[]}, "customer_products":[{"filename":"notice.txt","owner":"coder"}]}
    author = {"input":{"task_id":"author", "scope_id":"group:test", "assigned_agent":"coder",
                       "goal":"Write notice.txt using the reviewed record", "inputs":[incoming]},
              "status":"READY","dependencies":["upstream"]}
    upstream = {"input":{"task_id":"upstream","scope_id":"group:test","assigned_agent":"researcher"}, "status":"DONE"}
    qa = {"input":{"task_id":"qa","scope_id":"group:test","assigned_agent":"reviewer","inputs":[final],"goal":"Review"},
          "exact_review_targets":[final], "assigned_at":utc(1314), "status":"OFFERED"}
    events = [{"type":"source_handoff_received","task_id":"author","data":{"refs":[incoming],"producer":"upstream"},
               "timestamp":utc(1310)}]
    state = {"team_options":{"clock_plan":{"requester_reserve_s":135, "task_work_limit_s":450,"previous_work_s":0}},
             "deadline_epoch":1900,"started_epoch":1000, "root_task_id":"root", "scenario":{"scope_id":"group:test"},
             "tasks":{"upstream":upstream,"author":author,"qa":qa,"root":root}, "artifacts":{}, "events":events}
    return SimpleNamespace(state=state, store=None, _event=lambda *args, **kw: None, _save=lambda:None), author, qa, final


def test_select_one_writer_keep_feedback_credit_and_stop_on_actual_export():
    engine, author, qa, final = setup_window()
    assert window.choose(engine,[qa,author],1315) is author
    assert window.choose(engine,[qa],1316) is None
    assert window.choose(engine,[author],1325) is author
    recorded = engine.state["completion_window"]
    assert recorded["expires"] == 1360 and recorded["allowance_s"] == 45
    assert window.choose(engine,[author],1360) is None
    engine.state["artifacts"]["final:1"] = {"ref":final,"artifact_io":"gateway","filename":"notice.txt",
                                           "source_task_id":"author","scopes":["group:test"],"owner_agent":"coder"}
    assert window.choose(engine,[author],1326) is None


@pytest.mark.parametrize("case", ["other_work", "old", "no_bytes", "pending", "two_missing", "prior", "hard_wall"])
def test_ineligible_work_stages_immediately(case):
    engine, author, _, _ = setup_window()
    s = engine.state
    if case == "other_work":
        author["input"]["goal"] = "Prepare an internal summary."
    elif case == "old":
        s["events"][0]["timestamp"] = utc(1250)
    elif case == "no_bytes":
        s["events"][0]["data"]["refs"] = []
    elif case == "pending":
        s["tasks"]["upstream"]["status"] = "RUNNING"
    elif case == "two_missing":
        s["tasks"]["root"]["customer_products"].append({"filename":"other.md","owner":"researcher"})
    elif case == "prior":
        s["team_options"]["clock_plan"]["prior_completion_window"] = True
    else:
        s["deadline_epoch"] = 1410  # 95s actually left; 90s protected.
    assert window.choose(engine,[author],1315) is None
    assert "completion_window" not in s


def test_exact_qa_with_all_versions_then_one_leader_action(monkeypatch):
    engine, author, qa, final = setup_window()
    s = engine.state
    root = s["tasks"]["root"]
    s["artifacts"]["final:1"] = {"ref":final,"artifact_io":"gateway","filename":"notice.txt","source_task_id":"author",
                                 "scopes":["group:test"],"owner_agent":"coder"}
    qa["input"]["inputs"].clear()
    assert window.choose(engine,[qa],1315) is None
    qa["input"]["inputs"].append(final)
    assert window.choose(engine,[root,qa],1315) is qa
    monkeypatch.setattr(window.time,"time", lambda:1320.)
    def tool(name, args):
        return {"kind":"tool","payload":{"tool_name":name,"arguments":args}}
    check = tool("code.test", {"timeout_s":60})
    assert window.allows_action(s,qa,check) and check["payload"]["arguments"]["timeout_s"] == 29
    assert not window.allows_action(s,author,{"kind":"submit"})
    assert not window.allows_action(s,qa,tool("files.write",{"path":"notice.txt"}))
    qa["status"] = "DONE"
    assert window.choose(engine,[root],1320) is None
    event = {"type":"artifact_review_recorded","task_id":"qa",
             "data":{"items":[{"ref":final,"verdict":"pass","read_event":None}]}}
    s["events"].append(event)
    assert window.choose(engine,[root],1320) is None
    event["data"]["items"][0]["read_event"] = "read-actual"
    assert window.choose(engine,[root],1321) is root
    assert window.allows_action(s,root,{"kind":"submit"})
    assert not window.allows_action(s,root,{"kind":"plan"})
    assert window.choose(engine,[root],1322) is None


def test_only_selected_filename_and_bounded_time(monkeypatch):
    engine, author, _, _ = setup_window()
    window.choose(engine,[author],1315)
    monkeypatch.setattr(window.time,"time",lambda:1317.)
    def allowed(name, **args):
        return window.allows_action(engine.state, author, {"kind":"tool","payload":{"tool_name":name,"arguments":args}})
    assert allowed("files.write",path="notice.txt")
    assert allowed("artifacts.export",paths=["notice.txt"])
    assert not allowed("files.write",path="research.txt")
    assert not allowed("artifacts.export",paths=["notice.txt","memo.txt"])
    assert not allowed("code.run",entry="job.py")
    monkeypatch.setattr(window.time,"time",lambda:1360.)
    assert not allowed("files.write",path="notice.txt")
