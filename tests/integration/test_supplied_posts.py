import json

import pytest

from evo_ma.integration.case_options import validate_options
from evo_ma.integration.session_cli import _read_attachment
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def test_attachment_preserves_utf8_digest_input(tmp_path):
    original = "收件\r\n状态：已到。\r\n"
    path = tmp_path / "notes.txt"
    path.write_bytes(original.encode())
    assert _read_attachment(path) == original


@pytest.mark.parametrize("name", ["../x", "x/y", "x\\y", ".env", "manifest.json", "notes:stream"])
def test_invalid_material_names_rejected(name):
    with pytest.raises(ValueError, match="filename"):
        validate_options("live", {"materials": {name: "source"}}, "local_only")


def test_source_policy_survives_reopen_and_rejects_override(tmp_path):
    store = Sessions(tmp_path, None)
    store.create(build_scenario("desk"), "live", source_mode="local_only")
    assert Sessions(tmp_path, None).export("desk")["source_mode"] == "local_only"
    with pytest.raises(ValueError, match="Unsupported"):
        store.post("desk", "Read this.", run_id="can-retry", options={"source_mode": "web"})
    with pytest.raises(ValueError, match="specialist Researcher"):
        store.post("desk", "Read this.", run_id="can-retry", options={"author": "researcher"})
    with pytest.raises(ValueError, match="completed in this team"):
        store.post("desk", "Read this.", run_id="can-retry",
                   options={"report": {"name": "draft.md", "text": "Draft"}, "source_run_id": "other-team"})
    assert store.export("desk")["runs"] == []


def test_preexisting_team_uses_original_policy(tmp_path):
    store = Sessions(tmp_path, None)
    store.create(build_scenario("old"), "live")
    path = tmp_path / "sessions" / "old" / "session.json"
    state = json.loads(path.read_text())
    del state["source_mode"]
    path.write_text(json.dumps(state))
    assert store.status("old")["source_mode"] == "web"
    with pytest.raises(ValueError, match="local_only"):
        store.post("old", "Read this.", options={"materials": {"note.md": "One note"}})
