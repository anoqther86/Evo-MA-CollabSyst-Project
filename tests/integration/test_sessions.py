"""Group continuity, teacher role imports and durable assignment boundaries."""
from __future__ import annotations

from copy import deepcopy
import json
from zipfile import ZipFile

import pytest

from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def test_search_policy_survives_team_engine_restart(tmp_path):
    from evo_ma.config import Settings
    from evo_ma.integration.case_options import validate_options
    from evo_ma.integration.engine import TeamEngine

    settings = Settings(tmp_path, provider="hkgai", model="fixture",
                        base_url="https://api1.hkgai.net", api_key="fixture")
    scenario = build_scenario("packing")
    for run_id, options, expected in (("records", {"web_search": False}, False), ("default", {}, True)):
        validate_options("live", options)
        TeamEngine(settings).create(run_id=run_id, goal="Read the records.", scenario=scenario,
                                    messages=[], prior_artifacts=[], mode="live", options=options)
        gateway = TeamEngine(settings)._for_run(run_id).tools
        for role in ("researcher", "reviewer"):
            assert ("search.query" in gateway.catalog(role)) == expected
            assert ("search.fetch" in gateway.catalog(role)) == expected
    with pytest.raises(ValueError, match="web_search must be a boolean"):
        validate_options("live", {"web_search": "false"})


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
    assert team["actors"][-1]["implementation"] == "researcher"
    research_team = build_scenario("research-team", "software", roster=archive,
                                   researcher_implementation="researcher")
    assert research_team["actors"][-1] == {**team["actors"][-1], "implementation": "researcher"}
    assert research_team["actors"][:-1] == team["actors"][:-1]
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


def test_cli_rejects_unverified_or_changed_member_launcher(tmp_path):
    import hashlib
    import os
    from evo_ma.contracts import ROLES
    from evo_ma.integration.session_cli import verified_role_launcher

    with pytest.raises(ValueError, match="Set EVO_TEAM_ROLE_LAUNCHER"):
        verified_role_launcher(None)
    launcher = tmp_path / "fixed-role"
    launcher.write_text("fixture")
    launcher.chmod(0o700)
    with pytest.raises(ValueError, match="Prepare and verify"):
        verified_role_launcher(launcher)
    digest = hashlib.sha256(launcher.read_bytes()).hexdigest()
    spaces = {role: {"passed": True, "checks": {"other_team_private_spaces_absent": True}} for role in ROLES}
    record = {"passed": True, "host": os.uname().nodename, "spaces": spaces,
              "channels": {role: {"passed": True} for role in ROLES}, "launcher_sha256": digest}
    (tmp_path / "verification.json").write_text(json.dumps(record))
    assert verified_role_launcher(launcher) == digest
    launcher.write_text("different")
    with pytest.raises(ValueError, match="does not match"):
        verified_role_launcher(launcher)


OFFLINE_POST = {
    "scripts": {
        "coordinator": [{
            "kind": "submit",
            "payload": {
                "result_type": "answer", "summary": "Fixture",
                "artifact_refs": [], "evidence_event_ids": [],
            },
        }],
    },
}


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
            "scenario":deepcopy(scenario), "mode":"mock" if mode == "offline" else "real", "run_id":run_id, "root_task_id":"t1", "status":"RUNNING",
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
        store.post("desk", "Register device", run_id="a1", options=OFFLINE_POST, provenance="proxy-rehearsal")
    with pytest.raises(ValueError, match="active assignment"):
        store.post("desk", "Premature second assignment", run_id="a2", options=OFFLINE_POST)
    store = Sessions(tmp_path, engine)
    assert store.resume("desk")["status"] == "DONE"
    assert engine.create_count == 1
    store.post("desk", "Summarize registers", run_id="a2", options=OFFLINE_POST)
    current = engine.snapshot("a2")
    assert current["tasks"]["t1"]["input"]["inputs"][0]["sha256"] == "0"*64
    inherited = [m for m in current["messages"] if m["message_id"].startswith("history-")]
    assert [m["content"] for m in inherited] == [
        "[human; proxy-rehearsal] Register device", "[builder; coder] reported to group",
        "Prior run a1 ended DONE. This group received 1 artifact (artifact-7@v1)."]
    assert inherited[-1]["sender"] == "system" and inherited[-1]["scope_id"] == "group:desk"
    exported = store.export("desk")
    assert [len(run["messages"]) for run in exported["runs"]] == [2, 2]
    assert "PRIVATE" not in json.dumps(exported)
    assert store.artifact("desk", "artifact-7", 1)["files"] == {"delivered.txt":"verified"}
    store.create(build_scenario("other"), "offline")
    with pytest.raises(ValueError, match="already been assigned"):
        store.post("other", "Try reused ID", run_id="a1", options=OFFLINE_POST)
    with pytest.raises(ValueError, match="no completed delivery"):
        store.artifact("other", "artifact-7", 1)
    store.post("other", "Unrelated assignment", run_id="b1", options=OFFLINE_POST)
    assert not engine.snapshot("b1")["tasks"]["t1"]["input"]["inputs"]


