"""Private roster conversations remain available while another CLI owns the group writer."""
from functools import partial
import json
import multiprocessing
from pathlib import Path
import shlex
import subprocess
import sys

import httpx
import pytest

from evo_ma.cli import main
from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.model import TrustedModelClient
from evo_ma.integration.private_chat import ask_private
from evo_ma.integration.scenarios import build_archived_scenario
from evo_ma.integration.session import Sessions
from evo_ma.integration.team import TeamBackend


ROSTER = Path(__file__).resolve().parents[2] / "fixtures/dev/team_four_release/01_role_initialization.md"


def group_client(data, case, entered, resume):
    original_step = TeamBackend.run_role

    def paused_step(self, request):
        entered.set()
        assert resume.wait(35), "Timed out waiting for the independent private client."
        return original_step(self, request)

    TeamBackend.run_role = paused_step
    code = main(["--data-dir", str(data), "team", "post", "--session", "museum", "--run-id", "alpha",
                 "--goal", "GROUP-ONLY assignment", "--case", str(case)])
    raise SystemExit(code)


def test_private_cli_answers_while_real_group_command_owns_writer(tmp_path):
    data = tmp_path / "data"
    engine = TeamEngine(Settings(data_dir=data))
    sessions = Sessions(data, engine)
    sessions.create(build_archived_scenario("museum", "software", roster=ROSTER), "offline")
    case = tmp_path / "offline.json"
    case.write_text(json.dumps({"scripts": {"coordinator": [{"kind": "submit", "payload": {
        "result_type": "answer", "summary": "The group completed its unrelated rehearsal.",
        "artifact_refs": [], "evidence_event_ids": []}}]}}))
    ctx = multiprocessing.get_context("fork")
    entered, resume = ctx.Event(), ctx.Event()
    group = ctx.Process(target=group_client, args=(data, case, entered, resume))
    group.start()
    try:
        assert entered.wait(15)
        state_file = data / "runs/alpha/state.json"
        before = state_file.read_bytes()
        assert json.loads(before)["tasks"][json.loads(before)["root_task_id"]]["status"] == "RUNNING"
        result = subprocess.run([sys.executable, "-m", "evo_ma", "--data-dir", str(data), "team", "private",
                                 "--session", "museum", "--agent", "lead", "--thread", "unrelated",
                                 "--message", "PRIVATE-ONLY question", "--include-status"],
                                check=True, capture_output=True, text=True, timeout=15)
        private = json.loads(result.stdout)
        assert private["status"] == "ANSWERED" and private["provider"] == "mock" and private["turn"] == 1
        assert private["slot"] == "coordinator" and private["actor_id"] == "lead"
        assert private["usage"]["calls"] == 0
        info = private["included_status"]
        assert info["run_id"] == "alpha" and len(info["assignments"]) == 1
        assert info["assignments"][0]["status"] == "RUNNING" and "GROUP-ONLY" not in json.dumps(info)
        assert group.is_alive() and state_file.read_bytes() == before
    finally:
        resume.set()
        group.join(15)
        if group.is_alive():
            group.terminate()
            group.join()
    assert group.exitcode == 0
    export = sessions.export("museum")
    assert export["runs"][0]["status"] == "DONE" and "GROUP-ONLY" in json.dumps(export)
    assert "PRIVATE-ONLY" not in json.dumps(export) and "PRIVATE-ONLY" not in state_file.read_text()
    assert len(list((data / "runs").iterdir())) == 1


def test_archived_fixed_session_provider_receives_only_selected_private_history_and_roster(tmp_path, monkeypatch):
    import evo_ma.integration.engine as integration_engine

    captured = []
    from time import time
    received_at = []
    def mock_http(request):
        received_at.append(time())
        assert request.url.host == "api1.hkgai.net"
        body = json.loads(request.content)
        captured.append(json.dumps(body["messages"], ensure_ascii=False))
        return httpx.Response(200, json={"model": "course-test", "choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps({"answer": "Local provider reply."})}}],
            "usage": {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7}})
    monkeypatch.setattr(integration_engine, "TrustedModelClient", partial(TrustedModelClient, transport=httpx.MockTransport(mock_http)))
    launcher = tmp_path / "fixture-role-worker"
    # Run this checkout's archived worker even in a source-only test environment.
    source = Path(__file__).resolve().parents[2] / "src"
    worker = f"import runpy, sys; sys.path.insert(0, {str(source)!r}); runpy.run_module('evo_ma.role_worker', run_name='__main__')"
    launcher.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, "-I", "-c", worker]) + ' --team-role "$1"\n')
    launcher.chmod(0o700)
    settings = Settings(data_dir=tmp_path, mode="real", api_key="fixture-only", model="course-test",
                        provider="hkgai", base_url="https://api1.hkgai.net", team_role_launcher=launcher)
    engine = TeamEngine(settings)
    engine.ledger = tmp_path / "mock-http-ledger.json"
    groups = Sessions(tmp_path, engine)
    for name in ("museum", "second-team"):
        archived = {"version":1, "scenario":build_archived_scenario(name, "software", roster=ROSTER),
                    "mode":"live", "source_mode":"web", "created_at":"2026-01-01T00:00:00Z", "runs":[]}
        state_path = groups._path(name)
        state_path.parent.mkdir(parents=True)
        state_path.write_text(json.dumps(archived), encoding="utf-8")
    first = ask_private(groups, "museum", "release", "A", "CANARY-PRIVATE-A")
    other = ask_private(groups, "museum", "qa", "A", "Question for QA")
    parallel = ask_private(groups, "museum", "release", "B", "Question in another discussion")
    second = ask_private(groups, "second-team", "release", "A", "Question to the other team")
    followup = ask_private(groups, "museum", "researcher", "A", "Recall the previous point")
    assert len({a["scope_id"] for a in (first, other, parallel, second)}) == 4
    assert all(a["turn"] == 1 and a["included_status"] is None for a in (first, other, parallel, second))
    assert followup["scope_id"] == first["scope_id"] and followup["turn"] == 2
    assert followup["provider"] == "hkgai" and followup["model"] == "course-test"
    assert first["implementation"] == "TeamResearcher" and other["implementation"] == "TeamReviewer"
    assert followup["usage"]["calls"] == 1
    for turn, received in zip((first, other, parallel, second, followup), received_at, strict=True):
        assert turn["started_at_epoch"] <= received <= turn["finished_at_epoch"]
        stored = tmp_path / "private-conversations" / turn["scope_id"].rsplit(":", 1)[1] / "conversation.json"
        row = json.loads(stored.read_bytes())["turns"][turn["turn"] - 1]
        assert (row["started_at_epoch"], row["finished_at_epoch"]) == (
            turn["started_at_epoch"], turn["finished_at_epoch"])
    assert "Release Analyst" in captured[0] and "QA Engineer" in captured[1]
    assert "CANARY-PRIVATE-A" in captured[0] and "CANARY-PRIVATE-A" in captured[4]
    assert all("CANARY-PRIVATE-A" not in msg for msg in captured[1:4])
    assert "Local provider reply." in captured[4]
    assert "Question for QA" not in captured[4] and "authenticated_public_status" not in captured[4]
    assert all("CANARY-PRIVATE-A" not in json.dumps(groups.export(name)) for name in ("museum", "second-team"))
    with pytest.raises(ValueError, match="Choose one actor"):
        ask_private(groups, "museum", "operator", "A", "Invalid recipient")
    with pytest.raises(ValueError, match="identifier"):
        ask_private(groups, "museum", "qa", "../path", "Invalid thread")
