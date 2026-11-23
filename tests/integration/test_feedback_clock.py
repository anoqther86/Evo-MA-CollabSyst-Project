from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
import time
from types import SimpleNamespace

import pytest

from evo_ma.config import Settings
from evo_ma.integration.native_cli import status
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import read_roster, recognize_roster
from evo_ma.runtime.store import atomic_json


@pytest.fixture
def clock_group(tmp_path, monkeypatch):
    now = [1000.]
    monkeypatch.setattr(time, "time", lambda:now[0])
    team = NativeTeam(Settings(tmp_path), "clock")
    folder = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    roster = recognize_roster(read_roster(folder))
    team.create(roster, [], 2, 40, "offline", "local_only", 2, 2)
    return team, now


def test_reopen_cancel_submit_and_next_task_credit(clock_group):
    team, now = clock_group
    t1 = team.start(goal="Make a guide", script=[{"question":"Audience?"},{"question":"Format?"}],
                    timeout_seconds=25)
    rid = t1["run_id"]
    now[0] += 4
    first = team.compose(rid,"begin")
    assert first["status"] == "COMPOSING_FEEDBACK" and first["resume_status"] == "WAITING_HUMAN"
    assert first["feedback_clock_revision"] == 1 and first["remaining_seconds"] == 21
    draft = first["feedback_draft"]["id"]
    assert team.compose(rid,"begin")["feedback_draft"]["id"] == draft
    now[0] += 55
    reopened = NativeTeam(team.settings, team.session_id)
    paused = status(reopened)
    assert paused["remaining_seconds"] == 21 and paused["elapsed_seconds"] == 4 and paused["wall_elapsed_seconds"] == 59
    assert reopened.resume()["status"] == "COMPOSING_FEEDBACK"
    assert reopened.compose(rid,"cancel",draft)["status"] == "WAITING_HUMAN"
    now[0] += 3
    next_draft = reopened.compose(rid,"begin")["feedback_draft"]["id"]
    assert reopened.compose(rid,"cancel",draft)["feedback_draft"]["id"] == next_draft
    with pytest.raises(ValueError):
        reopened.compose(rid,"submit",draft,"Outdated note")
    now[0] += 35
    for _ in range(2):
        sent = reopened.compose(rid,"submit",next_draft,"Write for children.")
        assert sent["pending_updates"] and sent["feedback_clock_revision"] == 4
    revised = reopened.resume()
    assert revised["requirements"].count("Write for children.") == 1
    assert revised["remaining_seconds"] == 18 and revised["question"]["text"] == "Format?"
    reopened.review_delivery(rid,revised["partial_id"],"continue-unsigned")
    second = reopened.start(goal="Another assignment",script=[{"question":"Size?"}])
    assert second["remaining_seconds"] == 33 and second["elapsed_seconds"] == 0
    now[0] += 34
    with pytest.raises(ValueError, match="working time"):
        reopened.compose(second["run_id"],"begin")


def test_active_model_result_survives_cancel_without_a_second_request(clock_group):
    team, now = clock_group
    state = read(team.path)
    state["mode"] = "live"
    atomic_json(team.path,state)
    started, finish = Event(), Event()
    calls = []
    def remote(messages, schema, budget):
        calls.append(1)
        started.set()
        assert finish.wait(5)
        return SimpleNamespace(ok=True, content={"question":"What page size?"})
    team._client = SimpleNamespace(generate_json=remote)
    with ThreadPoolExecutor() as pool:
        work = pool.submit(team.start, goal="Make a guide")
        assert started.wait(5)
        rid = read(team.path)["runs"][-1]["run_id"]
        now[0] += 5
        paused = team.compose(rid,"begin")
        now[0] += 61
        finish.set()
        assert work.result(timeout=5)["status"] == "COMPOSING_FEEDBACK"
    assert not read(team.path)["runs"][-1].get("question")
    resumed_clock = team.compose(rid,"cancel",paused["feedback_draft"]["id"])
    assert (resumed_clock["remaining_seconds"], resumed_clock["group_remaining_seconds"]) == (15,35)
    resumed = team.resume()
    assert resumed["question"]["text"] == "What page size?" and calls == [1]


def sign_plan():
    return {"deliverables":["sign.txt"], "orders":[
        {"id":"write","actor_id":"quill","capability":"produce","goal":"Write a sign.",
         "acceptance":["Name the gate."],"tools":["files.write","artifacts.export"],"outputs":["sign.txt"],"depends_on":[]},
        {"id":"read","actor_id":"reed","capability":"review","goal":"Check the sign.",
         "acceptance":["Read the gate name."],"tools":["files.read"],"outputs":[],"depends_on":["write"]}]}


def test_updates_can_begin_and_finish_while_a_member_tool_is_in_flight(clock_group, monkeypatch):
    team, now = clock_group
    started, finish = Event(), Event()
    space = team.space(read(team.path))
    execute = space.execute
    def slow_tool(*args,**kwargs):
        started.set()
        assert finish.wait(5)
        return execute(*args,**kwargs)
    monkeypatch.setattr(space, "execute", slow_tool)
    decisions = [sign_plan(), {"kind":"tool","tool":"files.write","arguments":{"path":"sign.txt","text":"gate A"}},
                 {"question":"What should the new sign say?"}]
    with ThreadPoolExecutor() as pool:
        work = pool.submit(team.start,goal="Make a sign",script=decisions)
        assert started.wait(5)
        rid = read(team.path)["runs"][-1]["run_id"]
        now[0] += 3
        begin = team.compose(rid,"begin")
        now[0] += 80
        sent = team.compose(rid,"submit",begin["feedback_draft"]["id"],"Use a different gate.")
        assert (sent["remaining_seconds"], sent["group_remaining_seconds"]) == (17,37) and sent["pending_updates"]
        finish.set()
        after = work.result(timeout=5)
    assert after["status"] == "WAITING_HUMAN" and after["requirements"].count("Use a different gate.") == 1
    assert not after["staged_files"]


def test_pause_during_slow_workspace_publish_keeps_in_flight_response(clock_group, monkeypatch):
    team, now = clock_group
    space = team.space(read(team.path))
    publish = space.publish
    started, finish = Event(), Event()
    def slow_publish(*args, **kwargs):
        started.set()
        assert finish.wait(5)
        return publish(*args, **kwargs)
    monkeypatch.setattr(space, "publish", slow_publish)
    decisions = [sign_plan(), {"kind":"submit","summary":"Wrote the sign.","files":[{"name":"sign.txt","text":"Gate A"}]},
                 {"kind":"ask","question":"Which naming convention?"}]
    with ThreadPoolExecutor() as pool:
        work = pool.submit(team.start,goal="Make a sign",script=decisions)
        assert started.wait(5)
        rid = read(team.path)["runs"][-1]["run_id"]
        begin = team.compose(rid,"begin")
        now[0] += 60
        finish.set()
        paused = work.result(timeout=5)
    assert paused["status"] == "COMPOSING_FEEDBACK" and not paused["staged_files"]
    team.compose(rid,"cancel",begin["feedback_draft"]["id"])
    after = team.resume()
    assert after["status"] == "WAITING_HUMAN" and after["staged_files"][0]["version"] == 1
    assert sum(e["event"] == "author_submitted" for e in after["events"]) == 1
