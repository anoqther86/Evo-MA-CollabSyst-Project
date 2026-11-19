"""Audit-only replay binds actual writes and never runs an author or tool."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import evaluate_research_proposal_v42 as replay
import evaluate_research_recovery_v42 as recovery
import run_role_b as launcher
from evo_ma.contracts import AgentContext, ModelResult, ModelUsage, Observation, TaskInput, ToolResult


def public_candidate():
    text = "Batch mode accepts 4 records."
    task = TaskInput(task_id="research-task", run_id="run", assigned_agent="researcher", scope_id="group:research",
        goal="Summarize batch behavior.", acceptance=["Describe batch mode."])
    source = ToolResult(request_id="source", ok=True, data={"tool_name": "search.fetch", "source_id": "source",
        "status": "fetched", "url": "https://docs.example.org/batch", "text": text})
    context = AgentContext(observations=[Observation(request_id="source", type="tool", status="success",
        payload=source.model_dump(mode="json"), evidence_event_ids=["source-event"])])
    proposal = {"task_id": task.task_id, "kind": "tool", "payload": {"tool_name": "files.write",
        "arguments": {"path": "report.md", "mode": "create", "content": text}}, "resume_state": {"claims": [{
        "claim_id": "C1", "statement": text, "quote": text, "source_url": "https://docs.example.org/batch",
        "evidence_event_id": "source-event", "limitations": "Batch mode only."}]}}
    return {"task": task.model_dump(mode="json"), "context": context.model_dump(mode="json"), "proposal": proposal}


@pytest.mark.parametrize("provider_ok", [True, False])
def test_worker_makes_one_critic_call_on_fixed_profile_without_author_tools_or_private_answer(tmp_path, monkeypatch, capsys, provider_ok):
    from evo_ma.agents.researcher.proposal_audit import AXES
    from evo_ma.providers import profiles
    from evo_ma.agents.researcher import ResearcherAgentV4
    data = public_candidate()
    data["private_rubric"] = "SECRET_HIDDEN_ORACLE"
    source = tmp_path / "candidate.json"
    source.write_text(json.dumps(data), encoding="utf-8")
    original_path = Path
    monkeypatch.setattr(replay, "Path", lambda value: source if value == "/input/candidate.json" else original_path(value))
    monkeypatch.setenv("EVO_LLM_API_KEY", "fake-key-only-in-environment")
    monkeypatch.setattr(ResearcherAgentV4, "step", lambda *a, **k: pytest.fail("An audit-only replay cannot call the author"))
    calls, startup = [], []
    judgment = {"verdict": "pass", "claim_checks": [{"claim_id": "C1", "assessment": "supported",
        "quote_coverage": "complete", "support_excerpt": data["proposal"]["resume_state"]["claims"][0]["quote"],
        "uncovered_excerpt": None, "quote_compatible_counterexample": None,
        "assertion_checks": [{"statement_part": data["proposal"]["resume_state"]["claims"][0]["statement"],
            "assessment": "supported", "quote_excerpt": data["proposal"]["resume_state"]["claims"][0]["quote"],
            "rationale": "The exact statement is explicitly present in its own quote."}],
        "rationale": "The quote supports this condition."}],
        "step_checks": [], "criterion_checks": [{"criterion": data["task"]["acceptance"][0], "assessment": "supported", "coverage": "addressed", "rationale": "The reported condition is explicit."}],
        "report_checks": [{"axis": axis, "assessment": "supported", "rationale": "The bounded fact is preserved."} for axis in AXES], "issues": []}
    class Client:
        usage = ModelUsage()
        cache_usage = []
        def generate_json(self, messages, schema, budget):
            calls.append(deepcopy(messages))
            self.usage = ModelUsage(calls=1)
            if provider_ok:
                return ModelResult(ok=True, content=judgment, usage=self.usage)
            return ModelResult(ok=False, error={"code": "MODEL_ERROR", "message": "Synthetic unavailable response."}, usage=self.usage)
    def build(profile, environment, control):
        startup.append((profile.provider, profile.agent_version, profile.budget_profile, profile.limits.max_calls, str(control)))
        return Client()
    monkeypatch.setattr(profiles, "build_client", build)
    before = source.read_bytes()
    assert replay.worker() == 0
    output = capsys.readouterr().out
    result = json.loads(output)
    assert len(calls) == 1 and result["usage"]["calls"] == 1
    assert startup == [("deepseek", "v4", "research-recovery-v42", 50, "/control")]
    assert result["status"] == ("accepted" if provider_ok else "unavailable")
    assert result["mode"] == "audit_only" and result["role_completed"] is False
    assert "SECRET_HIDDEN_ORACLE" not in str(calls) and "fake-key-only-in-environment" not in str(calls)
    assert "fake-key-only-in-environment" not in output and source.read_bytes() == before
    assert not (tmp_path / "report.md").exists()


@pytest.fixture
def saved(tmp_path, monkeypatch):
    app = recovery.application
    root = tmp_path / "reports"
    role = root / "original/role"
    role.mkdir(parents=True)
    data = public_candidate()
    content = data["proposal"]["payload"]["arguments"]["content"]
    receipt = ToolResult(request_id="write-1", ok=True, data={"tool_name": "files.write", "path": "report.md",
        "sha256": hashlib.sha256(content.encode()).hexdigest()}).model_dump(mode="json")
    app.old.write_json(role / "step-01-case.json", {key: data[key] for key in ("task", "context")})
    app.old.write_json(role / "step-01-result.json", {"ok": True, "status": "OK", "exit_code": 0, "truncated": False,
        "stdout": json.dumps({"ok": True, "reply": data["proposal"]})})
    app.old.write_json(role / "step-01-tool.json", receipt)
    app.old.write_json(role / "checkpoint.json", {"state": {"context": {"observations": [{"type": "tool",
        "status": "success", "request_id": "write-1", "payload": deepcopy(receipt)}]}}})
    app.old.write_json(role.parent / "manifest.json", {"freeze_status": "verified_unchanged", "freeze": {"image_sha256": "a" * 64}})
    ledger = tmp_path / "control/research-recovery-v42-pro.json"
    ledger.parent.mkdir()
    app.old.write_json(ledger, {"version": 1, "calls": []})
    monkeypatch.setattr(app, "ROOT", root)
    monkeypatch.setattr(recovery, "configure", lambda: None)
    monkeypatch.setattr(recovery, "LEDGER", ledger)
    monkeypatch.setattr(recovery, "IMAGE", tmp_path / "fixed-r2.sif")
    monkeypatch.setattr(recovery, "frozen_state", lambda: {"image_sha256": "b" * 64, "files": {}})
    monkeypatch.setattr(launcher, "_inside_root", lambda value: value)
    monkeypatch.setattr(launcher, "launcher_environment", lambda real, provider: {"APPTAINERENV_EVO_LLM_API_KEY": "synthetic-key"})
    captured = []
    def capture(command, environment, **kwargs):
        captured.append((command, environment, kwargs))
        return {"ok": True, "status": "OK", "exit_code": 0, "truncated": False,
            "stdout": json.dumps({"mode": "audit_only", "role_completed": False, "status": "accepted", "usage": {"calls": 1}})}
    monkeypatch.setattr(launcher, "capture_bounded", capture)
    return app, role, root / "replay", captured


def invoke(saved):
    _, role, output, _ = saved
    return replay.main(["--role-directory", str(role), "--step", "1", "--output", str(output)])


def test_controller_mounts_only_original_public_candidate_and_fixed_worker_and_ledger(saved):
    app, role, output, captured = saved
    original = {path: path.read_bytes() for path in role.rglob("*") if path.is_file()}
    assert invoke(saved) == 0
    assert len(captured) == 1
    command, environment, options = captured[0]
    assert command[-5:] == [str(recovery.IMAGE), "python", "-I", "/input/audit.py", "--worker"]
    assert f"{output / 'input'}:/input:ro" in command and f"{recovery.LEDGER.parent}:/control:rw" in command
    assert "synthetic-key" not in str(command) and environment["APPTAINERENV_EVO_LLM_API_KEY"] == "synthetic-key"
    assert options["timeout"] == 75
    candidate = app.old.read_json(output / "input/candidate.json")
    assert set(candidate) == {"task", "context", "proposal"}
    assert candidate["proposal"]["payload"]["arguments"]["content"] == public_candidate()["proposal"]["payload"]["arguments"]["content"]
    assert all(path.read_bytes() == content for path, content in original.items())


@pytest.mark.parametrize("fault", ["hash", "tool", "path", "missing_witness", "request_id", "unverified"])
def test_wrong_original_report_or_unwitnessed_receipt_stops_before_launch(saved, fault):
    app, role, _, captured = saved
    if fault == "unverified":
        app.old.write_json(role.parent / "manifest.json", {"freeze_status": "pending"})
    elif fault == "missing_witness":
        app.old.write_json(role / "checkpoint.json", {"state": {"context": {"observations": []}}})
    else:
        receipt = app.old.read_json(role / "step-01-tool.json")
        if fault == "request_id":
            receipt["request_id"] = "different-write"
        else:
            receipt["data"][{"hash": "sha256", "tool": "tool_name", "path": "path"}[fault]] = "wrong"
        app.old.write_json(role / "step-01-tool.json", receipt)
    with pytest.raises(ValueError):
        invoke(saved)
    assert not captured


@pytest.mark.parametrize("fault", ["failed", "timeout", "truncated", "wrong_mode", "role_completed"])
def test_failed_or_non_audit_envelope_cannot_publish_an_accepted_judgment(saved, monkeypatch, fault):
    app, _, output, _ = saved
    result = {"ok": True, "status": "OK", "exit_code": 0, "truncated": False}
    body = {"mode": "audit_only", "role_completed": False, "status": "accepted"}
    if fault == "failed": result.update(ok=False, status="FAILED", exit_code=1)
    elif fault == "timeout": result.update(ok=False, status="TIMEOUT")
    elif fault == "truncated": result["truncated"] = True
    elif fault == "wrong_mode": body["mode"] = "full_task"
    else: body["role_completed"] = True
    result["stdout"] = json.dumps(body)
    monkeypatch.setattr(launcher, "capture_bounded", lambda *a, **k: result)
    assert invoke(saved) == 0
    assert app.old.read_json(output / "outcome.json")["status"] == "worker_failed"
