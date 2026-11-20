"""Coder feedback supplements public tests without replacing the original suite."""
from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

from test_application_repair_runner import setup, action, rejected_action
import evaluate_role_b_v4_application_repair as ev


def supplemented(setup, *, amended=False):
    root, research, source = setup
    response, regression = root / "coder.md", root / "additional.py"
    response.write_text("I checked the boundary arithmetic; verify this claim against the code and tests.", encoding="utf-8")
    regression.write_text("import unittest\nimport solution\n\nclass Boundary(unittest.TestCase):\n    def test_boundary(self):\n        self.assertEqual(solution.parse_config('{}'), {})\n", encoding="utf-8")
    return ev.ApplicationRun(ev.cases()["app-json-config"], root / "role", source=source, research=research,
        coder_response=response, regression_suite=regression,
        amendment=ev.amendments()["json-root-list-update"] if amended else None, inject_after=1 if amended else None)


def test_coder_context_and_exact_test_read_are_fallible_supplements_not_task_inputs(setup):
    run = supplemented(setup)
    assert len(run.task["inputs"]) == 1 and run.task["inputs"][0] == run.ref
    coder = next(m for m in run.context["messages"] if m["sender"] == "coder")
    assert "fallible" in coder["content"] and "boundary arithmetic" in coder["content"]
    read = run.context["observations"][-1]
    data = read["payload"]["data"]
    assert data["tool_name"] == "files.read" and data["path"] == "regression_suite.py"
    assert data["sha256"] == ev.old.digest(run.active_regression().read_bytes())
    assert data["text"].encode() == run.active_regression().read_bytes()
    assert data["controller_authorized_supplement"] is True and "artifact_ref" not in data
    assert read["evidence_event_ids"] == ["supplementary-regression-read-event"]


def test_gateway_uses_original_plus_regression_and_binds_all_hashes(setup, monkeypatch):
    run = supplemented(setup)
    run.steps = 1
    def tests(source, suite, output, *, regression_suite):
        assert suite == ev.DATASET / "public/test_json_public.py"
        assert regression_suite == run.active_regression()
        return {"tool_name": "code.test", "passed": True, "exit_code": 0, "tests_run": 5,
            "source_sha256": ev.old.digest(source.read_bytes()), "suite_sha256": ev.old.digest(suite.read_bytes()),
            "regression_suite_sha256": ev.old.digest(regression_suite.read_bytes()),
            "test_suite_hashes": {"test_suite": ev.old.digest(suite.read_bytes()),
                                  "regression_suite": ev.old.digest(regression_suite.read_bytes())}}
    monkeypatch.setattr(ev, "run_tests", tests)
    run.tools(action("code.test", {"artifact_ref": run.ref, "suite": "public"}))
    receipt = run.context["observations"][-1]["payload"]["data"]
    assert receipt["tests_run"] == 5 and receipt["checked_artifacts"] == [run.ref]
    assert receipt["requirements_fingerprint"] == run.fingerprint()
    assert receipt["regression_suite_sha256"] == run.supplementary_inputs["regression_suite"]["sha256"]


def test_supplementary_test_command_is_fixed_isolated_and_strips_credentials(setup, monkeypatch):
    run = supplemented(setup)
    seen = []
    def capture(command, env, **kwargs):
        seen.append((command, env, kwargs))
        return {"ok": True, "exit_code": 0, "stdout": "", "stderr": "Ran 5 tests in 0.01s\nOK\n",
            "elapsed_seconds": .01, "truncated": False}
    monkeypatch.setattr(ev, "capture_bounded", capture)
    monkeypatch.setenv("MY_ACCESS_TOKEN", "synthetic-secret")
    suite = ev.DATASET / "public/test_json_public.py"
    data = ev.run_tests(run.snapshot, suite, setup[0] / "run-tests", regression_suite=run.active_regression())
    command, env, options = seen[0]
    assert command[-7:] == ["python", "-B", "-m", "unittest", "-v", "test_suite", "regression_suite"]
    assert str(run.active_regression()) + ":/app/regression_suite.py:ro" in command
    assert str(suite.resolve()) + ":/app/test_suite.py:ro" in command
    assert command[command.index("--network") + 1] == "none" and options["timeout"] == 30
    assert "synthetic-secret" not in json.dumps(seen)
    assert data["tests_run"] == 5 and data["passed"] is True
    assert data["test_suite_hashes"] == {"test_suite": ev.old.digest(suite.read_bytes()),
        "regression_suite": ev.old.digest(run.active_regression().read_bytes())}


