import json
from pathlib import Path
import subprocess
import sys

import pytest

from evo_ma.integration.native_io import MAX_BYTES, WorkspaceFileMissing, operate
from evo_ma.integration.native_space import NativeSpace


@pytest.mark.parametrize("tool", ["files.read", "artifacts.export"])
def test_unavailable_private_draft_identifies_only_acting_member_tool_and_name(tmp_path, tool):
    actors = ["reporter", "editor", "checker", "chief"]
    space = NativeSpace(tmp_path, "private-test", actors, offline=True)
    name = "drafts/investigation.md"
    space.publish("editor", name, "Private editor text", grants=["files.write","artifacts.export"])
    with pytest.raises(WorkspaceFileMissing) as raised:
        space.execute("reporter", tool, {"path":name}, grants=[tool])
    message = str(raised.value)
    assert all(item in message for item in ("reporter", tool, name))
    assert "editor" not in message and str(tmp_path) not in message


def test_invalid_nodes_and_oversized_files_are_not_reported_as_missing(tmp_path):
    (tmp_path / "directory").mkdir()
    (tmp_path / "large").write_bytes(b"x" * (MAX_BYTES + 1))
    for path, reason in (("directory","regular file"), ("large","128 KiB"), ("../outside","assigned workspace")):
        with pytest.raises(ValueError, match=reason) as raised:
            operate(tmp_path.resolve(), {"op":"read","name":path})
        assert not isinstance(raised.value, WorkspaceFileMissing)


def test_worker_round_trip_preserves_missing_file_error(tmp_path, monkeypatch):
    # Exercise the worker's actual stdout protocol with its own separate Python process.
    packet = {"op":"read", "name":"missing-in-worker-03318fbb/field notes.txt"}
    worker = "from evo_ma.integration.native_io import Path, main, sys; sys.exit(main(Path(sys.argv[1])))"
    response = subprocess.run(
        [sys.executable, "-c", worker, str(tmp_path)], input=json.dumps(packet).encode(),
        cwd=Path(__file__).resolve().parents[2], capture_output=True, check=False,
    )
    assert response.returncode == 2 and json.loads(response.stdout)["code"] == "workspace_file_missing"
    space = NativeSpace(tmp_path, "worker-test", ["a","b","c","d"], offline=True)
    space.worker = tmp_path / "native-tools"
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: response)
    with pytest.raises(WorkspaceFileMissing, match="a used artifacts.export") as raised:
        space.execute("a", "artifacts.export", {"path":packet["name"]}, grants=["artifacts.export"])
    assert packet["name"] in str(raised.value)