def test_failed_and_undelivered_work_remain_visible_as_status_only(tmp_path):
    engine = InterruptedController()
    groups = Sessions(tmp_path, engine)
    groups.create(build_scenario("records"), "offline")
    groups.post("records", "Prepare a release", run_id="draft", options=OFFLINE_POST)
    # An older snapshot may contain staged artifacts even when the root never delivered.
    engine.runs["draft"]["status"] = engine.runs["draft"]["tasks"]["t1"]["status"] = "FAILED"
    groups.post("records", "Extend the release", run_id="extend", options=OFFLINE_POST)
    second = engine.snapshot("extend")
    assert second["tasks"]["t1"]["input"]["inputs"] == []
    outcome, = [m for m in second["messages"] if m["sender"] == "system"]
    assert outcome == {"message_id": "history-outcome-draft", "sender": "system", "scope_id": "group:records",
                       "content": "Prior run draft ended FAILED. This group received 0 artifacts."}
    # An otherwise successful task may not publish an artifact to this group.
    engine.runs["extend"]["artifacts"]["artifact-7:1"]["scopes"] = ["private:a"]
    groups.post("records", "New independent topic", run_id="fresh", options=OFFLINE_POST)
    third = engine.snapshot("fresh")
    assert not third["tasks"]["t1"]["input"]["inputs"]
    outcomes = [m for m in third["messages"] if m["sender"] == "system"]
    assert outcomes == [outcome, {"message_id": "history-outcome-extend", "sender": "system",
                                 "scope_id": "group:records", "content": "Prior run extend ended DONE. This group received 0 artifacts."}]
    groups.create(build_scenario("elsewhere"), "offline")
    groups.post("elsewhere", "Separate work", run_id="isolated", options=OFFLINE_POST)
    assert not any(m["sender"] == "system" for m in engine.snapshot("isolated")["messages"])


def test_requester_releases_only_the_version_they_inspected(tmp_path):
    engine = InterruptedController()
    team = Sessions(tmp_path, engine)
    scene = build_scenario("desk")
    team.create(scene, "offline", require_delivery_approval=True)
    review = team.post("desk", "Publish figures", run_id="first", options=OFFLINE_POST)["delivery_review"]
    assert review["status"] == "AWAITING_HUMAN" and review["question"]
    notice = team.status("desk")["messages"][-1]
    assert notice["provenance"] == "delivery-workflow" and review["delivery_id"] in notice["content"]
    assert review["documents"][0]["ref"]["sha256"] == "0" * 64
    with pytest.raises(ValueError, match="requester must approve"):
        team.post("desk", "Explain figures", options=OFFLINE_POST)
    with pytest.raises(ValueError, match="requester decision"):
        team.review_delivery("desk", "first", review["delivery_id"], "approve", provenance="proxy-rehearsal")
    with pytest.raises(ValueError, match="matching complete delivery"):
        team.review_delivery("desk", "first", "unseen-delivery", "approve")
    engine.runs["first"]["tasks"]["t1"]["summary"] = "Updated caption"
    refreshed = team.status("desk")["delivery_review"]
    assert refreshed["delivery_id"] != review["delivery_id"]
    with pytest.raises(ValueError, match="matching complete delivery"):
        team.review_delivery("desk", "first", review["delivery_id"], "approve")
    accepted = team.review_delivery("desk", "first", refreshed["delivery_id"], "approve")
    signed = accepted["signed_documents"][0]
    assert signed["ref"] == refreshed["documents"][0]["ref"] and signed["download_name"] in notice["content"]
    assert team.review_delivery("desk", "first", refreshed["delivery_id"], "approve") == accepted
    restarted = Sessions(tmp_path, engine)
    assert restarted.status("desk")["delivery_review"]["status"] == "APPROVED"
    decision = restarted.status("desk")["messages"][-1]
    assert decision["slot"] == decision["provenance"] == "human"
    restarted.post("desk", "Explain figures", run_id="second", options=OFFLINE_POST)
    inputs = engine.snapshot("second")["tasks"]["t1"]["input"]["inputs"]
    assert inputs == [refreshed["documents"][0]["ref"]]
    assert engine.snapshot("second")["scenario"] == scene


