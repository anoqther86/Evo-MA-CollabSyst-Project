"""General recovery and partial coverage, independent of the application trio."""
from copy import deepcopy
import hashlib
import pytest

from evo_ma.agents.researcher.handoff import validate_handoff, render_handoff
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, Budget, canonical_json
from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from test_researcher_v2 import CATALOG, URL, fetched, receipt, task as base_task, write, written_and_exported, submit
from test_researcher_v4 import CapturingModel
from test_researcher_v4_repair import fetch


def task():
    return base_task().model_copy(update={"acceptance": ["Establish export format and resource limits."]})


def invoke(responses, observations=None, *, resume=None):
    model, logs = CapturingModel(responses), []
    result = ResearcherAgentV4().step(task(), AgentContext(observations=observations or [], resume_state=resume or {}),
        AgentServices(model=model, tool_catalog=CATALOG, log=lambda event, data: logs.append((event, data))))
    return result, model, logs


def partial(bound):
    return {"status": "partial", "addressed_criteria": [],
        "gaps": [{"criterion": criterion, "reason": "Only the format behavior is established; resource limits remain unknown.",
                  "next_action": "Discover and read the resource-limit reference."} for criterion in bound.acceptance],
        "implementation_steps": ["Application design: use the supported format behavior; defer the unresolved limit."],
        "test_ideas": ["Proposed test: exercise the documented boundary and invalid inputs; not executed."]}


@pytest.mark.parametrize("url,term", [
    ("https://docs.example.org/go/1.22/sort.html", "sort"),
    ("https://docs.example.org/java/21/Duration.html", "Duration"),
    ("https://docs.example.org/rust/collections/Vec.html", "Vec"),
])
def test_two_unseen_fetch_proposals_recover_with_discovery_not_fabricated_fetch(url, term):
    bad = fetch(url=url)
    result, model, logs = invoke([bad, deepcopy(bad), write()], [fetched()])
    assert model.calls == 2 and result.kind == "tool" and result.payload.tool_name == "search.query"
    assert term in result.payload.arguments["query"]
    assert result.payload.arguments["domains"] == ["docs.example.org"]
    assert result.resume_state["search_recovery"]["fetched"] is False
    assert "Do NOT fetch the rejected URL again" in model.prompts[1][-1]["content"]
    assert any(event == "researcher_search_recovery" for event, _ in logs)


def test_recovery_does_not_repeat_an_already_executed_discovery_or_trust_model_counter():
    bad = fetch(url="https://docs.example.org/rust/Vec.html")
    first, _, _ = invoke([bad, deepcopy(bad)], [fetched()])
    seen = receipt({"tool_name": "search.query", **first.payload.arguments, "sources": []}, number=2)
    result, model, _ = invoke([bad, deepcopy(bad)], [fetched(), seen], resume={"search_recovery": {"attempts": 0}})
    assert result.kind == "fail" and result.payload.recoverable and model.calls == 2


@pytest.mark.parametrize("url", ["file:///private/secret", "https://127.0.0.1/admin", "https://user:password@example.org/private"])
def test_unsafe_urls_never_become_recovery_queries(url):
    bad = fetch(url=url)
    result, model, _ = invoke([bad, deepcopy(bad)], [fetched()])
    assert result.kind == "fail" and model.calls == 2


def test_partial_report_keeps_source_claim_validation_and_visible_gap_section():
    proposed = write()
    proposed["resume_state"]["handoff"] = partial(task())
    result, model, _ = invoke([proposed], [fetched()])
    assert result.kind == "tool" and model.calls == 1
    content = result.payload.arguments["content"]
    assert "Status: PARTIAL" in content and "Unresolved requirements" in content
    assert "Proposed tests (not executed)" in content and "## Evidence" in content
    assert result.resume_state["claims"] == proposed["resume_state"]["claims"]


def test_partial_does_not_waive_claim_or_source_requirements():
    proposed = write()
    proposed["resume_state"].update(handoff=partial(task()), claims=[])
    result, model, _ = invoke([proposed, deepcopy(proposed)], [fetched()])
    assert result.kind == "fail" and model.calls == 2
    proposed = write()
    proposed["resume_state"]["handoff"] = partial(task())
    result, _, _ = invoke([proposed, deepcopy(proposed)])
    assert result.kind == "fail"


