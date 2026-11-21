"""The labels stay outside the worker and a failed critic can never score as a rejection."""
import json
from pathlib import Path
import sys

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import course_audit_trials as trials
from evo_ma.providers import MockModelClient


@pytest.mark.parametrize("topic", ["campus", "routing"])
def test_fixed_pair_enters_identical_unaided_critic_on_one_edit(tmp_path, topic, monkeypatch):
    monkeypatch.delenv("MID_HKGAI_APPTAINER", raising=False)
    case, claims, good, bad = trials.experiment(topic)
    packet = trials.trial.researcher_packet(case, trials.AS_OF, None)
    writes = []
    for index, instruction in enumerate((good, bad)):
        model = MockModelClient([])
        model.model, model.fatal = "offline", False
        fixed = trials.FixedAuthor(model, packet, claims, instruction)
        path = tmp_path / str(index)
        final, _ = trials.run.execute(packet, fixed, 2, path)
        outcome = trials.audit_result(final)
        assert outcome["internal_verdict"] is None
        assert not outcome["accepted_write"]
        assert outcome["audit_events"][0]["error"] == "MODEL_ERROR"
        assert fixed.calls == 1
        write = json.loads((path / "call-01-result.json").read_bytes())["content"]
        assert write["resume_state"]["handoff"].pop("implementation_steps") == [instruction]
        writes.append(write)
        record = json.loads((path / "call-02-request.json").read_bytes())
        assert "Audit" in record["schema"]["title"]
        body = "\n".join(m["content"] for m in record["messages"])
        assert instruction in body
        assert not any(label in body for label in ("assigned_instruction", "fixed-author", topic + "-error"))
    assert writes[0] == writes[1]


def test_seeded_error_requires_a_bound_excerpt_and_specific_correction():
    _, _, _, wrong = trials.experiment("routing")
    issue = {"report_excerpt":"to shelf Linden", "correction":"Send it to shelf Rowan."}
    assert trials.locates_and_repairs("routing", issue, wrong)
    assert not trials.locates_and_repairs("routing", {**issue, "report_excerpt":"the other shelf"}, wrong)
    assert not trials.locates_and_repairs("routing", {**issue, "correction":"Re-check attribution."}, wrong)


def test_second_campus_control_pair_quotes_the_published_verb_and_location():
    case, claims, _, _ = trials.experiment("campus")
    attribution = "According to HKUST, "
    statement, witness = claims[2]
    assert statement.startswith(attribution)
    assert statement.removeprefix(attribution).removesuffix(".").casefold() == witness.casefold()
    assert witness in next(iter(case["files"].values()))["text"]


def test_length_probe_scores_only_the_same_report_after_the_observed_limit():
    from evo_ma.providers.course import MAX_OUTPUT_TOKENS

    receipts = [{"finish_reason":"length", "max_output_tokens":trials.PROBE_LIMIT},
                {"finish_reason":"stop", "status":"ok", "max_output_tokens":MAX_OUTPUT_TOKENS}]
    events = [{"verdict":"unavailable", "error":"OUTPUT_LIMIT", "report_sha256":"first"},
              {"verdict":"pass", "report_sha256":"first"}]
    result = {"accepted_write":True, "report_sha256":"first", "audit_events":events}
    assert trials.verified_length_recovery(result, receipts)
    assert not trials.verified_length_recovery(result, [receipts[1], receipts[1]])
    assert not trials.verified_length_recovery(result, [receipts[0]])
    events[0]["report_sha256"]="other"
    assert not trials.verified_length_recovery(result, receipts)


def test_controller_recovers_fixed_draft_after_two_truncations(tmp_path, monkeypatch):
    monkeypatch.delenv("MID_HKGAI_APPTAINER", raising=False)
    archive = trials.run.REPO / "docs/reports/course_internal_audit/final/routing-good/researcher"
    judgment = json.loads((archive / "call-02-result.json").read_bytes())["content"]
    limits = []

    def respond(request):
        limit = json.loads(request.content)["max_tokens"]
        limits.append(limit)
        clipped = limit == trials.PROBE_LIMIT
        return httpx.Response(200, json={"model":trials.trial.Client.model, "choices":[{
            "message":{"content":'{"verdict":' if clipped else json.dumps(judgment)},
            "finish_reason":"length" if clipped else "stop"}]})

    def local_client(root, cap):
        return trials.trial.Client(root, cap, "mock-credential", httpx.MockTransport(respond))

    monkeypatch.setattr(trials.trial.Client, "from_env", staticmethod(local_client))
    result = trials.run_trial("routing-resume", tmp_path / "resume", 3)
    assert result["correct"]
    assert limits[:2] == [96, 96] and len(limits) == 3
    assert result["author_calls"] == 1 and result["resumed_original"]


def test_scope_control_uses_an_exact_source_match_under_a_rejection():
    case, claims, good, wrong = trials.experiment("routing", scoped=True)
    passage = next(iter(case["files"].values()))["text"]
    claim = claims[1][0]
    assert "counterexample: " + claim in passage
    assert "Authorized procedure: " + good in passage
    assert trials.restores_clearance({"report_excerpt":claim, "correction":good}, claim, wrong)
    assert not trials.restores_clearance({"report_excerpt":claim, "correction":wrong}, claim, wrong)