def test_requester_can_return_work_and_review_the_new_submission(tmp_path):
    engine = InterruptedController()
    team = Sessions(tmp_path, engine)
    team.create(build_scenario("garden"), "offline", require_delivery_approval=True)
    review = team.post("garden", "Plan planting", run_id="draft", options=OFFLINE_POST)["delivery_review"]
    feedback = "Show which beds are shaded."
    engine.runs["draft"]["tasks"]["t1"]["input"]["acceptance"] = ["Keep the east gate open."]
    receipt = team.review_delivery("garden", "draft", review["delivery_id"], "revise", feedback=feedback)
    assert receipt["feedback"] == feedback and receipt["current_assignment"]["run_id"] == receipt["followup_run_id"]
    with pytest.raises(ValueError, match="revision must retry"):
        team.post("garden", "Begin procurement", revision_of="draft", options=OFFLINE_POST)
    revised = team.status("garden")["delivery_review"]
    assert feedback in team._load("garden")["runs"][-1]["options"]["acceptance"]
    assert "Keep the east gate open." in team._load("garden")["runs"][-1]["options"]["acceptance"]
    assert revised["delivery_id"] != review["delivery_id"] and revised["status"] == "AWAITING_HUMAN"
    with pytest.raises(ValueError, match="current assignment"):
        team.review_delivery("garden", "draft", review["delivery_id"], "approve")
    team.review_delivery("garden", receipt["followup_run_id"], revised["delivery_id"], "approve")


def test_retry_preserves_only_the_actual_members_authorized_edit():
    from evo_ma.integration.member_dialogue import PRESENTATION_EDITS
    from evo_ma.integration.revision_work import bind_continued_edits, continued_edits, outstanding_edits
    scope = "group:harbor"
    def order(role, goal, acceptance):
        return {"input":{"scope_id":scope, "task_kind":"work", "assigned_agent":role,
                         "task_id":role, "goal":goal, "acceptance":acceptance}, "status":"OFFERED"}
    first = order("coder", "Write the berth instructions.", [])
    private = deepcopy(first)
    private["input"]["scope_id"] = "private:coder:captain"
    first["member_changes"] = [{"id":"one", "decision":"direct", "operation":"number_headings"}]
    private["member_changes"] = [{"id":"never-share", "decision":"direct", "operation":"number_headings"}]
    edits = continued_edits({"tasks":{"crew":first,"private":private}, "run_id":"draft"}, scope)
    assert [item["id"] for item in edits] == ["one"]
    instruction = PRESENTATION_EDITS["number_headings"]
    author = order("coder", "Revise docking manual.", [instruction])
    reviewer = order("reviewer", "Read the manual.", [instruction])
    other = order("coder", "Compute the ferry timetable.", [])
    state = {"team_options":{"continued_member_edits":edits}, "scenario":{"scope_id":scope},
             "tasks":{"manual":author,"test":reviewer,"times":other}}
    assert bind_continued_edits(state)
    assert not bind_continued_edits(state) and outstanding_edits(state) == edits
    assert "member_changes" not in reviewer and "member_changes" not in other
    assert author["member_changes"][0]["continued_from"] == "draft"
    author["status"] = "DONE"
    assert outstanding_edits(state) == edits
    author["member_changes"][0]["verification"] = {"checked_outputs":["manual.md"]}
    assert outstanding_edits(state) == []


