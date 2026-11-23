from copy import deepcopy
from hashlib import sha256
from time import monotonic, sleep

import pytest

from evo_ma.integration.console_room import Room


class FileRoom:
    def __init__(self):
        self.bodies = {}
        self.updates = []
        self.draft = None
        self.state = {"run_id":"r2","session_id":"test","task_number":2,"task_count":2,"tasks_started":2,
                      "status":"BLOCKED","actors":[],"events":[],"deliverables":["schedule.txt","labels.txt"],
                      "staged_files":[],"orders":[{"actor_id":"author","outputs":["schedule.txt","labels.txt"],
                      "files":[],"id":"prep","status":"queued"}],"feedback_clock_revision":0}
        self.publish(2)
        prior = deepcopy(self.state)
        prior.update(run_id="r1", task_number=1)
        self.prior = prior

    def publish(self, version):
        text = f"Weekday {version}"
        ref = {"artifact_id":"schedule-id","name":"schedule.txt","owner":"author","version":version,
               "size":len(text),"sha256":sha256(text.encode()).hexdigest()}
        self.state["staged_files"].append(ref)
        self.state["orders"][0]["files"] = [ref]
        self.bodies[version] = text

    def call(self, command, group, *args):
        opts = dict(zip(args[::2], args[1::2]))
        if command == "artifact":
            version = int(opts["--version"])
            return {"ref":next(r for r in self.state["staged_files"] if r["version"]==version),
                    "files":{"schedule.txt":self.bodies[version]}}
        if command == "export":
            return {"runs":[self.prior,self.state]}
        if command == "update":
            self.updates.append((opts["--base-ref"],opts["--message"]))
            return {"recipient":"lead"}
        if command == "compose":
            assert opts["--run-id"] == "r2"
            if opts["--action"] == "begin":
                selected = opts["--base-ref"]
                base = next(r for r in self.state["staged_files"] if selected == f"schedule-id@{r['version']}")
                self.draft = {"id":"test-draft","run_id":"r2","base":base}
                self.state.update(feedback_draft=self.draft, status="COMPOSING_FEEDBACK", resume_status="BLOCKED")
            else:
                assert opts["--action"] == "submit" and opts["--draft-id"] == self.draft["id"]
                assert "--base-ref" not in opts
                self.updates.append((f"schedule-id@{self.draft['base']['version']}",opts["--message"]))
                self.state.pop("feedback_draft")
                self.state.update(status="BLOCKED",pending_updates=True)
            self.state["feedback_clock_revision"] += 1
        elif command == "resume":
            self.state["pending_updates"] = False
        elif command != "status":
            raise AssertionError(command)
        return deepcopy(self.state)


def settle(room):
    deadline = monotonic()+4
    while room.running and monotonic()<deadline:
        room.tick(0)
        sleep(.002)
    assert not room.running


def test_targeted_inline_update_requires_a_version_selected_in_this_window(tmp_path):
    service, lines = FileRoom(), []
    room = Room(service,"test",downloads=tmp_path,write=lines.append)
    other = Room(service,"test",downloads=tmp_path,write=lambda line:None)
    for window in (room, other):
        window.observe(deepcopy(service.state))
    room.command("/files 1")
    settle(room)
    with pytest.raises(ValueError,match="current task"):
        room.command("/update #1 Edit the time.")
    room.command("/files")
    settle(room)
    with pytest.raises(ValueError,match="with a version"):
        room.command("/update #2 Edit the label.")
    with pytest.raises(ValueError,match="current task"):
        other.command("/update #1 Edit the time.")
    room.command("/update #1 Edit the time.")
    settle(room)
    assert service.updates == [("schedule-id@2","Edit the time.")]


def test_version_picked_before_composing_survives_an_inventory_refresh(tmp_path):
    service, lines = FileRoom(), []
    room = Room(service,"test",downloads=tmp_path,write=lines.append)
    room.observe(deepcopy(service.state))
    room.command("/files")
    settle(room)
    room.command("/update #1")
    settle(room)
    assert service.draft["base"]["version"] == 2
    service.publish(3)
    room.observe(deepcopy(service.state))
    room.command("/files")
    settle(room)
    assert any("v3" in str(line) for line in lines)
    room.command("Use my selected version.")
    room.command("/send")
    settle(room)
    assert service.updates == [("schedule-id@2","Use my selected version.")]