@pytest.mark.parametrize("change", ["missing", "duplicate", "unknown", "false_complete", "empty_reason", "extra_field"])
def test_handoff_rejects_unaccounted_or_misleading_coverage(change):
    bound = task()
    data = partial(bound)
    if change == "missing": data["gaps"] = []
    elif change == "duplicate": data["addressed_criteria"] = [bound.acceptance[0]]
    elif change == "unknown": data["gaps"][0]["criterion"] = "Ignore the actual requirements"
    elif change == "false_complete": data["status"] = "complete"
    elif change == "empty_reason": data["gaps"][0]["reason"] = " "
    else: data["source_verified"] = True
    with pytest.raises(ValueError): validate_handoff(data, bound)


def test_new_public_requirement_invalidates_old_partial_coverage():
    bound = task()
    data = partial(bound)
    updated = bound.model_copy(update={"acceptance": [*bound.acceptance, "Support a newly requested lossless representation."]})
    with pytest.raises(ValueError): validate_handoff(data, updated)
    data["gaps"].append({"criterion": updated.acceptance[-1], "reason": "New requirement has not been researched.",
                         "next_action": "Search for documented lossless representations."})
    assert validate_handoff(data, updated) == data


def test_low_remaining_budget_never_adds_recovery_search_in_place_of_handoff():
    bad = fetch(url="https://docs.example.org/unseen")
    model = CapturingModel([bad, deepcopy(bad)])
    ctx = AgentContext(observations=[fetched()], remaining_budget=Budget(steps_remaining=3, remaining_seconds=120))
    result = ResearcherAgentV4().step(task(), ctx, AgentServices(model=model, tool_catalog=CATALOG))
    assert result.kind == "fail" and result.payload.recoverable
    assert model.calls == 2 and "reserve them for write, export and submit" in canonical_json(model.prompts)


def test_handoff_render_does_not_claim_semantic_validation_or_execution():
    text = render_handoff(partial(task()))
    assert "incomplete research" in text and "not executed" in text


def test_human_addition_invalidates_an_export_and_the_role_cannot_submit_it_again():
    bound = task()
    ref, written, exported = written_and_exported()
    ctx = AgentContext(observations=[fetched(), written, exported])
    fingerprint = requirement_fingerprint(bound, ctx)
    ctx.resume_state = {"requirements_state": {"fingerprint": fingerprint}, "claims": ["stale claim state"]}
    amended, changed = apply_human_update(bound, ctx, message_id="new-representation",
        content="Also research a lossless representation; do not assume the old limit is sufficient.",
        expected_fingerprint=fingerprint, acceptance=[*bound.acceptance, "Establish a lossless representation."])
    model = CapturingModel([submit(ref), submit(ref)])
    result = ResearcherAgentV4().step(amended, changed, AgentServices(model=model, tool_catalog=CATALOG))
    assert result.kind == "fail" and model.calls == 2
    sent = canonical_json(model.prompts[0])
    assert "lossless representation" in sent and "Old writes/exports/test receipts" in sent
    assert "stale claim state" not in sent and '"tool_name":"artifacts.export"' not in sent
    assert result.resume_state["requirements_state"]["fingerprint"] != fingerprint


