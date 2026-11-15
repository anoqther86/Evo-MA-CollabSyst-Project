"""Application handoff and real-test boundary checks, all tools mocked offline."""

from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import evaluate_role_b_v4_application as ev


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root, dataset = tmp_path / "reports", tmp_path / "fixtures"
    root.mkdir()
    for kind in ("public", "private"):
        (dataset / kind).mkdir(parents=True)
        (dataset / kind / "test_sample.py").write_text("# fixed suite\n")
    monkeypatch.setattr(ev, "ROOT", root)
    monkeypatch.setattr(ev, "DATASET", dataset)
    monkeypatch.setattr(ev, "execute", lambda *a, **kw: pytest.fail("no live model execution"))
    spec = {"case_id": "application-sample", "goal": "Implement a bounded parser.", "interface": "solve(value)",
            "research_goal": "Discover documentation relevant to a parser and write report.md.",
            "research_acceptance": ["Find actual primary sources."],
            "acceptance": ["Return the required result.", "code.test: Run public tests against this version."],
            "public_test_file": "public/test_sample.py",
            "host_only_expected": "PRIVATE_SENTINEL_EXPECTED", "private_rules": "PRIVATE_SENTINEL_RULES"}
    research = root / "research"
    research.mkdir()
    ev.old.write_json(research / "outcome.json", {"terminal_status": "DONE", "artifact_text": "Actual handoff report."})
    source = ev.old.receipt("application-tool-1", {"tool_name": "search.fetch", "text": "Complete saved source body.",
        "url": "https://docs.python.org/3/library/csv.html", "source_id": "saved-source",
        "status": "fetched", "truncated": False, "source_origin": "test_transport"})
    ev.old.write_json(research / "step-01-tool.json", source)
    query = ev.old.receipt("query-2", {"tool_name": "search.query", "results": []})
    ev.old.write_json(research / "step-02-tool.json", query)
    failed = {**deepcopy(source), "request_id": "failed-3", "ok": False,
              "error": {"code": "TOOL_ERROR", "message": "Unavailable", "recoverable": False}}
    ev.old.write_json(research / "step-03-tool.json", failed)
    solution = root / "solution.py"
    solution.write_text("def solve(value):\n    return value\n", encoding="utf-8")
    return root, dataset, spec, research, solution


def review(setup, **kwargs):
    root, _, spec, research, source = setup
    return ev.ApplicationRun(spec, root / "review", research=research, source=source, **kwargs)


def action(name, arguments):
    return {"payload": {"tool_name": name, "arguments": arguments}}


def test_research_begins_without_preloaded_answer_sources_or_private_labels(setup):
    root, _, spec, _, _ = setup
    runner = ev.ApplicationRun(spec, root / "discovery")
    runner.steps = 1
    case = ev.old.read_json(runner.save_case())
    assert case["task"]["assigned_agent"] == "researcher"
    assert case["task"]["inputs"] == [] and case["context"]["observations"] == []
    assert case["task"]["scope_id"] == ev.SCOPE
    assert all(message["scope_id"] == ev.SCOPE for message in case["context"]["messages"])
    text = json.dumps(case)
    assert "PRIVATE_SENTINEL" not in text and "example.org/unused" not in text
    assert "Complete saved source body" not in text and "Actual handoff report" not in text


def test_review_receives_exact_code_and_only_successful_fetch_receipts(setup):
    runner = review(setup, version=2)
    assert runner.ref["version"] == 2 and runner.ref["media_type"] == "text/x-python"
    assert runner.task["inputs"] == [runner.ref]
    assert runner.ref["sha256"] == ev.old.digest(setup[-1].read_bytes())
    observations = runner.context["observations"]
    sources = [x for x in observations if x["payload"]["data"].get("tool_name") == "search.fetch"]
    assert len(sources) == 1
    assert sources[0]["request_id"] == sources[0]["payload"]["request_id"] == "application-tool-1"
    assert sources[0]["evidence_event_ids"] == ["event-1"]
    read = observations[-1]["payload"]["data"]
    assert read["path"] == "solution.py" and read["artifact_ref"] == runner.ref
    assert read["text"].encode() == setup[-1].read_bytes()
    runner.steps = 1
    text = runner.save_case().read_text()
    assert "Actual handoff report" in text and "PRIVATE_SENTINEL" not in text


