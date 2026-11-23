from hashlib import sha256
import os
import time

from evo_ma.integration.console_events import debug_lines
from evo_ma.integration.console_room import Room


def drained(room):
    deadline = time.monotonic() + 5
    while room.running and time.monotonic() < deadline:
        room.tick(0)
        time.sleep(0.005)
    assert not room.running


def test_empty_files_shows_planned_name_and_debug_identifies_historical_actor(tmp_path):
    lines = []
    room = Room(None, "g", downloads=tmp_path, write=lines.append)
    state = {"run_id":"t1", "task_number":1, "status":"BLOCKED", "remaining_seconds":25,
             "error":"No bounded regular file with this name exists in the actor workspace.",
             "orders":[{"id":"gather", "actor_id":"scribe", "outputs":["brief.txt"], "status":"queued"}],
             "events":[{"event":"member_action", "action":"tool", "order":"gather", "actor":"scribe"}],
             "actors":[{"actor_id":"scribe", "name":"Recorder"}]}
    room.observe(state)
    room.command("/files")
    room.command("/open")
    assert not room.running and not list(tmp_path.iterdir())
    text = "\n".join(lines)
    assert "0 submitted" in text and "Planned only · Recorder · brief.txt" in text
    assert "No file is available" in text
    debug = "\n".join(debug_lines(state))
    assert "Last tool call · Recorder · gather" in debug and "did not save the tool or filename" in debug


def test_historical_export_and_submission_download_without_formal_delivery(tmp_path, monkeypatch):
    if os.name == "nt":
        monkeypatch.setattr(os, "startfile", lambda path: None)
    def file(name, body):
        return {"artifact_id":name, "owner":"writer", "version":1, "name":name, "size":len(body),
                "sha256":sha256(body.encode()).hexdigest()}
    old = file("notes.txt", "notes")
    draft = file("guide.txt", "draft")
    past = {"run_id":"t1", "task_number":1, "status":"CONTINUED_UNSIGNED", "staged_files":[old],
            "exported_files":[draft], "orders":[]}
    class Bridge:
        def call(self, command, group, *args):
            if command == "export":
                return {"runs":[past]}
            assert command == "artifact"
            ref, body = (old,"notes") if args[1] == old["artifact_id"] else (draft,"draft")
            return {"ref":ref, "files":{ref["name"]:body}}
    lines = []
    room = Room(Bridge(), "g", downloads=tmp_path, write=lines.append)
    room.observe({"run_id":"t2", "task_number":2, "tasks_started":2, "status":"BLOCKED"})
    room.command("/files 1")
    drained(room)
    room.command("/open")
    text = "\n".join(lines)
    assert "Submitted · notes.txt (v1)" in text and "Exported draft · guide.txt (v1)" in text
    assert str(tmp_path / "g" / "task-1" / "staged") in lines[-1]
    assert next(tmp_path.rglob("guide.txt")).read_text() == "draft"
    room.command("/files 2")
    room.command("/open")
    assert "Task 2 has no available files" in lines[-1]