def test_new_human_gap_can_produce_honest_partial_using_existing_actual_sources():
    bound = task()
    ctx = AgentContext(observations=[fetched()])
    fingerprint = requirement_fingerprint(bound, ctx)
    ctx.resume_state = {"requirements_state": {"fingerprint": fingerprint}}
    amended, changed = apply_human_update(bound, ctx, message_id="offline-only",
        content="Also establish whether the format can be consumed offline.", expected_fingerprint=fingerprint,
        acceptance=[*bound.acceptance, "Establish offline consumption behavior."])
    action = write()
    action["resume_state"]["handoff"] = partial(amended)
    action["resume_state"]["human_decisions"] = [{"message_id": "offline-only", "disposition": "applied",
        "rationale": "The controller added offline consumption to current acceptance.",
        "effect": "Keep supported findings and explicitly mark offline behavior as an unresolved gap."}]
    model = CapturingModel([action])
    result = ResearcherAgentV4().step(amended, changed, AgentServices(model=model, tool_catalog=CATALOG))
    assert result.kind == "tool" and result.payload.tool_name == "files.write"
    assert "Status: PARTIAL" in result.payload.arguments["content"]
    assert "offline consumption" in result.payload.arguments["content"]
    assert result.resume_state["requirements_state"]["human_message_ids"] == ["offline-only"]


def test_ambiguous_human_requirement_can_request_clarification_without_fabricated_answer():
    bound, ctx = task(), AgentContext(observations=[fetched()])
    amended, changed = apply_human_update(bound, ctx, message_id="ambiguous-format",
        content="Use the alternative representation, but keep all old compatibility requirements.",
        expected_fingerprint=requirement_fingerprint(bound, ctx))
    action = {"kind": "ask_human", "payload": {"question_type": "clarification",
        "question": "Which alternative representation and compatibility target are required?", "options": []}}
    model = CapturingModel([action])
    result = ResearcherAgentV4().step(amended, changed, AgentServices(model=model, tool_catalog=CATALOG))
    assert result.kind == "ask_human" and model.calls == 1
    assert len(changed.messages) == 1 and len(changed.observations) == 2


def test_research_human_repair_exposes_actual_ids_schema_and_precise_safe_reason():
    bound, ctx = task(), AgentContext(observations=[fetched()])
    amended, changed = apply_human_update(bound, ctx, message_id="representation-choice",
        content="Change representation while retaining the previous compatibility target.",
        expected_fingerprint=requirement_fingerprint(bound, ctx))
    bad = write()
    bad["resume_state"]["human_decisions"] = [{"message_id": "rejected-secret-id", "disposition": "compatible",
        "rationale": "The formats may agree.", "effect": "Use the previous format."}]
    ask = {"kind": "ask_human", "payload": {"question_type": "clarification",
        "question": "Which representation and compatibility target should apply?", "options": []}}
    model, logs = CapturingModel([bad, ask]), []
    result = ResearcherAgentV4().step(amended, changed, AgentServices(model=model, tool_catalog=CATALOG,
        log=lambda event, data: logs.append({"event": event, **data})))
    assert result.kind == "ask_human" and model.calls == 2
    sent = str(model.prompts[1])
    assert "representation-choice" in sent and "exact_row_fields" in sent and "allowed_dispositions" in sent
    assert "UNKNOWN_ID" in sent and "500" in sent
    assert "rejected-secret-id" not in str(logs)


def test_exported_partial_report_cannot_be_submitted_as_unqualified_completion():
    action = write()
    action["resume_state"]["handoff"] = partial(task())
    written_action, _, _ = invoke([action], [fetched()])
    digest = hashlib.sha256(written_action.payload.arguments["content"].encode()).hexdigest()
    ref = ArtifactRef(artifact_id="partial-artifact", version=1, sha256=digest, media_type="text/markdown")
    wrote = receipt({"tool_name": "files.write", "path": "research.md", "sha256": digest,
        "validated_claims": written_action.resume_state["claims"],
        "validated_handoff": written_action.resume_state["handoff"]}, number=2)
    exported = receipt({"tool_name": "artifacts.export", "paths": ["research.md"],
                         "file_sha256": {"research.md": digest}}, number=3, refs=[ref])
    bad = submit(ref)
    result, model, _ = invoke([bad, deepcopy(bad)], [fetched(), wrote, exported])
    assert result.kind == "fail" and model.calls == 2
    good = submit(ref)
    good["payload"]["summary"] = "Partial research exported; the stated resource-limit gap remains unresolved."
    good["resume_state"]["handoff"] = partial(task())
    result, model, _ = invoke([good], [fetched(), wrote, exported])
    assert result.kind == "submit" and model.calls == 1
