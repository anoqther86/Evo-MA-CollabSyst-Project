import json
from pathlib import Path

import pytest

from evo_ma.cli import main
from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam
from evo_ma.integration.roster_identity import read_roster, recognize_roster
from evo_ma.integration.task_sources import effective_source_mode


@pytest.mark.parametrize(("goal", "mode"), [
    ("Prepare a bibliography. Do not use web search.", "local_only"),
    ("Use only the provided sources. Compute the optimal route.", "local_only"),
    ("For the team: Web browsing is forbidden.", "local_only"),
    ("No web search required. Solve the equation.", "web"),
    ("This app must work offline. The report will not involve web search.", "web"),
    ("If a user requests no internet access, explain what the app does.", "web"),
    ("Do not use web frameworks. Implement a booking application.", "web"),
])
def test_explicit_task_prohibition_and_product_requirements_are_distinct(goal, mode):
    assert effective_source_mode("web", {"goal":goal}) == mode
    assert effective_source_mode("local_only", {"goal":goal}) == "local_only"


def test_queued_task_cli_flag_disables_grants_for_just_that_task(tmp_path, capsys):
    folder = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    team = NativeTeam(Settings(tmp_path), "per-task")
    roster = recognize_roster(read_roster(folder))
    team.create(roster, ["Check opening hours.", "Check the museum address."], 2, 600, "offline", "web", 2, 2)
    case = tmp_path / "case.json"
    case.write_text(json.dumps({"decisions":[{"question":"Which branch?"}]}))
    def invoke(cmd, *args):
        assert main(["team", cmd, "--data-dir", str(tmp_path), "--session", "per-task", *args]) == 0
        return json.loads(capsys.readouterr().out)
    first = invoke("start","--case",str(case),"--no-web-search")
    assert first["source_mode"] == "web" and first["task_source_mode"] == "local_only"
    invoke("review-delivery","--run-id",first["run_id"],"--delivery-id",first["partial_id"],
           "--decision","continue-unsigned")
    second = invoke("start","--case",str(case))
    assert second["task_source_mode"] == "web"
    assert [r["task_source_mode"] for r in invoke("export")["runs"]] == ["local_only", "web"]


def test_task_prohibition_blocks_search_on_already_issued_order(tmp_path, monkeypatch):
    folder = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    team = NativeTeam(Settings(tmp_path), "fixed-order")
    team.create(recognize_roster(read_roster(folder)), [], 1, 600, "offline", "web", 3, 3)
    producer = {"id":"draft", "actor_id":"quill", "capability":"produce", "goal":"Draft the index.",
                "tools":["files.write","artifacts.export","search.query","search.fetch"],
                "outputs":["index.txt"],"depends_on":[],"acceptance":["Pages listed."]}
    reviewer = {"id":"check","actor_id":"reed","capability":"review","goal":"Verify the index.",
                "tools":["files.read"],"outputs":[],"depends_on":["draft"],"acceptance":["Pages correct."]}
    plan = {"orders":[producer,reviewer],"deliverables":["index.txt"]}
    result = team.start(goal="Draft the index.",script=[plan,{"kind":"ask","question":"Any extra constraints?"},
                 {"kind":"tool","tool":"search.fetch","arguments":{"url":"https://example.org"}}])
    assert result["status"] == "WAITING_HUMAN"
    team.reply(result["question"]["request_id"],answer="Do not use the internet.")
    monkeypatch.setattr(team._space.search, "execute_scoped", lambda _:pytest.fail("Unexpected public network request"))
    resumed = team.resume()
    assert resumed["task_source_mode"] == "local_only" and resumed["status"] == "BLOCKED"
    assert not any(e.get("action") == "tool" for e in resumed["events"])
