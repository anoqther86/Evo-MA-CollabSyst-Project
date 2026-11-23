"""Drive the human's commands while a real worker thread is busy."""
from hashlib import sha256
from pathlib import Path
import threading
import time
from zipfile import ZipFile

import pytest

from evo_ma.integration.console_files import disk_path, fetch_delivery
from evo_ma.integration.console_events import status_lines
from evo_ma.integration.console_room import Room
from evo_ma.integration.team_chat import setup


class Rehearsal:
    def __init__(self):
        self.calls = []
        self.started = threading.Event()
        self.continue_work = threading.Event()
        self.group = {"session_id":"example","leader_id":"red","task_count":2,"tasks_started":0,
                      "status":"CREATED","actors":[{"actor_id":"red","name":"Stage director"}]}
        self.version = 1
        self.state = self.group.copy()

    @property
    def text(self):
        return b"Meet at noon." if self.version==1 else b"Meet at noon at Gate B."

    def offer(self):
        ref = {"artifact_id":"post","version":self.version,"name":"public/notice.md",
               "size":len(self.text),"sha256":sha256(self.text).hexdigest()}
        delivery = {"delivery_id":ref["sha256"],"files":[ref],"documents":[{"target_selector":f"post@{self.version}"}]}
        self.state = {**self.state,"status":"AWAITING_HUMAN","delivery":delivery,"staged_files":[ref]}
        return self.state

    def call(self,command,group,*args):
        self.calls.append((command,args))
        if command=="create":
            return self.group
        if command=="status":
            return self.state
        if command=="start":
            self.state = {**self.group,"status":"WORKING","task_number":1,"tasks_started":1,"run_id":"t1"}
            self.started.set()
            assert self.continue_work.wait(3)
            self.state = {**self.state,"status":"WAITING_HUMAN",
                          "question":{"actor":"red","request_id":"q","text":"Who is attending?"}}
        elif command=="chat":
            return {"id":"turn1","actor_id":"red","question":args[-1],"answer":"The writer is working.","run_id":"t1"}
        elif command=="reply":
            if "--explain" in args:
                self.state = {**self.state,"question":{**self.state["question"],"explanation":"Staff or visitors?"}}
            else:
                self.state = {**self.state,"status":"WORKING"}
        elif command=="resume":
            return self.offer()
        elif command=="export":
            with ZipFile(disk_path(Path(args[-1])/("delivery-"+self.state["delivery"]["delivery_id"]+".zip")),"w") as z:
                z.writestr("public/notice.md",self.text)
            return {"saved_to":"local"}
        elif command=="review-delivery":
            if "approve" in args:
                self.state={**self.state,"status":"SIGNED"}
            else:
                self.version+=1
                return self.offer()
        return self.state


def until(room, condition):
    end = time.monotonic()+4
    while time.monotonic()<end:
        room.tick(0)
        if condition():
            return
        time.sleep(.005)
    pytest.fail(f"Operation did not complete: {room.running}")


def test_continued_input_clarification_then_revision_and_verified_signature(tmp_path,monkeypatch):
    backend,lines = Rehearsal(),[]
    room=Room(backend,"example",downloads=tmp_path,write=lines.append,delegate=True)
    room.observe(backend.state)
    room.command("/start")
    assert backend.started.wait(1)
    room.command("/status")
    until(room,lambda:room.state.get("run_id")=="t1")
    room.command("/ask Who is working?")
    opened=[]
    monkeypatch.setattr("evo_ma.integration.console_room.open_private_window",
                        lambda *a,**k:opened.append((a,k)))
    room.command("/dm red")
    until(room,lambda:any("The writer is working" in s for s in lines))
    assert opened[0][0]==("example","red") and "work" in room.running
    backend.continue_work.set()
    until(room,lambda:room.state["status"]=="WAITING_HUMAN")
    assert any("Who is attending?" in s for s in lines)
    room.command("/explain Please explain.")
    until(room,lambda:any("Staff or visitors?" in s for s in lines))
    room.command("visitors")
    until(room,lambda:len(room.offers)==1)
    first=next(iter(room.offers.values()))
    assert (first/"public/notice.md").read_text()=="Meet at noon."
    room.command("/revise 1 Include the gate.")
    until(room,lambda:len(room.offers)==2)
    assert backend.version==2 and (first/"public/notice.md").read_text()=="Meet at noon."
    revised=room.offers[room.state["delivery"]["delivery_id"]]
    assert (revised/"public/notice.md").read_text()=="Meet at noon at Gate B."
    room.command("/accept")
    until(room,lambda:room.state["status"]=="SIGNED")
    assert backend.calls[-1][1][3]==room.state["delivery"]["delivery_id"]
    assert [c for c,_ in backend.calls].count("start")==1
    assert "--delegate-routine" in dict(backend.calls)["start"]
    assert all("sha256" not in line and "delivery_id" not in line for line in lines)


