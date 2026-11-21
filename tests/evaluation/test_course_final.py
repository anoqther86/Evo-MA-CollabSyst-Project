import json
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import course_trial as trial
from evo_ma.agents.evidence import source_evidence
from evo_ma.contracts import AgentContext, Budget
from evo_ma.providers.course import Client, ENDPOINT, MODEL


def test_teacher_transport_counts_attempts_and_measures_cache(tmp_path):
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={"model":MODEL, "usage":{"prompt_tokens":100, "completion_tokens":8,
            "total_tokens":108, "prompt_tokens_details":{"cached_tokens":64}},
            "choices":[{"message":{"content":"{}"}, "finish_reason":"stop"}]})
    client = Client(tmp_path, 1, "test-course-credential", httpx.MockTransport(respond))
    assert client.generate_json([], {}, Budget()).ok
    assert not client.generate_json([], {}, Budget()).ok
    assert len(calls) == 1 and str(calls[0].url) == ENDPOINT
    assert json.loads(calls[0].content)["model"] == MODEL
    record = next((tmp_path / "provider").glob("*.json")).read_text()
    assert "test-course-credential" not in record and json.loads(record)["cache"]["cached_tokens"] == 64
    assert client.usage.total_tokens == 108


def test_final_inputs_prepare_without_any_fetch_or_control_leak(tmp_path):
    cases = trial.assessment_cases()
    for name, case in cases.items():
        packet = trial.researcher_packet(case, "2026-11-21", None)
        context = AgentContext.model_validate(packet["context"])
        assert len(source_evidence(context)) == len(case["files"]) + 1
        assert all(o.payload["data"]["tool_name"] == "task.material" for o in context.observations)
        if "draft" in case:
            root = tmp_path / name
            root.mkdir()
            artifact = trial.run.control_artifact(root, case)
            review = trial.review_packet(case, packet, "review-control", artifact)
            assert "expected_verdict" not in json.dumps(review)
            assert review["context"]["observations"][0]["payload"]["data"]["text"] == case["draft"]
        with pytest.raises(RuntimeError, match="web access"):
            trial.run.tool_receipt({"tool_name":"search.query", "arguments":{}}, case, None, 1)


def test_an_incomplete_audit_can_return_only_a_current_anchored_objection():
    from types import SimpleNamespace
    from evo_ma.agents.researcher.proposal_audit import _actionable_partial_review
    task = SimpleNamespace(acceptance=["Explain the procedure."], goal="")
    reply = SimpleNamespace(payload=SimpleNamespace(arguments={"content":"A visitor receives a locker."}))
    row = {"criterion":task.acceptance[0], "assessment":"revise", "coverage":"unresolved",
           "rationale":"The decision rule is missing."}
    issue = {"criterion":task.acceptance[0], "report_excerpt":"A visitor receives a locker.",
             "problem":"No selection rule.", "correction":"State the eligibility rule.",
             "counterexample_or_check":"What happens if every locker is occupied?"}
    audit = {"verdict":"revise","criterion_checks":[row],"issues":[issue]}
    assert _actionable_partial_review(audit, reply, task)["verdict"] == "revise"
    assert _actionable_partial_review({**audit,"verdict":"pass"}, reply, task) is None
    assert _actionable_partial_review({**audit,"issues":[{**issue,"report_excerpt":"Another report."}]}, reply, task) is None
    assert _actionable_partial_review({**audit,"criterion_checks":[{**row,"assessment":"supported"}]}, reply, task) is None


def test_local_coverage_label_requires_an_explicit_valid_criterion_partition():
    from types import SimpleNamespace
    from evo_ma.agents.local_materials import local_handoff
    from evo_ma.agents.researcher.handoff import HandoffError, validate_handoff
    task = SimpleNamespace(acceptance=["Explain."], goal="")
    raw = {"addressed_criteria":["Explain."],"gaps":[],"implementation_steps":[],"test_ideas":[]}
    assert validate_handoff(local_handoff(raw), task)["status"] == "complete"
    for invalid in ({**raw, "status":"partial"}, {**raw, "addressed_criteria":[]}):
        with pytest.raises(HandoffError):
            validate_handoff(local_handoff(invalid), task)
