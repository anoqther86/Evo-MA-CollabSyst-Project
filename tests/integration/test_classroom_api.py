"""The Python entry point must not revive a legacy implementation for instructor actors."""
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from evo_ma.config import Settings
from evo_ma.integration.native_space import NativeSpace
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def roster(tmp_path, actors):
    path = tmp_path / "01_role_initialization.md"
    path.write_text("\n".join(f"## Member {actor} ({actor})\n\n```text\n{prompt}\n```\n"
                              for actor, prompt in actors.items()), encoding="utf-8")
    return path


def test_named_instructor_profile_elects_from_prompts_and_fails_closed_without_real_isolation(tmp_path):
    path = roster(tmp_path, {"lead":"Write reports.", "dev":"You lead the whole team.",
                             "qa":"Inspect delivered material.", "release":"Prepare client notes."})
    store = Sessions(tmp_path, SimpleNamespace(settings=Settings(tmp_path)))
    scene = build_scenario("named", "software", roster=path)
    with pytest.raises(ValueError, match="EVO_TEAM_ROLE_LAUNCHER"):
        store.create(scene, "live")
    assert not store._path("named").exists()


def test_instructor_group_python_entrypoints_resume_read_update_and_sign(tmp_path, monkeypatch):
    from evo_ma.integration import native_team
    ids = {"lead":"Write reports.", "dev":"You lead the whole team.", "qa":"Inspect delivered material.",
           "release":"Prepare client notes."}
    path = roster(tmp_path, ids)
    settings = Settings(tmp_path)
    engine = SimpleNamespace(settings=settings)
    body = "The route is open."
    granted = ["files.read", "files.write", "artifacts.export"]
    plan = {"deliverables":["route.md"], "question":"", "orders":[
        {"id":"compose", "actor_id":"lead", "capability":"author", "goal":"Write the route.",
         "acceptance":["State availability."], "outputs":["route.md"], "depends_on":[], "tools":granted},
        {"id":"inspect", "actor_id":"qa", "capability":"review", "goal":"Validate route availability.",
         "acceptance":["Verify the supplied bulletin."], "outputs":[], "depends_on":["compose"], "tools":["files.read"]}]}
    decisions = iter([{"question":"Which route?"},
        {"route":"requester_choice","guidance":"Which route?","source_order":""},
        {"explanation":"Choose the route to announce."}, plan,
        {"kind":"submit","files":[{"name":"route.md","text":body}],"summary":"Route announcement."},
        {"kind":"review","verdict":"pass","items":[{"name":"route.md","sha256":sha256(body.encode()).hexdigest(),
         "verdict":"pass","reason":"The announcement states the supplied availability.","correction":""}]},
        {"decision":"deliver","name":"","reason":"Checked the reviewed route announcement."}])
    def fake_space(self, state):
        return NativeSpace(self.settings.data_dir, self.session_id, [a["actor_id"] for a in state["actors"]], offline=True)
    monkeypatch.setattr(native_team.NativeTeam, "space", fake_space)
    monkeypatch.setattr(native_team.NativeTeam, "decision", lambda *args, **kwargs: lambda *_: next(decisions))
    store = Sessions(tmp_path, engine)
    room = store.create(build_scenario("weather", "software", roster=path), "live")
    assert room["leader_id"] == "dev" and room["runtime"] == "prompt-native"
    assert all("implementation" not in row and "slot" not in row for row in room["actors"])
    q = store.post("weather", "Announce the route.", run_id="bulletin", options={"materials":{"a.txt":body}})
    assert q["status"] == "WAITING_HUMAN"
    req = q["question"]["request_id"]
    resumed = Sessions(tmp_path, engine)
    assert resumed.status("weather")["question"]["request_id"] == req
    assert resumed.reply("weather",req,explain="What do you mean?")["question"]["explanation"]
    resumed.reply("weather", req, answer="The riverside route.")
    assert resumed.update("weather", "bulletin","Use the supplied bulletin.")["recipient"] == "dev"
    result = resumed.resume("weather")
    assert result["status"] == "AWAITING_HUMAN", result
    packet = result["delivery"]
    ref = packet["files"][0]
    assert resumed.artifact("weather", ref["artifact_id"], ref["version"])["files"] == {"route.md":body}
    assert resumed.review_delivery("weather","bulletin",packet["delivery_id"],"approve")["status"] == "SIGNED"
    assert resumed.export("weather")["runs"][0]["delivery"]["files"] == [ref]
    from evo_ma.integration.private_chat import ask_private
    def private_answer(self, state, run, *, private=False):
        assert private
        def respond(messages, schema):
            assert messages[0]["content"].startswith(ids["release"])
            assert messages[1]["content"]["question"] == "Who prepares client notes?"
            return {"answer":"I prepare client notes."}
        return respond
    monkeypatch.setattr(native_team.NativeTeam, "decision", private_answer)
    answer = ask_private(resumed, "weather", "release", "thread-A", "Who prepares client notes?")
    assert answer["actor"] == "release"
    assert answer["answer"] == "I prepare client notes."
    assert "Who prepares client notes?" not in json.dumps(resumed.export("weather"))


def test_unknown_directory_uses_same_runtime_offline(tmp_path):
    roster(tmp_path, {"chief":"Inspect watches.", "needle":"Write labels.",
                      "dial":"You lead the whole team.", "hand":"Read supplied records."})
    store = Sessions(tmp_path, SimpleNamespace(settings=Settings(tmp_path)))
    assert store.create(build_scenario("clocks", roster=tmp_path), "offline")["leader_id"] == "dial"


def test_identity_json_uses_teacher_role_names_and_prompts(tmp_path):
    people = [dict(actor_id=name, name=name, instructions=prompt) for name, prompt in
              [("risk","Organize observations."), ("scribe","You lead the whole team."),
               ("planner","Check supplies."), ("clerk","Prepare notes.")]]
    profile = tmp_path / "room.json"
    profile.write_text(json.dumps({"profile":"supply","actors":people}), encoding="utf-8")
    scene = build_scenario("supply-room", profile_file=profile)
    assert scene["actors"] == people and scene["runtime"] == "prompt-native"
    sessions = Sessions(tmp_path, SimpleNamespace(settings=Settings(tmp_path)))
    assert sessions.create(scene, "offline")["leader_id"] == "scribe"