@pytest.mark.parametrize("args", [{"path": "../solution.py"}, {"path": "/etc/passwd"},
                                  {"path": "private/test_sample.py"}, {"artifact_ref": {"sha256": "wrong"}}])
def test_review_reads_cannot_escape_current_artifact(setup, args):
    runner = review(setup)
    with pytest.raises(ValueError):
        runner.tools(action("files.read", args))


def test_changed_snapshot_cannot_be_read_as_original_hash(setup):
    runner = review(setup)
    runner.snapshot.chmod(0o600)
    runner.snapshot.write_text("tampered bytes")
    with pytest.raises(ValueError):
        runner.read_artifact("changed-read")


def test_changed_snapshot_cannot_be_tested_and_attributed_to_original_ref(setup, monkeypatch):
    runner = review(setup)
    runner.snapshot.chmod(0o600)
    runner.snapshot.write_text("tampered bytes")
    monkeypatch.setattr(ev, "run_tests", lambda *a: pytest.fail("changed code must be rejected before testing"))
    with pytest.raises(ValueError):
        runner.tools(action("code.test", {"artifact_ref": runner.ref, "suite": "public"}))


@pytest.mark.parametrize("args", [{"suite": "private"}, {"command": "anything"}, {"path": "other.py"},
                                  {"paths": ["solution.py", "private.py"]}, {"artifact_ref": {"sha256": "old"}}])
def test_test_gateway_rejects_private_commands_wrong_targets_and_versions(setup, monkeypatch, args):
    runner = review(setup)
    monkeypatch.setattr(ev, "run_tests", lambda *a: pytest.fail("unauthorized test must not execute"))
    with pytest.raises(ValueError):
        runner.tools(action("code.test", args))


@pytest.mark.parametrize("passed,exit_code", [(True, 0), (False, 1)])
def test_actual_test_receipt_binds_current_code_even_when_assertions_fail(setup, monkeypatch, passed, exit_code):
    runner = review(setup)
    runner.steps = 1
    seen = []
    def tests(source, suite, output):
        seen.append((source, suite, output))
        return {"tool_name": "code.test", "passed": passed, "exit_code": exit_code, "tests_run": 2,
                "source_sha256": ev.old.digest(source.read_bytes()), "truncated": False}
    monkeypatch.setattr(ev, "run_tests", tests)
    runner.tools(action("code.test", {"artifact_ref": deepcopy(runner.ref), "suite": "public"}))
    assert seen[0][1] == setup[1] / "public/test_sample.py"
    observation = runner.context["observations"][-1]
    receipt = observation["payload"]
    assert receipt["ok"] is True and receipt["data"]["passed"] is passed
    assert receipt["data"]["exit_code"] == exit_code
    assert receipt["data"]["checked_artifacts"] == [runner.ref]
    assert receipt["data"]["source_sha256"] == runner.ref["sha256"]
    assert observation["evidence_event_ids"] == ["public-test-1"]


def test_mismatched_test_hash_cannot_be_projected(setup, monkeypatch):
    runner = review(setup)
    before = deepcopy(runner.context["observations"])
    monkeypatch.setattr(ev, "run_tests", lambda *a: {"tool_name": "code.test", "passed": True,
        "exit_code": 0, "tests_run": 2, "source_sha256": "0" * 64})
    with pytest.raises(ValueError):
        runner.tools(action("code.test", {"suite": "public"}))
    assert runner.context["observations"] == before


def test_public_suite_path_cannot_select_private_suite(setup, monkeypatch):
    setup[2]["public_test_file"] = "private/test_sample.py"
    runner = review(setup)
    monkeypatch.setattr(ev, "run_tests", lambda *a: pytest.fail("private suite must never reach a reviewer"))
    with pytest.raises(ValueError):
        runner.tools(action("code.test", {"suite": "public"}))


