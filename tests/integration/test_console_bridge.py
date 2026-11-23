import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from evo_ma.integration.console_bridge import ConsoleBridge, ConsoleError, discover_scenarios, validate_material


def test_locate_folder_task_and_multiple_scenarios_in_a_pasted_zip(tmp_path):
    packet = tmp_path / "the teacher's ZIP.zip"
    with ZipFile(packet, "w") as archive:
        for folder in ("News team", "Software team", "__MACOSX"):
            archive.writestr(f"{folder}/01_role_initialization.md", "Roles")
            archive.writestr(f"{folder}/02_task_1.md", "A task")
    choices = discover_scenarios(f'"{packet}"', tmp_path / "imports")
    assert [d.name for d in choices] == ["News team", "Software team"]
    scene = choices[0]
    for path in (scene, scene/"01_role_initialization.md", scene/"02_task_1.md"):
        assert discover_scenarios(path, tmp_path/"unused") == [scene]
    assert discover_scenarios(scene.parent, tmp_path/"unused") == choices
    assert validate_material(scene/"02_task_1.md").name == "02_task_1.md"


@pytest.mark.parametrize("filename", ["../outside.md", "C:/outside.txt", "scene/CON.txt", "kit/file:stream"])
def test_zip_is_validated_before_any_file_is_installed(tmp_path, filename):
    packet = tmp_path/"course.zip"
    with ZipFile(packet, "w") as archive:
        archive.writestr("good/01_role_initialization.md", "Keep")
        archive.writestr(filename, "Unexpected")
    with pytest.raises(ConsoleError, match="invalid file path"):
        discover_scenarios(packet, tmp_path/"imports")
    assert not (tmp_path/"imports").exists()


def test_rejected_and_timed_out_are_readable_results_and_raw_diagnostics_stay_private(tmp_path, monkeypatch):
    recorded = []
    def execute(argv, **kwargs):
        recorded.append(argv)
        return SimpleNamespace(returncode=1, stdout=b'{"status":"TIMED_OUT","staged_files":["draft"]}',
                               stderr=b"PRIVATE DIAGNOSTIC")
    monkeypatch.setattr("subprocess.run", execute)
    result = ConsoleBridge(tmp_path).call("status", "group-A")
    assert result["staged_files"] == ["draft"] and recorded[0][-2:] == ["status","group-A"]
    def error(*args, **kwargs):
        reason = {"ok":False,"error":{"message":"Choose a teacher actor ID: cedar, reader"}}
        return SimpleNamespace(returncode=2, stdout=json.dumps(reason).encode(), stderr=b"PRIVATE DIAGNOSTIC")
    monkeypatch.setattr("subprocess.run", error)
    with pytest.raises(ConsoleError, match="cedar, reader") as e:
        ConsoleBridge(tmp_path).call("create", "group-A", tmp_path / "a b")
    assert "DIAGNOSTIC" not in str(e.value)


@pytest.mark.parametrize("option",["--message","--answer","--goal","--explain","--feedback","--work-change"])
def test_console_text_is_a_transient_file_and_not_an_argv_value(tmp_path, monkeypatch, option):
    body = '--Please explain "choice A"\n(Lü, 李) $5, OK?'
    files = []
    def execute(argv, **kwargs):
        assert body not in argv and option not in argv
        file = Path(argv[argv.index(option+"-file")+1])
        files.append(file)
        assert file.read_bytes().decode() == body
        return SimpleNamespace(returncode=0, stdout=b'{"answer":"OK."}', stderr=b"irrelevant startup output")
    monkeypatch.setattr("subprocess.run", execute)
    assert ConsoleBridge(tmp_path).call("private", "group-A", "--agent", "reader", option, body)["answer"] == "OK."
    assert not files[0].exists()
