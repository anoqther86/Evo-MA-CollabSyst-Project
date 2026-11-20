"""Group continuity, teacher role imports and durable assignment boundaries."""
from __future__ import annotations

from copy import deepcopy
import json
from zipfile import ZipFile

import pytest

from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def test_teacher_import_preserves_id_and_instructions_without_loading_task(tmp_path):
    archive = tmp_path / "teacher.zip"
    actors = {"lead": "Lead", "dev":"Developer", "qa":"Tester", "release":"Release manager"}
    # New test prompts use the teacher's file structure, not the supplied tasks.
    roster = "\n".join(f"## {name} ({actor})\n\n```text\nExercise role {actor}.\n```\n"
                       for actor, name in actors.items())
    with ZipFile(archive, "w") as out:
        out.writestr("scenario_1_software_engineering 2/01_role_initialization.md", roster)
        out.writestr("scenario_1_software_engineering 2/02_task_1.md", "unrelated-test-input")
    team = build_scenario("test", "software", roster=archive)
    assert team["scope_id"] == "group:test"
    assert [a["actor_id"] for a in team["actors"]] == list(actors)
    assert team["actors"][-1]["implementation"] == "persona"
    assert team["actors"][1]["instructions"] == "Exercise role dev."
    assert "unrelated-test-input" not in json.dumps(team)


def test_custom_profile_rejects_ambiguous_actor_identity(tmp_path):
    team = build_scenario("a")
    actors = team["actors"]
    actors[-1]["actor_id"] = actors[0]["actor_id"]
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({"profile":"custom", "actors":actors}), encoding="utf-8")
    with pytest.raises(ValueError, match="distinct"):
        build_scenario("test", profile_file=profile)


class InterruptedController:
    """A public run snapshot survives interruption before the session gets a return."""
    def __init__(self):
        self.runs = {}
        self.create_count = 0
        self.fail_once = False

    def create(self, *, run_id, goal, scenario, messages, prior_artifacts, mode, options):
        self.create_count += 1
        assert run_id not in self.runs
        scope = scenario["scope_id"]
        ref = {"artifact_id":"artifact-7", "version":1, "media_type":"text/plain", "sha256":"0"*64}
        new_input = {"task_id":"t1", "parent_task_id":None, "task_kind":"goal", "assigned_agent":"coordinator",
                     "goal":goal, "scope_id":scope, "inputs":[a["ref"] for a in prior_artifacts]}
        self.runs[run_id] = {
            "scenario":deepcopy(scenario), "run_id":run_id, "root_task_id":"t1", "status":"RUNNING",
            "messages":[*messages, {"message_id":"m1", "scope_id":scope, "content":goal, "sender":"human"},
                        {"message_id":"m2", "scope_id":scope, "content":"reported to group", "sender":"coder"},
                        {"message_id":"p", "scope_id":"private:a", "content":"PRIVATE", "sender":"human"}],
            "requests":{}, "artifacts":{"artifact-7:1":{"ref":ref, "scopes":[scope]}},
            "tasks":{"t1":{"input":new_input, "status":"DONE", "artifact_refs":[ref]},
                     "private":{"input":{"scope_id":"private:a"}, "status":"DONE"}},
        }
        if self.fail_once:
            self.fail_once = False
            raise OSError("controller interrupted after durable snapshot")

    def snapshot(self, run_id):
        if run_id not in self.runs:
            raise FileNotFoundError(run_id)
        return deepcopy(self.runs[run_id])

    def advance(self, run_id):
        self.runs[run_id]["status"] = "DONE"

    def artifact(self, run_id, ref, scope):
        return {"delivered.txt":"verified"}


def test_recover_registered_run_then_continue_same_group_only(tmp_path):
    engine = InterruptedController()
    store = Sessions(tmp_path, engine)
    store.create(build_scenario("desk"), "offline")
    engine.fail_once = True
    with pytest.raises(OSError, match="interrupted"):
        store.post("desk", "Register device", run_id="a1", provenance="proxy-rehearsal")
    with pytest.raises(ValueError, match="active assignment"):
        store.post("desk", "Premature second assignment", run_id="a2")
    store = Sessions(tmp_path, engine)
    assert store.resume("desk")["status"] == "DONE"
    assert engine.create_count == 1
    store.post("desk", "Summarize registers", run_id="a2")
    current = engine.snapshot("a2")
    assert current["tasks"]["t1"]["input"]["inputs"][0]["sha256"] == "0"*64
    inherited = [m["content"] for m in current["messages"] if m["message_id"].startswith("history-")]
    assert inherited == ["[human; proxy-rehearsal] Register device", "[builder; coder] reported to group"]
    exported = store.export("desk")
    assert [len(run["messages"]) for run in exported["runs"]] == [2, 2]
    assert "PRIVATE" not in json.dumps(exported)
    assert store.artifact("desk", "artifact-7", 1)["files"] == {"delivered.txt":"verified"}
    store.create(build_scenario("other"), "offline")
    with pytest.raises(ValueError, match="already been assigned"):
        store.post("other", "Try reused ID", run_id="a1")
    with pytest.raises(ValueError, match="no completed delivery"):
        store.artifact("other", "artifact-7", 1)
    store.post("other", "Unrelated assignment", run_id="b1")
    assert not engine.snapshot("b1")["tasks"]["t1"]["input"]["inputs"]