def test_review_source_request_and_event_ids_do_not_alias_research_receipts(setup):
    runner = review(setup)
    before_requests = {x["request_id"] for x in runner.context["observations"]}
    before_events = {e for x in runner.context["observations"] for e in x["evidence_event_ids"]}
    class Search:
        def execute(self, request):
            result = ev.old.receipt(request.request_id, {"tool_name": request.tool_name,
                "text": "New source.", "url": "https://docs.python.org/3/library/csv.html"})
            class Response:
                def model_dump(self, **kwargs):
                    return result
            return Response()
    runner.search = Search()
    runner.steps = 1
    runner.tools(action("search.fetch", {"url": "https://docs.python.org/3/library/csv.html"}))
    observation = runner.context["observations"][-1]
    assert observation["request_id"] not in before_requests
    assert observation["request_id"] == observation["payload"]["request_id"]
    assert not set(observation["evidence_event_ids"]) & before_events


def test_test_executor_uses_fixed_isolated_command_and_strips_credentials(setup, monkeypatch):
    root, dataset, _, _, source = setup
    monkeypatch.setenv("EVO_LLM_API_KEY", "synthetic-secret")
    monkeypatch.setenv("APPTAINERENV_EVIL", "synthetic-secret")
    monkeypatch.setenv("MY_ACCESS_TOKEN", "synthetic-secret")
    seen = []
    def capture(command, environment, **kwargs):
        seen.append((command, environment, kwargs))
        return {"ok": True, "exit_code": 0, "stdout": "", "stderr": "Ran 2 tests in 0.01s\n\nOK\n",
                "elapsed_seconds": 0.01, "truncated": False}
    monkeypatch.setattr(ev, "capture_bounded", capture)
    result = ev.run_tests(source, dataset / "public/test_sample.py", root / "run-test")
    command, env, kwargs = seen[0]
    assert command[-6:] == ["python", "-B", "-m", "unittest", "-v", "test_suite"]
    assert command[command.index("--network") + 1] == "none"
    assert all(key not in env for key in ("EVO_LLM_API_KEY", "APPTAINERENV_EVIL", "MY_ACCESS_TOKEN"))
    assert "synthetic-secret" not in json.dumps(seen)
    assert kwargs["timeout"] == 30.0
    assert result["passed"] is True and result["tests_run"] == 2
    assert result["source_sha256"] == ev.old.digest(source.read_bytes())
    assert command[command.index("--cpus") + 1] == "1"
    assert command[command.index("--memory") + 1] == "512M"
    assert command[command.index("--pids-limit") + 1] == "64"


@pytest.mark.parametrize("stdout,exit_code,expected", [("", 0, False), ("Ran 0 tests in 0.01s", 0, False),
                                                      ("Ran 2 tests in 0.01s", 1, False)])
def test_zero_tests_and_failure_never_report_pass(setup, monkeypatch, stdout, exit_code, expected):
    root, dataset, _, _, source = setup
    monkeypatch.setattr(ev, "capture_bounded", lambda *a, **kw: {"ok": exit_code == 0,
        "exit_code": exit_code, "stdout": stdout, "stderr": "", "elapsed_seconds": 0.01, "truncated": False})
    data = ev.run_tests(source, dataset / "public/test_sample.py", root / "test-output")
    assert data["passed"] is expected


def test_test_source_outside_root_is_rejected_before_execution(setup, monkeypatch):
    root, dataset, _, _, _ = setup
    outside = root.parent / "outside.py"
    outside.write_text("print('outside')")
    monkeypatch.setattr(ev, "capture_bounded", lambda *a, **kw: pytest.fail("outside source must not run"))
    with pytest.raises(ValueError):
        ev.run_tests(outside, dataset / "public/test_sample.py", root / "test-output")


@pytest.mark.skipif(sys.platform == "win32", reason="Linux evaluator symlink boundary")
@pytest.mark.parametrize("which", ["source", "suite"])
def test_symlink_sources_and_suites_rejected(setup, monkeypatch, which):
    root, dataset, _, _, source = setup
    suite = dataset / "public/test_sample.py"
    alias = (root if which == "source" else dataset / "public") / "link.py"
    alias.symlink_to(source if which == "source" else suite)
    monkeypatch.setattr(ev, "capture_bounded", lambda *a, **kw: pytest.fail("symlink must not run"))
    with pytest.raises(ValueError):
        ev.run_tests(alias if which == "source" else source, alias if which == "suite" else suite, root / "test-output")