def test_inaccessible_or_corrupt_deliveries_cannot_release_next_task(tmp_path, monkeypatch):
    engine = InterruptedController()
    team = Sessions(tmp_path, engine)
    team.create(build_scenario("lab"), "offline", require_delivery_approval=True)
    review = team.post("lab", "Prepare instructions", run_id="first", options=OFFLINE_POST)["delivery_review"]
    def corrupt(*_args):
        raise ValueError("VERSION_CONFLICT")
    monkeypatch.setattr(engine, "artifact", corrupt)
    with pytest.raises(ValueError, match="VERSION_CONFLICT"):
        team.review_delivery("lab", "first", review["delivery_id"], "approve")
    assert team.status("lab")["delivery_review"]["status"] == "AWAITING_HUMAN"
    engine.runs["first"]["artifacts"]["artifact-7:1"]["scopes"] = ["private:unknown"]
    assert team.status("lab")["delivery_review"]["status"] == "INCOMPLETE"
    with pytest.raises(ValueError, match="matching complete delivery"):
        team.review_delivery("lab", "first", review["delivery_id"], "approve")
    engine.runs["first"]["status"] = engine.runs["first"]["tasks"]["t1"]["status"] = "FAILED"
    with pytest.raises(ValueError, match="requester must approve"):
        team.post("lab", "New assignment", options=OFFLINE_POST)
    assert team.post("lab", "Prepare instructions", run_id="retry", revision_of="first")["status"] == "DONE"


def test_group_export_carries_scoped_receipts_without_file_bytes_or_memory_text(tmp_path):
    engine = InterruptedController()
    store = Sessions(tmp_path, engine)
    scenario = build_scenario("evidence")
    store.create(scenario, "offline")
    store.post("evidence", "Use team records", run_id="first", options=OFFLINE_POST)
    snap = engine.runs["first"]
    ref = snap["artifacts"]["artifact-7:1"]["ref"]
    scope = scenario["scope_id"]
    snap["messages"].append({"message_id":"original-tool-action", "scope_id":scope, "sender":"coder",
                            "content":json.dumps({"kind":"tool","payload":{"tool_name":"files.write",
                                "arguments":{"content":"NOT_GROUP_CONTENT"}}})})
    snap["imported_artifacts"] = [{"source_run_id":"original", "ref":ref}]
    snap["requests"]["reading"] = {"task_id":"t1", "scope_id":scope, "type":"tool", "status":"DONE",
        "request_id":"reading", "payload":{"tool_name":"files.read", "arguments":{"path":"NOT_GROUP_CONTENT"}},
        "result":{"ok":True, "request_id":"reading", "data":{"text":"NOT_GROUP_CONTENT","artifact_ref":ref}}}
    snap["events"] = [
        {"type":"tool_receipt","task_id":"t1","scope_id":scope,"event_id":"receipt","data":{"request_id":"reading"}},
        {"type":"role_step","task_id":"t1","scope_id":scope,"event_id":"step","data":{"retrieved_memory_ids":["m1"]}},
        {"type":"memory_formed","task_id":"t1","scope_id":scope,"event_id":"formation",
         "data":{"memory_id":"m1","lesson":"NOT_GROUP_CONTENT","source_event_id":"actual-answer"}},
        {"type":"role_step","task_id":"private","scope_id":"private:a","event_id":"other",
         "data":{"retrieved_memory_ids":["FOREIGN_MEMORY"]}},
    ]
    exported = store.export("evidence")["runs"][0]
    assert "NOT_GROUP_CONTENT" not in json.dumps(exported)
    assert "FOREIGN_MEMORY" not in json.dumps(exported)
    assert exported["imported_artifacts"] == [{"source_run_id":"original", "ref":ref}]
    assert exported["tool_receipts"][0]["opened_artifact"] == ref
    assert exported["tool_receipts"][0]["event_id"] == "receipt"
    assert exported["memory_events"][0]["memory_ids"] == ["m1"]
    assert exported["memory_events"][1]["source_event_id"] == "actual-answer"


