"""Independent offline checks for audited report receipts in the v4.2 wrapper."""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import evaluate_research_recovery_v42 as recovery
from evo_ma.agents.researcher.proposal_audit import AUDIT_VERSION


@pytest.fixture
def run(tmp_path, monkeypatch):
    application = recovery.application
    root = tmp_path / "reports"
    root.mkdir()
    monkeypatch.setattr(application, "ROOT", root)
    monkeypatch.setattr(application, "execute", lambda *a, **k: pytest.fail("Offline test must never call a provider"))
    runner = recovery.ResearchRecoveryRun(recovery._old_cases()["app-json-config"], root / "role")
    runner.steps = 1
    source = application.old.receipt("fixture-source", {
        "tool_name": "search.fetch", "status": "fetched", "source_id": "fixture-json",
        "url": "https://docs.python.org/3.11/library/json.html",
        "text": "JSONDecodeError is a subclass of ValueError.", "source_origin": "synthetic_fixture_snapshot",
    })
    runner.context["observations"].append(application.old.observe(source, "fixture-source-event"))
    return runner


def write_action(run):
    quote = "JSONDecodeError is a subclass of ValueError."
    url = "https://docs.python.org/3.11/library/json.html"
    content = quote + "\n\nSource: " + url
    handoff = {
        "status": "partial", "addressed_criteria": run.task["acceptance"][:1],
        "gaps": [{"criterion": item, "reason": "Missing source evidence.", "next_action": "Read relevant documentation."}
                 for item in run.task["acceptance"][1:]],
        "implementation_steps": ["Handle decoder exceptions according to the application contract."],
        "test_ideas": ["Check invalid input; this test idea has not been executed."],
    }
    stamp = {
        "verdict": "pass", "critic_version": AUDIT_VERSION,
        "report_sha256": recovery.application.old.digest(content.encode("utf-8")),
        "requirements_fingerprint": run.fingerprint(), "source_fingerprint": "a" * 64,
    }
    return {
        "payload": {"tool_name": "files.write", "arguments": {"path": "report.md", "mode": "create", "content": content}},
        "resume_state": {"proposal_audit": stamp, "handoff": handoff, "claims": [{
            "claim_id": "C1", "statement": quote, "source_url": url, "quote": quote,
            "evidence_event_id": "fixture-source-event", "limitations": "Only this decoder exception fact is supported.",
        }]},
    }


def test_successful_actual_write_records_audit_for_exact_report_and_requirements(run):
    action = write_action(run)
    run.tools(action)
    receipt = run.context["observations"][-1]["payload"]
    saved_receipt = recovery.application.old.read_json(run.directory / "step-01-tool.json")
    assert receipt == saved_receipt and receipt["ok"]
    assert receipt["data"]["validated_proposal_audit"] == action["resume_state"]["proposal_audit"]
    assert receipt["data"]["sha256"] == recovery.application.old.digest(run.report_bytes())
    assert receipt["data"]["requirements_fingerprint"] == run.fingerprint()
    action["resume_state"]["proposal_audit"]["verdict"] = "revise"
    assert receipt["data"]["validated_proposal_audit"]["verdict"] == "pass"


@pytest.mark.parametrize("field,value", [
    ("verdict", "revise"),
    ("report_sha256", "b" * 64),
    ("requirements_fingerprint", "c" * 64),
    ("critic_version", "obsolete-version"),
    ("source_fingerprint", "short"),
])
def test_unbound_or_rejected_stamp_never_executes_file_write(run, field, value):
    action = write_action(run)
    action["resume_state"]["proposal_audit"][field] = value
    before = deepcopy(run.context["observations"])
    with pytest.raises(ValueError, match="Audit acceptance"):
        run.tools(action)
    assert not run.report_path.exists()
    assert run.context["observations"] == before


def test_missing_audit_is_not_promoted_to_a_trusted_tool_receipt(run):
    action = write_action(run)
    action["resume_state"].pop("proposal_audit")
    with pytest.raises(ValueError, match="acceptance stamp"):
        run.tools(action)
    assert not run.report_path.exists()


def test_failed_actual_update_does_not_publish_successful_audit_receipt(run):
    initial = write_action(run)
    run.tools(initial)
    before = run.report_bytes()
    run.steps = 2
    stale_update = write_action(run)
    stale_update["payload"]["arguments"].update(mode="update", expected_sha256="0" * 64)
    run.tools(stale_update)
    receipt = run.context["observations"][-1]["payload"]
    assert not receipt["ok"]
    assert "validated_proposal_audit" not in receipt["data"]
    assert run.report_bytes() == before


def test_mutation_between_accepted_action_and_actual_write_is_detected(run, monkeypatch):
    action = write_action(run)
    original_tools = recovery.application.ApplicationRun.tools

    def changing_tools(self, reply):
        original_tools(self, reply)
        self.report_path.write_text("Concurrent changed bytes", encoding="utf-8")

    monkeypatch.setattr(recovery.application.ApplicationRun, "tools", changing_tools)
    with pytest.raises(ValueError, match="Written bytes differ"):
        run.tools(action)
    assert "validated_proposal_audit" not in run.context["observations"][-1]["payload"]["data"]


def test_optional_transfer_case_does_not_replace_original_public_cases():
    originals = recovery._old_cases()
    combined = recovery.cases()
    assert all(combined[key] == value for key, value in originals.items())
    assert combined["research-java-file-stream"]["language"] == "Java 17"


def test_research_projection_does_not_receive_private_rubric_or_counterexamples(run):
    import json
    projected = json.dumps({"task": run.task, "context": run.context})
    assert "semantic_rubric" not in projected
    assert "counterexamples.py" not in projected
    assert "sqlite_context_only_autocommit" not in projected
