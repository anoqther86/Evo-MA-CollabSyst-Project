import importlib.util
from pathlib import Path

import pytest


MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "run_mid_test.py"
SPEC = importlib.util.spec_from_file_location("run_mid_test", MODULE_PATH)
MID = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MID)


def test_parse_four_roles_and_task(tmp_path):
    roles = "\n".join(f"## Role {i} (r{i})\n\n```text\nprompt {i}\n```" for i in range(4))
    role_path, task_path = tmp_path / "roles.md", tmp_path / "task.md"
    role_path.write_text(roles, encoding="utf-8")
    task_path.write_text("# Task\n```text\nDo the work.\n```", encoding="utf-8")
    assert [item["id"] for item in MID.parse_roles(role_path)] == ["r0", "r1", "r2", "r3"]
    assert MID.parse_task(task_path) == "Do the work."


def test_generated_artifact_path_cannot_escape(tmp_path):
    assert MID.safe_artifact_path(tmp_path, "slides/index.html") == (tmp_path / "slides/index.html").resolve()
    for unsafe in ("../secret", "/absolute", "..\\secret"):
        with pytest.raises(ValueError):
            MID.safe_artifact_path(tmp_path, unsafe)


def test_trusted_slide_renderer_has_navigation_and_sources():
    output = MID.render_slides([{"title": "Outlook", "bullets": ["AI demand", "Risk"]}],
                               [{"title": "WSTS", "url": "https://example.test", "fact": "forecast"}])
    assert "class='slide active'" in output and "function move" in output
    assert "https://example.test" in output and "personalized investment advice" in output