@pytest.mark.parametrize(("working", "access", "mode"), [
    ("1", "", "web"), ("2", "1", "web"), ("1", "2", "local_only"), ("2", "2", "local_only"),
])
def test_packet_wizard_creates_and_reopens_the_same_group(tmp_path,working,access,mode):
    fixture=Path(__file__).resolve().parents[2]/"fixtures/dev/reading_room/02_task_1.md"
    backend=Rehearsal()
    answers=iter(["1",str(fixture),working,access])
    group,delegated,_=setup(backend,tmp_path,lambda _:next(answers),lambda _:None)
    assert delegated == (working=="2")
    assert backend.calls[0][1]==(str(fixture.parent),"--source-mode",mode)
    backend.state["source_mode"] = mode
    answers=iter(["2","1"])
    reopened,delegated_again,state=setup(backend,tmp_path,lambda _:next(answers),lambda _:None)
    assert (reopened,delegated_again)==(group,delegated)
    assert state["source_mode"]==mode and [c for c,_ in backend.calls]==["create","status"]
    assert ("allowed" if mode=="web" else "disabled") in " ".join(status_lines(state))


def test_packet_wizard_preserves_source_choice_when_clarifying_leader(tmp_path):
    fixture=Path(__file__).resolve().parents[2]/"fixtures/dev/reading_room"
    class AmbiguousTeam(Rehearsal):
        def call(self, command, group, *args):
            if "--leader-id" not in args:
                self.calls.append((command,args))
                raise ValueError("Who is responsible for leading the group?")
            return super().call(command,group,*args)
    backend=AmbiguousTeam()
    answers=iter(["1",str(fixture),"1","2","steward"])
    setup(backend,tmp_path,lambda _:next(answers),lambda _:None)
    assert backend.calls==[("create",(str(fixture),"--source-mode","local_only")),
                           ("create",(str(fixture),"--source-mode","local_only","--leader-id","steward"))]


def test_download_checks_exact_bytes_before_signoff(tmp_path):
    backend=Rehearsal()
    backend.state.update(task_number=1,run_id="t1")
    offered=backend.offer()
    offered["delivery"]["files"][0]["sha256"]="0"*64
    with pytest.raises(ValueError,match="version differs"):
        fetch_delivery(backend,"example",offered,tmp_path)
    assert not list(tmp_path.rglob("notice.md"))


def test_task_can_disable_lookup_from_an_existing_web_group(tmp_path):
    backend, lines = Rehearsal(), []
    room = Room(backend, "example", downloads=tmp_path, write=lines.append)
    room.observe({**backend.group, "source_mode":"web"})
    with pytest.raises(ValueError, match="Use /start"):
        room.command("/start --unknown")
    backend.continue_work.set()
    room.command("/start --no-web-search")
    until(room, lambda:room.state.get("status") == "WAITING_HUMAN")
    assert ("start", ("--no-web-search",)) in backend.calls
    backend.state.update(source_mode="web", task_source_mode="local_only")
    room.command("/status")
    until(room, lambda:any("disabled for Task 1/2" in line for line in lines))


def test_answer_is_retained_when_poll_sees_question_while_start_is_still_returning(tmp_path):
    backend,lines = Rehearsal(),[]
    room=Room(backend,"example",downloads=tmp_path,write=lines.append)
    room.observe(backend.state)
    room.command("/start")
    assert backend.started.wait(1)
    room.observe({**backend.state,"status":"WAITING_HUMAN","question":{
        "actor":"red","request_id":"q","text":"Who is attending?"}})
    room.command("/answer Visitors")
    assert not any(cmd=="reply" for cmd,_ in backend.calls)
    backend.continue_work.set()
    until(room,lambda:len(room.offers)==1)
    replies = [args for cmd,args in backend.calls if cmd=="reply"]
    assert replies == [("--request-id","q","--answer","Visitors")]
