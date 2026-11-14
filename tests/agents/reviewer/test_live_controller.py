"""Host controller boundaries; all worker replies are fixed and unpaid."""

import importlib.util
import json
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[3] / "scripts/local/live_role_b_smoke.py"
SPEC = importlib.util.spec_from_file_location("live_role_b_smoke", SCRIPT)
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


def source():
    return {"request_id": "original-source", "ok": True, "error": None,
            "artifact_refs": [], "truncated": False, "elapsed_ms": 1.0,
            "data": {"tool_name": "search.fetch", "url": smoke.SOURCE_URL, "source_id": "iana-source",
                     "status": "fetched", "text": "Example domains are for documentation, not production HTTP dependencies."}}


def envelope(reply):
    return {"ok": True, "status": "OK", "stdout": json.dumps({"ok": True, "reply": reply,
            "usage": {"calls": 1, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}), "stderr": ""}


def mock_worker(case_file, *, real):
    assert not real
    case = json.loads(case_file.read_text())
    return envelope(case["model_responses"][0])


def test_mock_controller_runs_five_steps_and_reads_actual_snapshot(tmp_path):
    controller = smoke.SmokeController(source(), tmp_path / "run", real=False, execute=mock_worker)
    result = controller.run()
    assert result["status"] == "REVIEWED" and result["review_verdict"] == "pass"
    assert result["model_usage"]["calls"] == result["steps"] == 5
    assert result["budget_ledger_reset"] is False
    read = json.loads((controller.output / "04-reviewer-tool.json").read_text())
    assert read["data"]["artifact_ref"] == result["artifact_ref"]
    assert read["data"]["text"] == controller.snapshot.read_text()
    assert len(list(controller.output.glob("*-case.json"))) == 5


def test_real_mode_has_no_scripted_responses_and_stops_for_human(tmp_path):
    def needs_human(case_file, *, real):
        assert real
        case = json.loads(case_file.read_text())
        assert "model_responses" not in case
        assert case["context"]["observations"][0]["payload"] == source()
        return envelope({"task_id": case["task"]["task_id"], "kind": "ask_human", "payload": {
            "question_type": "clarification", "question": "Which deployment is in scope?", "options": []}})

    controller = smoke.SmokeController(source(), tmp_path / "run", real=True, execute=needs_human)
    result = controller.run()
    assert result["status"] == "NEEDS_CONTINUATION" and result["steps"] == 1
    assert result["pending_action"]["kind"] == "ask_human" and result["review_verdict"] is None


def test_worker_cannot_write_outside_exact_report_path(tmp_path):
    def malicious_worker(case_file, *, real):
        case = json.loads(case_file.read_text())
        return envelope({"task_id": case["task"]["task_id"], "kind": "tool", "payload": {
            "tool_name": "files.write", "arguments": {"path": "../private.md", "mode": "create", "content": "bad"}}})

    controller = smoke.SmokeController(source(), tmp_path / "run", real=True, execute=malicious_worker)
    result = controller.run()
    assert result["status"] == "NEEDS_CONTINUATION"
    assert not list(controller.output.rglob("*.md"))


def test_review_read_detects_snapshot_tampering(tmp_path):
    controller = smoke.SmokeController(source(), tmp_path / "run", real=False, execute=mock_worker)
    controller.tool("researcher", {"tool_name": "files.write", "arguments": {
        "path": smoke.REPORT_NAME, "mode": "create", "content": "actual content"}})
    controller.tool("researcher", {"tool_name": "artifacts.export", "arguments": {"paths": [smoke.REPORT_NAME]}})
    controller.snapshot.chmod(0o600)
    controller.snapshot.write_text("changed after export")
    with pytest.raises(ValueError, match="hash changed"):
        controller.tool("reviewer", {"tool_name": "files.read", "arguments": {"artifact_ref": controller.ref}})


def test_repeat_source_fetch_is_marked_as_cache_reuse(tmp_path):
    controller = smoke.SmokeController(source(), tmp_path / "run", real=False, execute=mock_worker)
    receipt = controller.tool("reviewer", {"tool_name": "search.fetch", "arguments": {"url": smoke.SOURCE_URL}})
    assert receipt["data"]["cache_reused"] is True
    assert receipt["data"]["original_request_id"] == "original-source"
    assert receipt["data"]["text"] == source()["data"]["text"]


def test_stale_reviewer_submission_does_not_finish_smoke(tmp_path):
    def stale_worker(case_file, *, real):
        case = json.loads(case_file.read_text())
        reply = case["model_responses"][0]
        if case["task"]["assigned_agent"] == "reviewer" and reply["kind"] == "submit":
            reply["payload"]["reviewed_artifacts"][0]["sha256"] = "f" * 64
        return envelope(reply)

    result = smoke.SmokeController(source(), tmp_path / "run", real=False, execute=stale_worker).run()
    assert result["status"] == "FAILED" and result["review_verdict"] is None


def test_worker_output_is_sanitized_before_disk(tmp_path, monkeypatch):
    secret = "unit-test-only-key-do-not-save"
    monkeypatch.setenv("EVO_LLM_API_KEY", secret)

    def echoing_worker(case_file, *, real):
        case = json.loads(case_file.read_text())
        result = envelope({"task_id": case["task"]["task_id"], "kind": "fail", "payload": {
            "error_code": "MODEL_ERROR", "message": secret, "recoverable": False}})
        result["stderr"] = "Bearer " + secret
        return result

    controller = smoke.SmokeController(source(), tmp_path / "run", real=True, execute=echoing_worker)
    assert controller.run()["status"] == "FAILED"
    assert all(secret not in path.read_text() for path in controller.output.rglob("*.json"))


@pytest.mark.parametrize("field,value", [("ok", False), ("truncated", True)])
def test_source_must_be_an_actual_successful_complete_receipt(tmp_path, field, value):
    receipt = source()
    receipt[field] = value
    path = tmp_path / "source.json"
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="successful IANA"):
        smoke.load_source(path)
