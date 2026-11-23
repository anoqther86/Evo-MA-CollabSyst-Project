"""Explicitly exported work can be retrieved before the author finishes the order."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.cli import main
from evo_ma.config import Settings
from evo_ma.integration.session import Sessions
from evo_ma.runtime.store import atomic_json


@pytest.mark.parametrize("legacy", [False, True], ids=["event", "old-observation"])
def test_exported_draft_is_retrievable_across_replan_but_unsubmitted_work_cannot_be_signed(
        tmp_path, capsys, legacy):
    data = tmp_path / "data"
    group = "exhibits"
    def cli(command, *args, expected=0):
        code = main(["team", command, "--session", group, "--data-dir", str(data), *map(str,args)])
        result = json.loads(capsys.readouterr().out)
        assert code == expected, result
        return result

    pack = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    cli("create", "--roster", pack / "01_role_initialization.md", "--task-pack", pack, "--mode", "offline")
    plan = {"deliverables":["caption.md"], "orders":[
        {"id":"prepare","actor_id":"quill","capability":"produce","goal":"Write exhibit captions.",
         "outputs":["caption.md","notes.md"], "depends_on":[], "acceptance":["Cite the exhibit number."],
         "tools":["files.read","files.write","artifacts.export"]},
        {"id":"check","actor_id":"reed","capability":"review","goal":"Review and validate the caption.",
         "outputs":[], "depends_on":["prepare"],"acceptance":["Verify the exhibit number."],"tools":["files.read"]}]}
    body = "Draft caption for exhibit 7."
    private = "Private workspace notes."
    script = tmp_path / "case.json"
    script.write_text(json.dumps({"decisions":[plan,
        {"kind":"tool","tool":"files.write","arguments":{"path":"notes.md","text":private}},
        {"kind":"tool","tool":"files.write","arguments":{"path":"caption.md","text":body}},
        {"kind":"tool","tool":"artifacts.export","arguments":{"path":"caption.md"}}]}))
    stopped = cli("start", "--case", script, expected=1)
    assert stopped["status"] == "BLOCKED" and "exhausted" in stopped["error"]
    ref, = stopped["exported_files"]
    assert ref["name"] == "caption.md" and not stopped["staged_files"]
    snapshot = data / "sessions" / group / "session.json"
    if legacy:
        saved = json.loads(snapshot.read_bytes())
        events = saved["runs"][0]["events"]
        events[:] = [event for event in events if event["event"] != "workspace_file_exported"]
        atomic_json(snapshot, saved)

    sessions = Sessions(data, SimpleNamespace(settings=Settings(data)))
    def assert_inventory():
        shown = cli("status", expected=1)
        assert shown["exported_files"] == [ref]
        assert not shown["staged_files"] and "human_override_offer" not in shown
        assert private not in json.dumps(shown)
        downloaded = cli("artifact","--artifact-id",ref["artifact_id"],"--version",ref["version"])
        assert downloaded == {"ref":ref, "files":{"caption.md":body}}
        assert sessions.artifact(group, ref["artifact_id"], ref["version"])["files"] == downloaded["files"]
        with pytest.raises(ValueError):
            sessions.review_delivery(group, shown["run_id"], shown["partial_id"], "accept-current")
    assert_inventory()
    cli("update", "--run-id", stopped["run_id"], "--message", "Design a second exhibit label.")
    replanned = cli("resume", expected=1)
    assert replanned["orders"] == [] and replanned["status"] == "BLOCKED"
    assert_inventory()