def test_existing_standalone_run_cannot_be_claimed_by_session(tmp_path):
    engine = InterruptedController()
    store = Sessions(tmp_path, engine)
    store.create(build_scenario("separate"), "offline")
    engine.runs["legacy"] = {"run_id":"legacy","status":"READY"}
    with pytest.raises(ValueError, match="already exists"):
        store.post("separate", "Claim foreign state", run_id="legacy", options=OFFLINE_POST)
    assert store.status("separate")["status"] == "CREATED"


def test_legacy_entry_cannot_read_or_answer_waiting_team_run(tmp_path):
    from evo_ma.config import Settings
    from evo_ma.integration.engine import TeamEngine
    from evo_ma.runtime.dispatcher import Dispatcher

    engine = TeamEngine(Settings(tmp_path))
    sessions = Sessions(tmp_path, engine)
    sessions.create(build_scenario("actual-team"), "offline")
    question = {"kind":"ask_human", "payload":{"question_type":"clarification",
                                               "question":"Which controlled label?", "options":[]}}
    pending = sessions.post("actual-team", "Negotiate a label", run_id="assigned",
                            options={"scripts":{"coordinator":[question]}})
    request = pending["pending_requests"][0]["request_id"]
    snapshot = engine.snapshot("assigned")
    legacy = Dispatcher(tmp_path)
    with pytest.raises(ValueError):
        legacy.status("assigned")
    with pytest.raises(ValueError):
        legacy.enqueue_reply("assigned", request, answer="bypass")
    with pytest.raises(ValueError):
        legacy.advance("assigned")
    with pytest.raises(ValueError):
        sessions.reply("actual-team", request, decision="approve", provenance="proxy-rehearsal")
    assert engine.snapshot("assigned") == snapshot
    assert not list((tmp_path / "inbox" / "assigned").glob("*.json"))


@pytest.mark.parametrize("invalid,expected", [
    (None, "--case"),
    ({"model_responses": [{"kind": "submit"}]}, "agent-test"),
    ({"scripts": {"coordinator": []}}, "scripts.coordinator"),
    ({"scripts": {"coordinator": [{"kind": "delegate", "payload": {"target_agent": "coder"}}]}}, "delegated role"),
    ({"scripts": OFFLINE_POST["scripts"], "review": "false"}, "boolean"),
    ({"scripts": OFFLINE_POST["scripts"], "review": True}, "reviewer"),
    ({"scripts": OFFLINE_POST["scripts"], "replies": []}, "Unsupported"),
])
def test_bad_offline_cli_post_leaves_id_available(tmp_path, capsys, invalid, expected):
    from evo_ma.cli import main

    base = ["--data-dir", str(tmp_path / "data"), "team"]
    assert main([*base, "create", "--session", "demo", "--mode", "offline"]) == 0
    capsys.readouterr()
    post = [*base, "post", "--session", "demo", "--run-id", "retryable", "--goal", "Deliver a brief"]
    fixture = tmp_path / "offline.json"
    if invalid is not None:
        fixture.write_text(json.dumps(invalid), encoding="utf-8")
    bad = post if invalid is None else [*post, "--case", str(fixture)]
    assert main(bad) == 2
    assert expected in json.loads(capsys.readouterr().out)["error"]["message"]
    root = tmp_path / "data"
    assert not (root / "runs" / "retryable").exists()
    assert not (root / "sessions" / ".run-claims" / "retryable.json").exists()
    assert json.loads((root / "sessions" / "demo" / "session.json").read_text())["runs"] == []
    fixture.write_text(json.dumps(OFFLINE_POST), encoding="utf-8")
    assert main([*post, "--case", str(fixture)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "DONE"
