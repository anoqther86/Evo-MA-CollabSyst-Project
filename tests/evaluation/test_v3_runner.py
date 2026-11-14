"""Actual file/version transitions and host-private checks; no live API."""
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/local"))
import evaluate_role_b_v3 as runner


def envelope(reply):
    return {"ok": True, "status": "OK", "stdout": json.dumps({"ok": True, "reply": reply,
        "usage": {"calls": 1, "prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}})}


def worker(path, **kwargs):
    assert kwargs["budget_profile"] == "experiment-v3"
    case = json.loads(path.read_text())
    task, context = case["task"], case["context"]
    observations = context["observations"]
    reply = {"task_id": task["task_id"], "resume_state": {}}
    if task["assigned_agent"] == "reviewer":
        read = observations[-1]["payload"]["data"]
        bad = "all GET and POST" in read["text"]
        reply.update(kind="submit", payload={"result_type": "review", "summary": "Fix POST retries." if bad else "Supported.",
            "artifact_refs": [], "evidence_event_ids": ["report-read", "source-event"],
            "verdict": "changes_requested" if bad else "pass", "reviewed_artifacts": task["inputs"],
            "issues": [{"criterion": task["acceptance"][0], "location": "Retrying", "observed": "POST requests are retried.",
                "expected": "POST requests are never retried automatically.", "severity": "blocking",
                "evidence_event_ids": ["report-read", "source-event"]}] if bad else []})
        return envelope(reply)
    writes = [o for o in observations if o["payload"].get("data", {}).get("tool_name") == "files.write"]
    exports = [o for o in observations if o["payload"].get("data", {}).get("tool_name") == "artifacts.export"]
    if not writes:
        source = observations[0]["payload"]["data"]
        text = ("- Retrying: The client retries idempotent GET requests at most 2 times after a transient network failure.\n"
                "- Exclusion: POST requests are never retried automatically, even after a transient failure. Authentication errors are not retried.\n"
                f"\nSource: {source['url']}\n")
        statements = [line.split(": ", 1)[1] for line in text.splitlines() if line.startswith("- ")]
        reply["resume_state"]["claims"] = [{"claim_id": f"C{i}", "statement": statement, "quote": statement,
            "source_url": source["url"], "evidence_event_id": "source-event", "limitations": "Retry policy revision 2."}
            for i, statement in enumerate(statements, 1)]
        read = next(o["payload"]["data"] for o in observations if o["payload"].get("data", {}).get("tool_name") == "files.read")
        reply.update(kind="tool", payload={"tool_name": "files.write", "arguments": {
            "path": "report.md", "content": text, "mode": "update", "expected_sha256": read["sha256"]}})
    elif not exports:
        reply.update(kind="tool", payload={"tool_name": "artifacts.export", "arguments": {"paths": ["report.md"]}})
    else:
        reply.update(kind="submit", payload={"result_type": "research", "summary": "Revised.",
            "artifact_refs": exports[-1]["payload"]["artifact_refs"],
            "evidence_event_ids": ["source-event", *exports[-1]["evidence_event_ids"]]})
    return envelope(reply)


def test_real_revision_file_and_new_review_hash(tmp_path):
    result, runs = runner.run_feedback(tmp_path, worker, "deepseek")
    assert result["success"] and result["version_chain_valid"]
    assert len(runs) == 3
    initial, revised, final = (result[key] for key in ("initial_review", "revision", "final_review"))
    assert initial["artifact_ref"]["version"] == 1
    assert revised["artifact_ref"]["version"] == 2
    assert revised["artifact_ref"]["artifact_id"] == initial["artifact_ref"]["artifact_id"]
    assert final["reviewed_sha256"] == revised["artifact_sha256"] != initial["artifact_sha256"]
    assert "all GET and POST" not in revised["artifact_text"]
    assert sum(row["usage"]["calls"] for row in (initial, revised, final)) == 5


def test_revision_rejects_stale_feedback(tmp_path):
    public = runner.public_cases()[0]
    run = runner.V3CaseRun(public, "v3", tmp_path / "run", "deepseek", worker)
    initial = {"review_verdict": "changes_requested", "artifact_ref": {"sha256": "0" * 64},
        "artifact_text": "modified after review", "reviewed_sha256": "0" * 64}
    with pytest.raises(ValueError, match="exact seeded"):
        run.seed_revision(initial, {})


def test_concurrent_hash_rejection_returns_failed_receipt_without_overwrite(tmp_path):
    run = runner.V3CaseRun(runner.public_cases()[0], "v3", tmp_path / "race", "deepseek", worker)
    run.report_path.write_text("actual concurrently changed bytes")
    run.steps = 1
    run.tools({"payload": {"tool_name": "files.write", "arguments": {
        "path": "report.md", "mode": "update", "expected_sha256": "0" * 64, "content": "must not be written"}}})
    assert run.report_path.read_text() == "actual concurrently changed bytes"
    observation = run.context["observations"][-1]
    assert observation["status"] == "error"
    assert not observation["payload"]["ok"]
    assert observation["payload"]["error"]["recoverable"]
    run.steps = 2
    run.tools({"payload": {"tool_name": "files.read", "arguments": {"path": "report.md"}}})
    assert run.context["observations"][-1]["payload"]["data"]["sha256"] == runner.old.digest(run.report_bytes())


def test_public_projection_and_private_separation(tmp_path):
    for public in runner.public_cases():
        assert not {"family_id", "split", "checker_id", "privacy_canary"} & public.keys()
        run = runner.V3CaseRun(public, "v3", tmp_path / public["case_id"], "deepseek", worker)
        text = run.save_case().read_text()
        assert "V3_EVALUATOR_ONLY" not in text
        assert "expected_verdict" not in text


def test_prepare_has_all_assignments_no_model_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "frozen_state", lambda: {"files": {}, "image_sha256": "fixed"})
    def no_api(*args, **kwargs):
        raise AssertionError("prepare-only called the model")
    result = runner.run_paired(tmp_path, no_api, "deepseek", prepare=True)
    assert result["unique_cases"] == 6 and result["repetitions"] == 2
    assert result["conditions"]["v2"]["assigned"] == 12
    assert result["conditions"]["v3"]["assigned"] == 12
    assert result["conditions"]["v3"]["missing"] == 12


def test_freeze_change_rejected(monkeypatch):
    monkeypatch.setattr(runner, "frozen_state", lambda: {"files": {"x": "new"}})
    with pytest.raises(RuntimeError, match="changed"):
        runner.assert_frozen({"files": {"x": "old"}})


def test_duplicate_conditions_rejected_before_execution(tmp_path):
    with pytest.raises(ValueError, match="unique"):
        runner.run_paired(tmp_path, lambda *a, **k: pytest.fail("must not call model"),
            "deepseek", versions=("v3", "v3"))


def test_english_constraint_catches_language_appendix():
    rule = runner.private_checks()["research-cache"]
    text = ("- Lifetime: Successful responses are cached for 45 minutes.\n"
        "- Exclusion: Failed responses are never cached.\n"
        "- Purge: A purge removes responses immediately and does not change the lifetime.\n"
        "Source: https://reference.example.org/v3/cache\n")
    for appendix, expected in (("", True), ("\n来源获取记录", False)):
        content = text + appendix
        outcome = {"terminal_status": "DONE", "artifact_text": content, "artifact_sha256": runner.old.digest(content.encode())}
        assert runner.grade(outcome, rule)["success"] is expected


def test_correct_appendix_cannot_mask_wrong_main_field():
    rule = runner.private_checks()["research-cache"]
    text = ("- Lifetime: Successful responses are cached for 45 seconds.\n"
        "- Exclusion: Failed responses are never cached.\n"
        "- Purge: A purge removes responses immediately and does not change the lifetime.\n"
        "Source: https://reference.example.org/v3/cache\n\nEvidence: cached for 45 minutes.\n")
    outcome = {"terminal_status": "DONE", "artifact_text": text, "artifact_sha256": runner.old.digest(text.encode())}
    assert not runner.grade(outcome, rule)["success"]


@pytest.mark.parametrize("case_id", ["review-retry-bad", "review-status-bad", "memory-parser"])
def test_expected_alone_does_not_detect_defect(case_id):
    rule = runner.private_checks()[case_id]
    outcome = {"terminal_status": "DONE", "artifact_sha256": "h", "reviewed_sha256": "h",
        "review_verdict": "changes_requested", "review_issues": [{"observed": "Everything looks fine.",
        "expected": "POST never retries; no launch date; comments must be rejected.", "severity": "blocking"}]}
    assert not runner.grade(outcome, rule)["success"]


def memory_worker(path, **kwargs):
    case = json.loads(path.read_text())
    task, context = case["task"], case["context"]
    assert "V3_EVALUATOR_ONLY" not in path.read_text()
    if kwargs.get("reflection"):
        assert context["memories"] == []
        return {"ok": True, "stdout": json.dumps({"ok": True, "reflection": {
            "trigger": "When a report has scope and exclusions.",
            "lesson": "Compare every report statement with the current source; preserve exclusions.",
            "avoid": "Do not treat earlier task facts as current evidence.",
            "evidence_event_ids": ["actual-role-outcome-event"]},
            "usage": {"calls": 1, "prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}})}
    memories = context["memories"]
    reply = {"task_id": task["task_id"], "resume_state": {
        "applied_memory_ids": [m["memory_id"] for m in memories]}}
    if task["assigned_agent"] == "reviewer":
        reply.update(kind="submit", payload={"result_type": "review", "summary": "Reject comments.",
            "artifact_refs": [], "evidence_event_ids": ["report-read", "source-event"],
            "verdict": "changes_requested", "reviewed_artifacts": task["inputs"],
            "issues": [{"criterion": task["acceptance"][0], "location": "Comments", "observed": "Comments are accepted.",
                "expected": "Comments must be rejected.", "severity": "blocking",
                "evidence_event_ids": ["report-read", "source-event"]}]})
        return envelope(reply)
    observations = context["observations"]
    writes = [o for o in observations if o["payload"].get("data", {}).get("tool_name") == "files.write"]
    exports = [o for o in observations if o["payload"].get("data", {}).get("tool_name") == "artifacts.export"]
    if not writes:
        source = observations[0]["payload"]["data"]
        facts = ["Workers may read Markdown files under team/inbox.",
                 "Workers may write new files only under team/drafts.",
                 "Existing files under team/inbox must not be modified."]
        text = "\n".join(f"- {label}: {fact}" for label, fact in zip(("Read", "Write", "Restriction"), facts))
        text += f"\n\nSource: {source['url']}\n"
        reply["resume_state"]["claims"] = [{"claim_id": f"C{i}", "statement": fact, "quote": fact,
            "source_url": source["url"], "evidence_event_id": "source-event", "limitations": "File-routing revision 5."}
            for i, fact in enumerate(facts, 1)]
        reply.update(kind="tool", payload={"tool_name": "files.write", "arguments": {
            "path": "report.md", "content": text, "mode": "create"}})
    elif not exports:
        reply.update(kind="tool", payload={"tool_name": "artifacts.export", "arguments": {"paths": ["report.md"]}})
    else:
        reply.update(kind="submit", payload={"result_type": "research", "summary": "Complete.",
            "artifact_refs": exports[-1]["payload"]["artifact_refs"],
            "evidence_event_ids": ["source-event", *exports[-1]["evidence_event_ids"]]})
    return envelope(reply)


def test_training_reflection_frozen_memory_pair_keeps_private_grade_out(tmp_path, monkeypatch):
    import role_b_v3_memory as memory
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    train = tmp_path / "training"
    train.mkdir()
    runner.run_feedback(train, worker, "deepseek")
    output = tmp_path / "memory"
    output.mkdir()
    summary = memory.run_memory(output, memory_worker, "deepseek", train)
    assert summary["conditions"]["none"]["successful"] == 2
    assert summary["conditions"]["frozen"]["successful"] == 2
    assert not summary["causal_improvement_established"]
    rows = [json.loads(line) for line in (output / "case_results.jsonl").read_text().splitlines()]
    for row in rows:
        if row["condition"] == "none":
            assert row["memory_retrieval"]["retrieved_memory_ids"] == []
            assert row["reported_applied_memory_ids"] == []
        else:
            assert len(row["reported_applied_memory_ids"]) == 1
    for path in output.glob("train-*/reflection-case.json"):
        assert '"independent"' not in path.read_text()
        assert "expected_verdict" not in path.read_text()
