import hashlib
import os
from pathlib import Path
import time
from zipfile import ZipFile

import pytest

from evo_ma.integration.console_events import FolderLine, GroupFeed, inventory_rows
from evo_ma.integration.console_files import disk_path
from evo_ma.integration.console_room import Room
from evo_ma.integration.team_chat import Terminal


NAME = "public pages/news #1.md"


def ref(author, version, text):
    data = text.encode()
    return {"name":NAME, "artifact_id":author, "owner":author, "version":version, "size":len(data),
            "sha256":hashlib.sha256(data).hexdigest()}


@pytest.mark.skipif(os.name != "nt", reason="Windows Terminal folder URI conversion")
def test_folder_link_round_trips_with_local_windows_unicode_decoding(tmp_path):
    import ctypes
    folder = tmp_path / "来源 #2 + 50%"
    uri = FolderLine("Go to ", folder).terminal_text().split("\033]8;;")[1].split("\033")[0]
    assert "%23" in uri and "%25" in uri
    buffer = ctypes.create_unicode_buffer(8192)
    length = ctypes.c_uint(len(buffer))
    assert ctypes.windll.shlwapi.PathCreateFromUrlW(uri, buffer, ctypes.byref(length), 0) == 0
    assert Path(buffer.value) == folder


def test_customer_list_changes_on_replan_even_with_same_order_ids():
    feed = GroupFeed()
    plan = {"event":"leader_issued_plan"}
    current = {"run_id":"n", "task_number":1, "status":"WORKING", "deliverables":[NAME,"notice.txt"],
               "orders":[{"actor_id":"writer","outputs":[NAME,"notes.txt"]}], "events":[plan]}
    first = "\n".join(feed.observe(current))
    assert NAME in first and "notice.txt" in first and "no version or folder yet" in first
    assert "notes.txt" not in first and not feed.observe(current)
    current = {**current, "status":"PLANNING", "deliverables":[], "orders":[], "events":[plan,{"event":"requester_update_received_by_leader"}]}
    assert "revising the delivery list" in " ".join(feed.observe(current))
    revised = {**current, "status":"WORKING", "deliverables":["faq.md"], "events":[*current["events"],plan]}
    shown = "\n".join(feed.observe(revised))
    assert "updated" in shown and "faq.md" in shown and NAME not in shown


def test_inventory_pins_to_current_authorship_and_revision_baseline():
    previous, submitted, draft = ref("past",8,"old"),ref("new",1,"first"),ref("new",2,"working")
    state = {"deliverables":[NAME,"missing"], "orders":[{"actor_id":"new","outputs":[NAME],
              "baseline":[submitted],"exports":[draft],"files":[]}],
              "staged_files":[previous,submitted], "exported_files":[draft]}
    assert inventory_rows(state,{})[0] == (True,NAME,draft,"Exported draft","new")
    state["orders"][0]["exports"] = []
    assert inventory_rows(state,{})[0] == (True,NAME,submitted,"Prior submission","new")
    state["orders"][0].pop("baseline")
    assert inventory_rows(state,{})[0] == (True,NAME,None,"Planned only","new")
    assert all(not row[0] for row in inventory_rows(state,{})[2:])


def test_files_renders_verified_clickable_folders_with_historical_and_unproduced_rows(tmp_path, monkeypatch, capsys):
    current, older = ref("writer",2,"updated"),ref("oldwriter",2,"old")
    packet = {"delivery_id":"a"*64, "status":"AWAITING_OVERRIDE", "files":[current]}
    state = {"status":"BLOCKED","run_id":"n1","task_number":1,"tasks_started":1,"events":[],
             "deliverables":[NAME,"missing.md"],"orders":[{"actor_id":"writer", "outputs":[NAME], "files":[current]}],
             "human_override_offer":packet,"staged_files":[older,current]}
    class Bridge:
        def call(self,command,group,*args):
            if command=="artifact":
                assert args[1]==older["artifact_id"]
                return {"files":{NAME:"old"}, "ref":older}
            assert command=="export"
            with ZipFile(disk_path(Path(args[-1])/("delivery-"+packet["delivery_id"]+".zip")),"w") as zipfile:
                zipfile.writestr(NAME,"updated")
            return {}
    lines=[]
    room=Room(Bridge(),"test",downloads=tmp_path,write=lines.append)
    room.observe(state)
    room.command("/files")
    until=time.monotonic()+5
    while room.running and time.monotonic()<until:
        room.tick(0)
        time.sleep(.01)
    assert not room.running
    final, absent, history=room.folder_options
    assert absent is None and final!=history
    assert (final/"news #1.md").read_text()=="updated" and (history/"news #1.md").read_text()=="old"
    selected = [line for line in lines if isinstance(line,FolderLine) and line.folder==final][-1]
    assert "v2" in selected and "writer" in selected
    terminal=Terminal.__new__(Terminal)
    terminal.windows_console=False
    terminal.links_enabled=True
    terminal.write(selected)
    visible=capsys.readouterr().out
    assert "\033]8;;"+final.absolute().as_uri()+"\033\\" in visible and "%20" in visible
    terminal.write("\033]8;;https://example.invalid\033\\Spoof\033]8;;\033\\")
    assert "\033" not in capsys.readouterr().out
    with pytest.raises(ValueError,match="no local copy"):
        room.command("/open 2")
    opened=[]
    if os.name=="nt":
        monkeypatch.setattr(os,"startfile",opened.append)
    room.command("/open 3")
    assert lines[-1].folder==history and (os.name!="nt" or opened==[history])
