"""Exercise private chat without a real model, terminal or desktop."""
from types import SimpleNamespace

from evo_ma.integration import console_private as chat


class Bridge:
    def __init__(self):
        self.calls = []
        self.state = {
            "run_id": "crew-t1", "status": "WORKING", "task_number": 1, "leader_id": "bell",
            "orders": [
                {"id":"writing","actor_id":"reed","goal":"Write the leaflet.","outputs":["leaflet.md"],
                 "status":"queued","capability":"produce"},
                {"id":"checks","actor_id":"quill","goal":"Private plans of another worker","outputs":[],
                 "status":"queued","capability":"review"}]}

    def call(self, verb, group, *arguments):
        self.calls.append((verb, group, *arguments))
        if verb == "status":
            return self.state
        assert verb == "private"
        result = {"answer":"Private reply.", "backend_debug":"internal diagnostics"}
        if "--work-change" in arguments:
            result["change"] = {"status":"QUEUED", "route":"direct"}
        return result


def conversation(bridge, lines, task="crew-t1"):
    inputs = iter(lines)
    output = []
    chat.private_chat(bridge, "crew", "reed", thread="one", run_id=task,
                      read=lambda prompt:next(inputs), write=output.append)
    return "\n".join(output)


def test_private_conversation_shows_only_own_work_and_sends_no_group_messages():
    bridge = Bridge()
    screen = conversation(bridge, ["/status", "Could you answer a separate question?", "/close"])
    assert "Write the leaflet." in screen and "Private reply." in screen
    assert "internal diagnostics" not in screen and "another worker" not in screen
    assert [call[0] for call in bridge.calls] == ["status","private"]
    private, = (call for call in bridge.calls if call[0] == "private")
    assert "--work-change" not in private
    assert private[private.index("--thread")+1] == "one"


def test_only_confirmed_change_is_forwarded_with_the_current_member_order():
    bridge = Bridge()
    screen = conversation(bridge, [
        "Do not share this preliminary thought.",
        "/change Omit my initial draft.", "n",
        "/change Add the date to the header.", "y", "/close"])
    changes = [call for call in bridge.calls if "--work-change" in call]
    assert len(changes) == 1
    change, = changes
    assert change[change.index("--work-change")+1] == "Add the date to the header."
    assert change[change.index("--work-order")+1] == "writing"
    assert change[change.index("--run-id")+1] == "crew-t1"
    assert all("preliminary" not in arg for arg in change)
    assert "Change cancelled" in screen and "received your change for reed" in screen


def test_close_during_change_and_stale_task_both_leave_group_untouched():
    bridge = Bridge()
    conversation(bridge, ["/change", "/close"])
    assert [call[0] for call in bridge.calls] == ["status"]
    screen = conversation(bridge, ["/change Share this with the previous task.", "/close"], task="crew-t0")
    assert "another task" in screen
    assert [call[0] for call in bridge.calls] == ["status","status"]


def test_windows_child_has_independent_console_and_only_routing_ids_in_arguments(monkeypatch, tmp_path):
    launched = []
    monkeypatch.setattr(chat, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(chat.subprocess, "CREATE_NEW_CONSOLE", 16, raising=False)
    monkeypatch.setattr(chat.subprocess, "Popen", lambda command,**kwargs:launched.append((command, kwargs)))
    chat.open_private_window("crew","reed",thread="one",run_id="crew-t1",repo_root=tmp_path)
    (command,kwargs), = launched
    assert command[0] == chat.sys.executable
    assert command[2:] == ["--group","crew","--actor","reed","--thread","one","--run-id","crew-t1"]
    assert kwargs == {"cwd":tmp_path.resolve(), "creationflags":16, "close_fds":True}
