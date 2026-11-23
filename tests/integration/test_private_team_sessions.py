"""Exercise the session entry, scope-bound history and approved private handoffs."""

import json

import httpx
import pytest

from evo_ma.config import Settings
from evo_ma.integration import engine
from evo_ma.integration.model import TrustedModelClient
from evo_ma.integration.private_chat import ask_private
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def answer(summary, refs=None):
    return {"kind": "submit", "payload": {"result_type": "answer", "summary": summary,
            "artifact_refs": [] if refs is None else refs, "evidence_event_ids": []}}


def tool(name, **arguments):
    return {"kind": "tool", "payload": {"tool_name": name, "arguments": arguments}}


def test_private_recipient_cannot_be_replaced_by_supplied_report_author_or_group_chat(tmp_path):
    sessions = Sessions(tmp_path, engine.TeamEngine(Settings(data_dir=tmp_path)))
    sessions.create(build_scenario("private-desk"), "offline", private_agent="coder", source_mode="local_only")
    for target, reader in (({"author": "researcher"}, "researcher"),
                           ({"report": {"name": "draft.md", "text": "Private note"}}, "reviewer")):
        options = {**target, "scripts": {reader: [answer("Unexpected recipient")]}}
        with pytest.raises(ValueError, match="approved delegation"):
            sessions.post("private-desk", "Read this private assignment", run_id="unused", options=options)
    with pytest.raises(ValueError, match="private session"):
        ask_private(sessions, "private-desk", "reviewer", "thread", "Read session status.", include_status=True)
    assert sessions.export("private-desk")["runs"] == []