@pytest.mark.parametrize("kind", ["coder_response", "regression_suite"])
def test_supplementary_inputs_outside_fixed_root_or_oversize_are_rejected(setup, kind):
    root, research, source = setup
    outside = root.parent / "outside.py"
    outside.write_text("print('outside')")
    with pytest.raises(ValueError):
        ev.ApplicationRun(ev.cases()["app-json-config"], root / "bad-outside", source=source, research=research, **{kind: outside})
    huge = root / "huge.py"
    huge.write_text("x" * (ev.old.MAX_FILE + 1))
    with pytest.raises(ValueError):
        ev.ApplicationRun(ev.cases()["app-json-config"], root / "bad-size", source=source, research=research, **{kind: huge})


@pytest.mark.skipif(sys.platform == "win32", reason="Linux fixed input symlink boundary")
def test_regression_symlink_rejected_before_execution(setup, monkeypatch):
    run = supplemented(setup)
    alias = setup[0] / "alias.py"
    alias.symlink_to(run.active_regression())
    monkeypatch.setattr(ev, "capture_bounded", lambda *a, **k: pytest.fail("Symlink must not execute"))
    with pytest.raises(ValueError):
        ev.run_tests(run.snapshot, ev.DATASET / "public/test_json_public.py", setup[0] / "bad-test", regression_suite=alias)


def test_model_cannot_select_or_replace_supplementary_test_path(setup, monkeypatch):
    run = supplemented(setup)
    monkeypatch.setattr(ev, "run_tests", lambda *a, **k: pytest.fail("Untrusted test path must not execute"))
    with pytest.raises(ValueError):
        run.tools(action("code.test", {"suite": "public", "regression_suite": "anything.py"}))


def test_changed_regression_snapshot_blocks_test_before_execution(setup, monkeypatch):
    run = supplemented(setup)
    path = run.active_regression()
    path.chmod(0o600)
    path.write_text("different suite")
    monkeypatch.setattr(ev, "run_tests", lambda *a, **k: pytest.fail("Changed suite must not run"))
    with pytest.raises(ValueError):
        run.tools(action("code.test", {"suite": "public"}))


def test_requirement_update_omits_old_regression_and_runs_new_original_public_suite(setup, monkeypatch):
    run = supplemented(setup, amended=True)
    run.apply_amendment()
    assert run.active_regression() is None
    def tests(source, suite, output):
        assert suite == ev.DATASET / "public/test_json_amended_public.py"
        return {"tool_name": "code.test", "passed": False, "exit_code": 1, "tests_run": 3,
            "source_sha256": ev.old.digest(source.read_bytes())}
    monkeypatch.setattr(ev, "run_tests", tests)
    run.steps = 2
    run.tools(action("code.test", {"suite": "public"}))
    data = run.context["observations"][-1]["payload"]["data"]
    assert data["supplementary_regression_omitted"] == "requirements_changed_since_regression_was_supplied"
    assert "regression_suite_sha256" not in data


def test_checkpoint_preserves_response_and_exact_regression_under_new_root_path(setup):
    run = supplemented(setup)
    original = deepcopy(run.supplementary_inputs)
    run.executor = lambda *a, **k: rejected_action(run, recoverable=False)
    run.run()
    restored = ev.ApplicationRun.restore(run.directory, setup[0] / "continued", continue_failure=True)
    assert restored.task == run.task and restored.steps == run.steps
    assert restored.context["observations"] == run.context["observations"]
    assert restored.active_regression() != run.active_regression()
    for key in original:
        assert restored.supplementary_inputs[key]["sha256"] == original[key]["sha256"]
        assert Path(restored.supplementary_inputs[key]["path"]).is_relative_to(restored.directory)
    assert restored.active_regression().read_bytes() == run.active_regression().read_bytes()
