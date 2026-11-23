"""Exercise feedback entry in a live console thread, including races with group work."""
from copy import deepcopy
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import sys

import pytest

from evo_ma.integration.console_room import Room
from evo_ma.integration.console_events import status_lines
from evo_ma.integration.team_chat import Terminal


class Service:
    def __init__(self, status="AWAITING_HUMAN"):
        self.state = {"run_id":"r", "task_number":1, "task_count":2, "status":status,
                      "feedback_clock_revision":0, "remaining_seconds":80,
                      "session_id":"g", "events":[], "actors":[], "orders":[], "staged_files":[]}
        self.messages = []
        self.begun = Event()
        self.release = Event()
        self.release.set()
        self.resumes = 0
        self.chat_calls = 0

    def call(self, command, group, *args):
        if command == "compose":
            options = dict(zip(args[::2], args[1::2]))
            action = options["--action"]
            if action == "begin":
                self.begun.set()
                assert self.release.wait(3)
                self.state.update(resume_status=self.state["status"], status="COMPOSING_FEEDBACK",
                                  feedback_draft={"id":"draft1","run_id":"r"})
            else:
                assert options["--draft-id"] == self.state.pop("feedback_draft")["id"]
                self.state["status"] = self.state.pop("resume_status")
                if action == "submit":
                    self.messages.append(options["--message"])
                    self.state["pending_updates"] = True
            self.state["feedback_clock_revision"] += 1
        elif command == "resume":
            self.resumes += 1
            self.state.update(pending_updates=False, status="BLOCKED")
        elif command == "chat":
            self.chat_calls += 1
            raise AssertionError("An unsubmitted draft reached chat")
        elif command != "status":
            raise AssertionError(command)
        return deepcopy(self.state)


def settle(room):
    limit = monotonic()+4
    while room.running and monotonic() < limit:
        room.tick(0)
        sleep(0.002)
    assert not room.running


def test_user_can_type_and_submit_while_begin_is_in_flight(tmp_path):
    service, lines = Service("WORKING"), []
    service.release.clear()
    room = Room(service, "g", downloads=tmp_path, write=lines.append)
    room.observe(deepcopy(service.state))
    room.command("/update")
    assert service.begun.wait(1) and room.editing_feedback
    room.command("Revise schedule.md v2.")
    room.command("/send Add the closing time.")
    service.release.set()
    settle(room)
    assert service.messages == ["Revise schedule.md v2.\nAdd the closing time."]
    assert not room.editing_feedback and service.resumes == 1 and not service.chat_calls
    assert any("sent to the leader" in line for line in lines)


def test_inspection_and_cancel_then_stale_poll_do_not_reopen_pause(tmp_path):
    service, lines = Service("BLOCKED"), []
    room = Room(service, "g", downloads=tmp_path, write=lines.append)
    room.observe(deepcopy(service.state))
    room.command("/update")
    settle(room)
    paused = deepcopy(service.state)
    assert "work clock paused" in status_lines(paused)[0]
    room.command("/debug")
    room.command("/files")
    settle(room)
    assert any("No file is available" in line for line in lines)
    room.command("A note I might discard.")
    room.command("/exit")
    assert not room.leave and any("unsent lines" in line for line in lines)
    with pytest.raises(ValueError, match="Feedback is open"):
        room.command("/accept")
    room.command("/cancel")
    settle(room)
    room.observe(paused)
    assert room.state["status"] == "BLOCKED" and not room.editing_feedback
    assert not service.messages and service.resumes == 0


def test_reopen_paused_room_and_cancel_from_second_window(tmp_path):
    service = Service("WORKING")
    first_lines, second_lines = [], []
    first = Room(service, "g", downloads=tmp_path, write=first_lines.append)
    first.observe(deepcopy(service.state))
    first.command("/update")
    settle(first)
    first.command("Local note.")
    reopened = Room(service, "g", downloads=tmp_path, write=second_lines.append)
    reopened.observe(deepcopy(service.state))
    assert reopened.editing_feedback and not reopened.feedback_lines
    reopened.command("/cancel")
    settle(reopened)
    first.observe(deepcopy(service.state))
    assert not first.editing_feedback and any("Your unsent text: Local note." in line for line in first_lines)
    assert not service.messages and service.resumes == 1


@pytest.mark.parametrize(("composing","expected"), [(True, "first line\nsecond line"), (False, "first line")])
def test_windows_feedback_paste_preserves_lines_as_a_single_input(monkeypatch, composing, expected):
    monkeypatch.setattr(Terminal, "_read_stream", lambda self: None)
    terminal = Terminal()
    terminal.windows_console = True
    monkeypatch.setattr(terminal, "_draw", lambda: None)
    monkeypatch.setattr(terminal, "_erase", lambda: None)
    keys = iter(["\x16","\r"])
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(kbhit=lambda:True, getwch=lambda:next(keys)))
    monkeypatch.setattr("evo_ma.integration.team_chat._clipboard_text", lambda:"first line\r\nsecond line")
    terminal.feedback_mode(composing)
    assert terminal.next() == expected
