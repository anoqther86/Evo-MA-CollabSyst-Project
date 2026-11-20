"""Offline controller tests for actual receipts, amendments and bounded resume."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import evaluate_role_b_v4_application_repair as ev
from evo_ma.agents.requirements import prepare_role_context, requirement_fingerprint
from evo_ma.contracts import AgentContext, TaskInput


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "reports"
    root.mkdir()
    monkeypatch.setattr(ev, "ROOT", root)
    monkeypatch.setattr(ev, "execute", lambda *a, **k: pytest.fail("No live API in offline tests"))
    research = root / "research"
    research.mkdir()
    ev.old.write_json(research / "outcome.json", {"artifact_text": "An actual saved handoff.", "audit_observations": []})
    source = root / "solution.py"
    source.write_text("def parse_config(text):\n    return {}\n", encoding="utf-8")
    return root, research, source


def runner(setup, case="app-json-config", *, review=False, amendment=None):
    root, research, source = setup
    return ev.ApplicationRun(ev.cases()[case], root / "role", research=research if review else None,
        source=source if review else None, amendment=ev.amendments()[amendment] if amendment else None,
        inject_after=1 if amendment else None)


def action(name, args, state=None):
    return {"payload": {"tool_name": name, "arguments": args}, "resume_state": state or {}}


def worker_reply(run, kind, payload):
    reply = {"task_id": run.identity, "kind": kind, "payload": payload,
             "resume_state": {"requirements_state": {"fingerprint": run.fingerprint()}}}
    return {"ok": True, "stdout": json.dumps({"ok": True, "reply": reply,
        "usage": {"calls": 1, "prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30}})}


def test_fixture_registry_contains_five_base_and_two_amended_cases():
    assert len(ev.cases()) == 7
    assert "app-json-config-amended" in ev.cases() and "app-url-query-amended" in ev.cases()


def test_research_projection_requests_usable_handoff_with_no_private_input(setup):
    run = runner(setup)
    assert run.step_limit == 16 and run.time_limit == 1200
    assert run.context["observations"] == [] and not run.task["inputs"]
    assert "implementation_steps" in run.task["goal"] and "partial" in run.task["goal"]
    assert "private" not in json.dumps(run.task)


def test_new_review_test_is_real_and_requirement_bound_at_request_start(setup, monkeypatch):
    run = runner(setup, review=True, amendment="json-root-list-update")
    before = run.fingerprint()
    run.steps = 1
    def tests(source, suite, output):
        assert suite == ev.DATASET / "public/test_json_public.py"
        run.apply_amendment()  # Simulate a human update arriving while the tool is in flight.
        return {"tool_name": "code.test", "passed": True, "exit_code": 0, "tests_run": 2,
            "source_sha256": ev.old.digest(source.read_bytes()), "suite_sha256": ev.old.digest(suite.read_bytes())}
    monkeypatch.setattr(ev, "run_tests", tests)
    run.tools(action("code.test", {"artifact_ref": run.ref, "suite": "public"}))
    data = run.context["observations"][-1]["payload"]["data"]
    assert data["requirements_fingerprint"] == before != run.fingerprint()
    assert data["checked_artifacts"] == [run.ref]
    prepared = prepare_role_context(TaskInput.model_validate(run.task), AgentContext.model_validate(run.context))
    assert not any(o.payload.get("data", {}).get("tool_name") == "code.test" for o in prepared.observations)
    assert any(o.payload.get("data", {}).get("tool_name") == "files.read" for o in prepared.observations)


def test_amended_review_runs_new_public_suite_against_same_code_hash(setup, monkeypatch):
    run = runner(setup, review=True, amendment="json-root-list-update")
    original = deepcopy(run.ref)
    run.apply_amendment()
    run.steps = 2
    def tests(source, suite, output):
        assert suite == ev.DATASET / "public/test_json_amended_public.py"
        return {"tool_name": "code.test", "passed": False, "exit_code": 1, "tests_run": 3,
            "source_sha256": ev.old.digest(source.read_bytes()), "suite_sha256": ev.old.digest(suite.read_bytes())}
    monkeypatch.setattr(ev, "run_tests", tests)
    run.tools(action("code.test", {"suite": "public"}))
    assert run.ref == original
    receipt = run.context["observations"][-1]["payload"]
    assert receipt["ok"] and not receipt["data"]["passed"]
    assert receipt["data"]["requirements_fingerprint"] == run.fingerprint()


@pytest.mark.parametrize("use_template", [False, True])
def test_actual_agent_write_export_submit_preserves_verified_partial_handoff(setup, use_template):
    from evo_ma.agents.researcher import ResearcherAgentV4
    from evo_ma.contracts import AgentServices
    from evo_ma.providers import MockModelClient
    run = runner(setup)
    handoff = {"status": "partial", "addressed_criteria": run.task["acceptance"][:1],
        "gaps": [{"criterion": criterion, "reason": "Missing evidence.", "next_action": "Fetch documentation."}
                 for criterion in run.task["acceptance"][1:]],
        "implementation_steps": ["Use documented hooks after verifying their behavior."],
        "test_ideas": ["Exercise nested objects and invalid roots; not yet executed."]}
    url = "https://docs.python.org/3.11/library/json.html"
    quote = "JSONDecodeError is a subclass of ValueError."
    claim = {"claim_id": "C1", "statement": quote, "source_url": url, "quote": quote,
        "evidence_event_id": "source-event", "limitations": "Only the observed decoder exception fact is established."}
    source = ev.old.receipt("actual-fixture-source", {"tool_name": "search.fetch", "status": "fetched",
        "source_id": "fixture-json", "url": url, "text": quote, "source_origin": "synthetic_fixture_snapshot"})
    run.context["observations"].append(ev.old.observe(source, "source-event"))
    def executor(path, **kwargs):
        if run.steps == 1:
            response = {"kind": "tool", **action("files.write", {"path": "report.md", "mode": "create",
                "content": ("{{claim:C1}}" if use_template else quote) + "\n\nSource: " + url}, {"claims": [claim], "handoff": handoff})}
        elif run.steps == 2:
            response = {"kind": "tool", **action("artifacts.export", {"paths": ["report.md"]}, {"handoff": handoff})}
        else:
            response = {"kind": "submit", "payload": {"result_type": "research", "summary": "Partial handoff with explicit gaps.",
                "artifact_refs": [run.ref], "evidence_event_ids": ["source-event", "event-2"]}, "resume_state": {"handoff": handoff}}
        model = MockModelClient([response])
        reply = ResearcherAgentV4().step(TaskInput.model_validate(run.task), AgentContext.model_validate(run.context),
            AgentServices(model=model, tool_catalog=["search.query", "search.fetch", "files.write", "artifacts.export"]))
        return {"ok": True, "stdout": json.dumps({"ok": True, "reply": reply.model_dump(mode="json"), "usage": {"calls": model.calls}})}
    run.executor = executor
    outcome = run.run()
    assert outcome["terminal_status"] == "DONE", outcome
    written = run.context["observations"][-2]["payload"]["data"]
    assert written["validated_handoff"] == handoff
    assert written["validated_claims"] == [claim]
    assert written["requirements_fingerprint"] == run.fingerprint()
    assert run.context["observations"][-1]["payload"]["data"]["requirements_fingerprint"] == run.fingerprint()
    assert run.ref["sha256"] == ev.old.digest(run.snapshot.read_bytes())
    assert "Status: PARTIAL" in outcome["artifact_text"]
    assert outcome["final_reply"]["payload"]["summary"].startswith("Partial")


def test_malformed_handoff_is_rejected_before_file_write(setup):
    run = runner(setup)
    with pytest.raises(ValueError):
        run.tools(action("files.write", {"path": "report.md", "content": "Report"}, {"handoff": {"status": "complete"}}))
    assert not run.report_path.exists()


def test_stale_worker_reply_never_accepts_its_tool(setup, monkeypatch):
    run = runner(setup, amendment="json-root-list-update")
    def executor(*args, **kwargs):
        result = worker_reply(run, "tool", {"tool_name": "search.query", "arguments": {"query": "json"}})
        run.apply_amendment()
        return result
    run.executor = executor
    monkeypatch.setattr(run, "tools", lambda *a: pytest.fail("Stale action must never execute"))
    result = run.run()
    assert result["terminal_status"] == "STALE_REPLY" and result["usage"]["calls"] == 1


def test_update_arrives_after_tool_and_before_next_worker_input(setup, monkeypatch):
    run = runner(setup, amendment="json-root-list-update")
    seen = []
    def executor(path, **kwargs):
        seen.append(ev.old.read_json(path))
        if len(seen) == 1:
            return worker_reply(run, "tool", {"tool_name": "search.query", "arguments": {"query": "json"}})
        return worker_reply(run, "ask_human", {"question_type": "clarification", "question": "Need a detail?", "options": []})
    run.executor = executor
    monkeypatch.setattr(run, "tools", lambda *a: None)
    result = run.run()
    assert result["terminal_status"] == "WAITING_HUMAN"
    assert seen[0]["task"]["goal"] != seen[1]["task"]["goal"]
    assert seen[0]["task"]["task_id"] == seen[1]["task"]["task_id"]
    assert seen[1]["context"]["remaining_budget"]["steps_remaining"] == 15
    assert result["human_updates"][0]["real_user_message"] is False


def waiting_run(setup, monkeypatch):
    run = runner(setup, case="app-url-query", amendment="url-conflicting-merge-update")
    run.apply_amendment()
    run.started -= 12
    run.executor = lambda *a, **k: worker_reply(run, "ask_human", {
        "question_type": "clarification", "question": "Should repeated old values be replaced or appended?", "options": []})
    result = run.run()
    assert result["terminal_status"] == "WAITING_HUMAN"
    return run


def test_clarification_resume_preserves_identity_steps_usage_and_elapsed_budget(setup, monkeypatch):
    run = waiting_run(setup, monkeypatch)
    resumed = ev.ApplicationRun.restore(run.directory, setup[0] / "resolved", resolve=True, case_id="app-url-query")
    assert resumed.task["task_id"] == run.task["task_id"] and resumed.task["run_id"] == run.task["run_id"]
    assert resumed.steps == run.steps == 1 and resumed.usage == run.usage
    assert time.monotonic() - resumed.started >= 12
    assert resumed.spec["case_id"] == "app-url-query-amended"
    assert len(resumed.human_updates) == 2 and resumed.human_updates[-1]["resolution"]
    assert resumed.context["messages"][-1]["content"] == ev.amendments()["url-conflicting-merge-update"]["clarification_reply"]


@pytest.mark.parametrize("status,kind,resolve", [("DONE", "ask_human", True), ("WAITING_HUMAN", "tool", True),
                                                 ("WAITING_HUMAN", "ask_human", False)])
def test_resume_requires_actual_saved_clarification(setup, monkeypatch, status, kind, resolve):
    run = waiting_run(setup, monkeypatch)
    path = run.directory / "checkpoint.json"
    saved = ev.old.read_json(path)
    saved["terminal_status"], saved["state"]["last_reply"]["kind"] = status, kind
    ev.old.write_json(path, saved)
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(path, setup[0] / "rejected", resolve=resolve)


def test_resume_cannot_reset_budget_or_cross_case(setup, monkeypatch):
    run = waiting_run(setup, monkeypatch)
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(run.directory, setup[0] / "wrong-case", resolve=True, case_id="app-json-config")
    path = run.directory / "checkpoint.json"
    saved = ev.old.read_json(path)
    saved["state"]["step_limit"] = 999
    ev.old.write_json(path, saved)
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(path, setup[0] / "wrong-budget", resolve=True)


def test_external_and_symlink_source_rejected(setup, tmp_path):
    path = tmp_path / "outside.py"
    path.write_text("print('outside')")
    with pytest.raises(ValueError):
        ev.input_file(path)
    if sys.platform != "win32":
        alias = setup[0] / "link.py"
        alias.symlink_to(setup[2])
        with pytest.raises(ValueError):
            ev.input_file(alias)


def test_real_test_helper_records_both_hashes_and_keeps_command_fixed(setup, monkeypatch):
    seen = []
    def capture(command, env, **kwargs):
        seen.append((command, env))
        return {"ok": True, "exit_code": 0, "stdout": "", "stderr": "Ran 2 tests in 0.01s\nOK\n",
            "truncated": False, "elapsed_seconds": .01}
    monkeypatch.setattr(ev, "capture_bounded", capture)
    monkeypatch.setenv("MY_ACCESS_TOKEN", "offline-secret")
    suite = ev.DATASET / "public/test_json_public.py"
    result = ev.run_tests(setup[2], suite, setup[0] / "public-test")
    assert result["passed"] and result["tests_run"] == 2
    assert result["source_sha256"] == ev.old.digest(setup[2].read_bytes())
    assert result["suite_sha256"] == ev.old.digest(suite.read_bytes())
    assert seen[0][0][-6:] == ["python", "-B", "-m", "unittest", "-v", "test_suite"]
    assert "offline-secret" not in json.dumps(seen)


def rejected_action(run, *, code="INVALID_REPLY", recoverable=True):
    return worker_reply(run, "fail", {"error_code": code,
        "message": "The bounded action failed validation.", "recoverable": recoverable})


def real_launcher_action_failure(run, *, recoverable=True):
    result = rejected_action(run, recoverable=recoverable)
    output = json.loads(result["stdout"])
    output["error"] = None
    output["usage"]["calls"] = 2
    result.update(ok=False, status="FAILED", exit_code=1, truncated=False, stdout=json.dumps(output))
    return result


def test_completed_real_launcher_fail_is_recovered_despite_exit_one(setup):
    run = runner(setup)
    run.executor = lambda *a, **k: real_launcher_action_failure(run)
    result = run.run()
    assert result["terminal_status"] == "FAILED" and result["steps"] == 4
    assert result["usage"]["calls"] == 8 and result["action_recovery_count"] == 3


def test_historical_exit_one_checkpoint_can_be_explicitly_resumed(setup):
    run = runner(setup)
    run.executor = lambda *a, **k: real_launcher_action_failure(run, recoverable=False)
    result = run.run()
    assert result["terminal_status"] == "FAILED" and result["steps"] == 1
    restored = ev.ApplicationRun.restore(run.directory, setup[0] / "real-launcher-resume", continue_failure=True)
    assert restored.steps == 1 and restored.usage["calls"] == 2 and restored.action_recovery_count == 1


@pytest.mark.parametrize("fault", ["timeout", "truncated", "other_exit", "worker_error", "invalid_reply", "foreign_identity"])
def test_exit_one_does_not_hide_transport_or_invalid_response_failures(setup, fault):
    run = runner(setup)
    def executor(*a, **k):
        value = real_launcher_action_failure(run)
        output = json.loads(value["stdout"])
        if fault == "timeout":
            value["status"] = "TIMEOUT"
        elif fault == "truncated":
            value["truncated"] = True
        elif fault == "other_exit":
            value["exit_code"] = 137
        elif fault == "worker_error":
            output["error"] = {"code": "TIMEOUT", "message": "Transport timeout."}
        elif fault == "invalid_reply":
            output["reply"]["payload"].pop("recoverable")
        else:
            output["reply"]["task_id"] = "another-task"
        value["stdout"] = json.dumps(output)
        return value
    run.executor = executor
    result = run.run()
    assert result["terminal_status"] in {"FAILED", "TIMED_OUT", "STALE_REPLY"}
    assert result["steps"] == 1 and result["action_recovery_count"] == 0
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(run.directory, setup[0] / "rejected-real-launcher-resume", continue_failure=True)


def test_recoverable_role_failures_continue_at_most_three_times_with_cumulative_budget(setup):
    run = runner(setup)
    before = run.fingerprint()
    run.executor = lambda *a, **k: rejected_action(run)
    result = run.run()
    assert result["terminal_status"] == "FAILED" and result["steps"] == 4
    assert result["usage"]["calls"] == 4 and result["action_recovery_count"] == 3
    assert [r["continued"] for r in result["action_failure_history"]] == [True, True, True, False]
    assert run.fingerprint() == before
    updates = [m for m in run.context["messages"] if m["message_id"].startswith("controller-action-recovery-")]
    assert len(updates) == 3 and all(m["sender"] == "coordinator" for m in updates)
    assert not result["human_updates"]
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(run.directory, setup[0] / "exhausted", continue_failure=True)


@pytest.mark.parametrize("code,recoverable", [("INVALID_REPLY", False), ("TIMEOUT", True), ("PERMISSION_DENIED", True)])
def test_other_or_nonrecoverable_failures_are_not_automatically_retried(setup, code, recoverable):
    run = runner(setup)
    run.executor = lambda *a, **k: rejected_action(run, code=code, recoverable=recoverable)
    result = run.run()
    assert result["terminal_status"] in {"FAILED", "TIMED_OUT"}
    assert result["steps"] == 1 and result["usage"]["calls"] == 1 and result["action_recovery_count"] == 0


def test_explicit_historical_failure_resume_preserves_sources_identity_time_and_usage(setup):
    run = runner(setup)
    source = ev.old.receipt("retained-source", {"tool_name": "search.fetch", "status": "fetched",
        "url": "https://docs.python.org/3.11/library/json.html", "text": "Actual retained source body."})
    run.context["observations"].append(ev.old.observe(source, "retained-source-event"))
    run.started -= 20
    run.executor = lambda *a, **k: rejected_action(run, recoverable=False)
    run.run()
    checkpoint = run.directory / "checkpoint.json"
    saved = ev.old.read_json(checkpoint)
    # Explicitly emulate r2 checkpoints, before controller action recovery existed.
    for key in ("action_recovery_count", "action_failure_history", "checkpoint_history"):
        saved["state"].pop(key)
    ev.old.write_json(checkpoint, saved)
    previous_bytes = checkpoint.read_bytes()
    restored = ev.ApplicationRun.restore(checkpoint, setup[0] / "continued", continue_failure=True, case_id="app-json-config")
    assert restored.task == run.task and restored.identity == run.identity
    assert restored.steps == 1 and restored.usage == run.usage and time.monotonic() - restored.started >= 20
    assert restored.context["observations"] == run.context["observations"]
    assert restored.fingerprint() == run.fingerprint() and checkpoint.read_bytes() == previous_bytes
    assert restored.action_recovery_count == 1 and restored.checkpoint_history == [str(checkpoint)]
    assert restored.action_failure_history[-1]["historical_recoverability_override"] is True
    assert not any(m["sender"] == "human" for m in restored.context["messages"])
    restored.executor = lambda *a, **k: worker_reply(restored, "ask_human", {
        "question_type": "clarification", "question": "Which extra output constraint is intended?", "options": []})
    result = restored.run()
    assert result["steps"] == 2 and result["usage"]["calls"] == 2
    assert result["action_recovery_count"] == 1 and len(result["worker_case_files"]) == 2


def test_failure_continuation_never_resets_history_across_multiple_checkpoints(setup):
    run = runner(setup)
    run.executor = lambda *a, **k: rejected_action(run, recoverable=False)
    run.run()
    one = ev.ApplicationRun.restore(run.directory, setup[0] / "continued-one", continue_failure=True)
    one.executor = lambda *a, **k: rejected_action(one, recoverable=False)
    one.run()
    two = ev.ApplicationRun.restore(one.directory, setup[0] / "continued-two", continue_failure=True)
    assert two.steps == 2 and two.usage["calls"] == 2 and two.action_recovery_count == 2
    assert two.checkpoint_history == [str(run.directory / "checkpoint.json"), str(one.directory / "checkpoint.json")]
    two.executor = lambda *a, **k: rejected_action(two, recoverable=False)
    two.run()
    three = ev.ApplicationRun.restore(two.directory, setup[0] / "continued-three", continue_failure=True)
    assert three.steps == 3 and three.usage["calls"] == 3 and three.action_recovery_count == 3
    three.executor = lambda *a, **k: rejected_action(three)
    result = three.run()
    assert result["steps"] == 4 and result["usage"]["calls"] == 4 and result["action_recovery_count"] == 3
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(three.directory, setup[0] / "continued-four", continue_failure=True)


def test_provider_failure_cannot_be_misclassified_as_action_failure_resume(setup):
    run = runner(setup)
    def executor(*a, **k):
        result = rejected_action(run)
        result["ok"] = False  # Failed launcher/transport envelope, not a successfully returned role action.
        return result
    run.executor = executor
    result = run.run()
    assert result["terminal_status"] == "FAILED" and result["action_recovery_count"] == 0
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(run.directory, setup[0] / "not-a-role-failure", continue_failure=True)


def test_automatic_continuation_cannot_extend_original_step_limit(setup):
    run = runner(setup)
    run.steps = run.step_limit - 1
    run.executor = lambda *a, **k: rejected_action(run)
    result = run.run()
    assert result["steps"] == 16 and result["action_recovery_count"] == 0
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(run.directory, setup[0] / "step-budget-reset", continue_failure=True)


def test_clarification_and_action_failure_resume_modes_remain_distinct(setup, monkeypatch):
    run = waiting_run(setup, monkeypatch)
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(run.directory, setup[0] / "wrong-mode", continue_failure=True)
    with pytest.raises(ValueError):
        ev.ApplicationRun.restore(run.directory, setup[0] / "both-modes", continue_failure=True, resolve=True)
