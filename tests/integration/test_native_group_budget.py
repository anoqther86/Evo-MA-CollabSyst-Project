"""New groups share their announced budget across tasks; reopening uses stored deadlines."""
import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from evo_ma.cli import main
from evo_ma.config import Settings
from evo_ma.integration.console_events import status_lines
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


PACKET = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"


@pytest.mark.parametrize("override,limit", [([], 780), (["--session-seconds", "120"], 120)])
def test_public_cli_task_timeout_leaves_next_task_time(tmp_path, capsys, monkeypatch, override, limit):
    now = [12345.0]
    monkeypatch.setattr(time, "time", lambda:now[0])
    def cli(command, *args):
        main(["team",command,"--data-dir",str(tmp_path),"--session","budget",*args])
        return json.loads(capsys.readouterr().out)
    case = tmp_path / "case.json"
    case.write_text(json.dumps({"decisions":[{"question":"Which entrance?"}]}))
    fresh = cli("create", "--mode","offline","--roster",str(PACKET),"--task-pack",str(PACKET),*override)
    assert fresh["group_limit_seconds"] == limit and fresh["task_count"] == 2
    first = cli("start", "--case",str(case))
    assert (first["remaining_seconds"], first["group_remaining_seconds"]) == (limit/2, limit)
    if not override:
        display = status_lines(first)[0]
        assert "6:30 task remaining" in display and "13:00 of 13:00 group time remaining" in display
    now[0] += limit/2 + 1
    expired = cli("status")
    assert expired["status"] == "TIMED_OUT" and expired["group_remaining_seconds"] == limit/2 - 1
    assert cli("start","--case",str(case))["ok"] is False
    cli("review-delivery","--run-id",first["run_id"],"--delivery-id",first["partial_id"],
        "--decision","continue-unsigned")
    second = cli("start","--case",str(case))
    assert second["status"] == "WAITING_HUMAN" and second["task_number"] == 2
    assert second["remaining_seconds"] == limit/2 - 1


def test_public_python_api_unknown_task_count_defaults_and_honors_explicit_task_cap(tmp_path):
    scene = build_scenario("desk", roster=PACKET/"01_role_initialization.md")
    teams = Sessions(tmp_path, SimpleNamespace(settings=Settings(tmp_path)))
    fresh = teams.create(scene, "offline")
    assert fresh["group_remaining_seconds"] == 780
    result = teams.post("desk","Draft a notice.", options={"decisions":[{"question":"Which gate?"}],
                                                         "budget":{"timeout_s":25}})
    assert 0 < result["remaining_seconds"] <= 25 < result["group_remaining_seconds"] <= 780