def test_live_private_recipient_and_history_stay_bound_after_restart(tmp_path, monkeypatch):
    prompts = []
    def respond(request):
        messages = json.loads(request.content)["messages"]
        visible = {}
        for message in messages:
            if message["role"] == "user" and message["content"].startswith("{"):
                visible.update(json.loads(message["content"]))
        prompts.append(visible)
        binding = visible.get("current_control", {}).get("task_binding", visible["task"])
        reply = {**answer("Received."), "task_id": binding["task_id"], "resume_state": {}}
        return httpx.Response(200, json={"model": "synthetic", "choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps(reply)}}]})

    def local_client(settings, ledger):
        return TrustedModelClient(settings, tmp_path / "usage.json", transport=httpx.MockTransport(respond))
    monkeypatch.setattr(engine, "TrustedModelClient", local_client)
    settings = Settings(data_dir=tmp_path, provider="hkgai", model="synthetic",
                        base_url="https://api1.hkgai.net", api_key="synthetic-test-key")
    sessions = Sessions(tmp_path, engine.TeamEngine(settings))
    sessions.create(build_scenario("private-a"), "live", private_agent="researcher")
    assert sessions.post("private-a", "Private label plum.", run_id="private-one")["status"] == "DONE"
    sessions = Sessions(tmp_path, engine.TeamEngine(settings))
    assert sessions.post("private-a", "What label did I give you?", run_id="private-two")["status"] == "DONE"
    sessions.create(build_scenario("private-b"), "live", private_agent="researcher")
    assert sessions.post("private-b", "Read this separate note.")["status"] == "DONE"
    sessions.create(build_scenario("group-c"), "live")
    assert sessions.post("group-c", "Read this group note.")["status"] == "DONE"
    assert [p["task"]["assigned_agent"] for p in prompts] == ["researcher", "researcher", "researcher", "coordinator"]
    assert prompts[0]["current_control"]["context"]["scenario"]["participants"] == ["human", "researcher"]
    assert all(("instructions" in a) == (a["slot"] == "researcher") for a in prompts[0]["current_control"]["context"]["scenario"]["actors"])
    assert "Private label plum." in json.dumps(prompts[1])
    assert "Private label plum." not in json.dumps(prompts[2:])
    assert "Private label plum." not in json.dumps(sessions.export("group-c"))


def test_human_approval_binds_only_delegated_inputs_and_returns_checked_file(tmp_path):
    sessions = Sessions(tmp_path, engine.TeamEngine(Settings(data_dir=tmp_path)))
    sessions.create(build_scenario("notes"), "offline", private_agent="coordinator")
    delegation = {"kind": "delegate", "payload": {"target_agent": "coder", "goal": "Read the shared note.",
                  "input_refs": "$OBSERVATION_ARTIFACTS", "acceptance": ["Return a receipt."], "reason": "Verify the note."}}
    options = {"scripts": {
        "coordinator": [tool("files.write", path="input.txt", content="Approved input"), tool("artifacts.export", paths=["input.txt"]),
                  delegation, answer("The receipt is attached.", "$OBSERVATION_ARTIFACTS")],
        "coder": [tool("files.read", artifact_ref="$FIRST_INPUT"), {"kind": "ask_human", "payload": {
            "question_type": "clarification", "question": "Which receipt label?", "options": []}},
            tool("files.write", path="receipt.txt", content="Shared receipt"), tool("artifacts.export", paths=["receipt.txt"]),
            answer("Checked note.", "$OBSERVATION_ARTIFACTS")],
    }}
    with pytest.raises(ValueError, match="approved delegation"):
        sessions.post("notes", "Private review.", options={**options, "review": True, "scripts": {
            **options["scripts"], "reviewer": [answer("This should not run.")]}})
    waiting = sessions.post("notes", "Private reminder pepper.", run_id="receipt", options=options)
    approval, = waiting["pending_requests"]
    assert waiting["status"] == "WAITING_HUMAN" and len(waiting["tasks"]) == 1
    assert approval["prepared_action"]["recipient"] == "coder"
    assert "Private reminder pepper." not in json.dumps(approval["prepared_action"])
    sessions.reply("notes", approval["request_id"], decision="approve", action_hash=approval["prepared_action"]["action_hash"])
    question, = sessions.resume("notes")["pending_requests"]
    assert question["scope_id"].startswith("share:") and question["actor_id"] == "builder"
    sessions.reply("notes", question["request_id"], answer="Internal receipt label.")
    result = sessions.resume("notes")
    assert result["status"] == "DONE"
    snapshot = sessions.engine.snapshot("receipt")
    child, = [t for t in snapshot["tasks"].values() if t["input"]["assigned_agent"] == "coder"]
    assert child["status"] == "DONE"
    child_scope = child["input"]["scope_id"]
    assert all("Private reminder pepper." not in m["content"] for m in snapshot["messages"] if m["scope_id"] == child_scope)
    assert "Internal receipt label." not in json.dumps(sessions.export("notes"))
    reads = [r["result"] for r in snapshot["requests"].values() if r["type"] == "tool" and r["payload"]["tool_name"] == "files.read"]
    assert len(reads) == 1 and reads[0]["ok"] and "Approved input" in json.dumps(reads[0]["data"])
    versions = [item["ref"] for item in result["artifacts"]]
    files = [sessions.artifact("notes", r["artifact_id"], r["version"])["files"] for r in versions]
    assert {"receipt.txt": "Shared receipt"} in files
    sessions.create(build_scenario("elsewhere"), "offline")
    with pytest.raises(ValueError, match="no completed delivery"):
        sessions.artifact("elsewhere", versions[0]["artifact_id"], versions[0]["version"])


def test_repeated_local_request_ids_do_not_reuse_share_scopes(tmp_path):
    sessions = Sessions(tmp_path, engine.TeamEngine(Settings(data_dir=tmp_path)))
    sessions.create(build_scenario("one"), "offline", private_agent="coder")
    sessions.create(build_scenario("two"), "offline", private_agent="coder")
    delegation = {"kind": "delegate", "payload": {"target_agent": "researcher", "goal": "Check the label.",
                  "input_refs": [], "acceptance": [], "reason": "Get a second reading."}}
    options = {"scripts": {"coder": [delegation, answer("Recorded the outcome.")], "researcher": [answer("Label checked.")]}}
    ids, scopes = [], []
    for name in ("one", "two"):
        request, = sessions.post(name, "Review the archived label.", run_id=name, options=options)["pending_requests"]
        ids.append(request["request_id"])
        sessions.reply(name, request["request_id"], decision="approve", action_hash=request["prepared_action"]["action_hash"])
        assert sessions.resume(name)["status"] == "DONE"
        share, = [s for s in sessions.engine.snapshot(name)["scopes"] if s.startswith("share:")]
        scopes.append(share)
    assert ids[0] == ids[1] and scopes[0] != scopes[1]
    sessions.create(build_scenario("denied"), "offline", private_agent="coder")
    request, = sessions.post("denied", "Review a private note.", options=options)["pending_requests"]
    sessions.reply("denied", request["request_id"], decision="deny")
    finished = sessions.resume("denied")
    assert finished["status"] == "DONE" and len(finished["tasks"]) == 1
    assert not any(s.startswith("share:") for s in sessions.engine.snapshot(finished["run_id"])["scopes"])
