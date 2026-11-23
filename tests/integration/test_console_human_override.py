from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import time
from zipfile import ZipFile

import pytest

from evo_ma.integration.console_files import disk_path
from evo_ma.integration.console_room import Room


class BlockedGroup:
    def __init__(self):
        self.calls = []
        self.body = b"Public guide, version two."
        ref = {"artifact_id":"guide","name":"guide.txt","owner":"author","version":2,
               "size":len(self.body),"sha256":sha256(self.body).hexdigest()}
        self.offer = {"delivery_id":"a"*64,"files":[ref],"documents":[],"missing":["map.txt"],
                      "warnings":["One direction needs checking."],"status":"AWAITING_OVERRIDE",
                      "acceptance_mode":"human_override"}
        self.t1 = {"run_id":"r1","task_number":1,"task_count":2,"tasks_started":1,
                   "status":"BLOCKED","partial_id":"unsigned-id","leader_id":"chief","actors":[],
                   "human_override_offer":self.offer,"staged_files":[ref]}
        self.t2 = {"run_id":"r2","task_number":2,"task_count":2,"tasks_started":2,"status":"TIMED_OUT",
                   "partial_id":"unsigned-2","leader_id":"chief","actors":[],"staged_files":[]}
        self.runs = [self.t1]

    def call(self, command, group, *args):
        self.calls.append((command,args))
        if command=="export" and not args:
            return {"runs":deepcopy(self.runs)}
        if command=="export":
            assert args[:3] == ("--delivery-id",self.offer["delivery_id"],"--download-dir")
            with ZipFile(disk_path(Path(args[3])/f"delivery-{args[1]}.zip"),"w") as archive:
                archive.writestr("guide.txt",self.body)
            return {}
        if command=="review-delivery":
            if args[5] == "continue-unsigned":
                assert args[3]==self.t1["partial_id"]
                return dict(self.t1,status="CONTINUED_UNSIGNED")
            assert args[1]=="r1" and args[5]=="accept-current"
            if args[3]!=self.offer["delivery_id"]:
                raise ValueError("Stale offer; inspect this task again.")
            signed={**self.offer,"run_id":"r1","status":"SIGNED","task_number":1}
            self.t1.update(status="SIGNED",delivery=signed)
            self.t1.pop("human_override_offer",None)
            return dict(self.runs[-1],signoff=signed)
        pytest.fail(command)


def drain(room):
    limit=time.monotonic()+4
    while room.running and time.monotonic()<limit:
        room.tick(0)
        time.sleep(.005)
    assert not room.running


def test_user_previews_remaining_caveats_and_signs_only_verified_copy(tmp_path):
    team,lines=BlockedGroup(),[]
    room=Room(team,"group",downloads=tmp_path,write=lines.append)
    room.observe(team.t1)
    room.command("/accept")
    drain(room)
    preview = "\n".join(lines)
    for detail in ("guide.txt (v2)","author","map.txt","One direction needs checking.","/confirm"):
        assert detail in preview
    assert not any(cmd=="review-delivery" for cmd,_ in team.calls)
    path = room.offers[team.offer["delivery_id"]]/"guide.txt"
    assert path.read_bytes()==team.body
    path.write_text("My edit.",encoding="utf-8")
    with pytest.raises(ValueError,match="local copy"):
        room.command("/confirm")
    room.command("/files")
    drain(room)
    room.command("/confirm I accept these limitations.")
    drain(room)
    assert team.calls[-1][1][-2:]==("--feedback","I accept these limitations.")
    assert path.read_text(encoding="utf-8")=="My edit."
    assert room.state["status"]=="SIGNED"


def test_sign_prior_unsigned_run_without_changing_other_work(tmp_path):
    team,lines=BlockedGroup(),[]
    team.t1["status"]="CONTINUED_UNSIGNED"
    team.runs.append(team.t2)
    room=Room(team,"group",downloads=tmp_path,write=lines.append)
    room.observe(team.t2)
    room.command("/accept")
    assert "Task 2 has no submitted customer deliverable" in lines[-1]
    room.command("/accept 1")
    drain(room)
    assert room.pending_override["run_id"]=="r1" and room.state["run_id"]=="r2"
    room.command("/confirm")
    drain(room)
    assert room.state["status"]=="TIMED_OUT" and team.t1["status"]=="SIGNED"
    assert any("Task 1 signed by requester" in line for line in lines)


def test_sign_disclosed_pending_instruction_without_resuming_agent(tmp_path):
    team, lines = BlockedGroup(), []
    team.offer["warnings"].append("Unapplied requester instruction: Add a map.")
    room = Room(team, "group", downloads=tmp_path, write=lines.append)
    room.observe(team.t1)
    room.command("/accept")
    drain(room)
    room.observe(dict(team.t1, pending_updates=True))
    assert any("Add a map." in line for line in lines)
    room.command("/confirm")
    drain(room)
    assert room.state["status"] == "SIGNED"
    assert all(command != "resume" for command, _ in team.calls)


def test_stale_historical_consent_and_unsigned_continuation_are_separate(tmp_path):
    team,lines=BlockedGroup(),[]
    room=Room(team,"group",downloads=tmp_path,write=lines.append)
    room.observe(team.t1)
    room.command("/accept")
    drain(room)
    team.offer = dict(team.offer,delivery_id="b"*64)
    room.command("/confirm")
    drain(room)
    assert team.t1["status"]=="BLOCKED" and any("Stale offer" in line for line in lines)
    with pytest.raises(ValueError,match="inspect a current version"):
        room.command("/confirm")
    room.command("/continue")
    drain(room)
    assert team.calls[-1][1][3] == "unsigned-id"
