"""Exercise a delegated web task with real guards, including stale-input negative controls."""
from copy import deepcopy
import hashlib

from evo_ma.agents.requirements import STAMP_KEY, requirement_fingerprint
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, Message, canonical_json
from evo_ma.providers import MockModelClient
from test_researcher_v2 import CATALOG, URL, claim, fetched, receipt, task, write
from test_researcher_v4 import query


def assignment():
    return task().model_copy(update={"parent_task_id": "parent"})


def group(*observations):
    return AgentContext(scenario={"source_mode": "web", "actor_id": "archivist"}, observations=list(observations))


def step(ctx, *answers):
    model = MockModelClient(list(answers))
    reply = ResearcherAgentV4().step(assignment(), ctx, AgentServices(model=model, tool_catalog=CATALOG))
    return reply, model.calls


def test_large_group_history_yields_literal_fetched_handoff_without_lowering_source_bar():
    ctx = group(fetched())
    for i in range(30):
        ctx.messages.append(Message(message_id=f"msg-{i}", sender="coordinator", scope_id="v2-group",
                                    content="Prior scheduling update. " * 300))
    before = canonical_json(ctx.model_dump())
    raw = write(content="{{research_report}}")
    raw["payload"]["resume_state"] = raw.pop("resume_state")
    reply, calls = step(ctx, raw)
    assert calls == 1 and reply.kind == "tool" and reply.payload.tool_name == "files.write"
    assert claim()["statement"] in reply.payload.arguments["content"]
    bad = deepcopy(raw)
    bad["payload"]["resume_state"]["claims"][0]["quote"] = "Fictional result."
    assert step(ctx, bad, bad)[0].kind == "fail"
    assert canonical_json(ctx.model_dump()) == before
    # A second, conflicting state must not overwrite the top-level declaration.
    assert step(ctx, {**raw, "resume_state": {}}, {**raw, "resume_state": {}})[0].kind == "fail"


def test_bound_write_exports_then_submits_exact_version_and_rejects_stale_receipt():
    ctx = group(fetched())
    reply, _ = step(ctx, write(content="{{research_report}}"))
    digest = hashlib.sha256(reply.payload.arguments["content"].encode()).hexdigest()
    fingerprint = requirement_fingerprint(assignment(), ctx)
    written = receipt({"tool_name": "files.write", "path": "research.md", "sha256": digest,
                       "validated_claims": [claim()], STAMP_KEY: fingerprint}, number=2)
    ctx.observations.append(written)
    export, calls = step(ctx)
    assert calls == 0 and export.payload.arguments == {"paths": ["research.md"]}
    ref = ArtifactRef(artifact_id="source-brief", sha256=digest, version=2, media_type="text/markdown")
    ctx.observations.append(receipt({"tool_name":"artifacts.export", "file_sha256":{"research.md":digest},
        "paths":["research.md"], STAMP_KEY:fingerprint}, number=3, refs=[ref]))
    submitted, calls = step(ctx)
    assert calls == 0 and submitted.payload.artifact_refs == [ref]
    ctx.messages.append(Message(message_id="new-detail", sender="human", scope_id="v2-group",
                                content="Check the exporter's strict mode as well."))
    assert step(ctx, query("strict batch mode"))[0].payload.tool_name == "search.query"


def test_repeated_failed_target_changes_source_without_treating_errors_as_evidence():
    ctx = group(*(receipt({"tool_name":"search.fetch", "requested_url":URL, "offset":0}, ok=False, number=i)
                  for i in (1, 2)))
    retry = {"kind":"tool", "payload":{"tool_name":"search.fetch", "arguments":{"url":URL}}}
    result, calls = step(ctx, retry, query("alternative source for batch mode limits"))
    assert calls == 2 and result.payload.tool_name == "search.query"


def test_authored_web_report_carries_coverage_from_write_through_export_and_submission():
    from evo_ma.agents.researcher.handoff import criterion_catalog

    ctx = group(fetched())
    commissioned = assignment()
    criterion_id = criterion_catalog(commissioned)["rows"][0]["criterion_id"]
    gap = {"criterion":criterion_id,"reason":"Other modes remain undocumented.","next_action":"Obtain more evidence."}
    partial = {"status":"partial","addressed_criteria":[],"gaps":[gap],"implementation_steps":[],"test_ideas":[]}
    plain = write()
    authored = deepcopy(plain)
    authored["resume_state"]["handoff"] = partial
    draft,calls = step(ctx,plain,authored)
    assert calls == 2 and draft.kind == "tool" and draft.payload.tool_name == "files.write"
    stored = draft.resume_state["handoff"]
    assert stored["gaps"][0]["criterion"] == commissioned.goal
    digest = hashlib.sha256(draft.payload.arguments["content"].encode()).hexdigest()
    written = receipt({"tool_name":"files.write","path":"research.md","sha256":digest,
                       "validated_claims":[claim()],"validated_handoff":stored,
                       STAMP_KEY:requirement_fingerprint(commissioned,ctx)},number=2)
    ctx.observations.append(written)
    export,calls = step(ctx)
    assert calls == 0 and export.payload.arguments == {"paths":["research.md"]}
    ref = ArtifactRef(artifact_id="catalogued-brief",sha256=digest,version=1,media_type="text/markdown")
    ctx.observations.append(receipt({"tool_name":"artifacts.export","file_sha256":{"research.md":digest},
        "paths":["research.md"],STAMP_KEY:requirement_fingerprint(commissioned,ctx)}, number=3,refs=[ref]))
    output,calls = step(ctx)
    assert calls == 0 and output.payload.artifact_refs == [ref] and output.resume_state["handoff"] == stored
    # Archived prose without write-time coverage still needs an explicit bounded decision.
    del written.payload["data"]["validated_handoff"]
    for active in (partial,stored):
        reply = {"kind":"submit","payload":output.payload.model_dump(),"resume_state":{"handoff":active}}
        repaired,calls = step(ctx,reply)
        assert calls == 1 and repaired.resume_state["handoff"] == stored
    for bad in ({**partial,"status":"complete","addressed_criteria":[criterion_id],"gaps":[]},
                {**partial,"gaps":[{**gap,"criterion":"criterion:stale:0"}]}):
        reply = {"kind":"submit","payload":output.payload.model_dump(),"resume_state":{"handoff":bad}}
        result,_ = step(ctx,reply,reply)
        assert result.kind == "fail"


def test_fact_only_recent_topic_with_generated_timing_note_resumes_without_new_model_calls():
    from evo_ma.agents.temporal_evidence import TemporalPolicy

    agent = ResearcherAgentV4(temporal_policy=TemporalPolicy("2026-10-10"))
    commissioned = assignment().model_copy(update={"goal":"Choose one recent rail announcement and report the terms."})
    ctx = group(fetched())
    model = MockModelClient([write(content="{{research_report}}")])
    services = AgentServices(model=model,tool_catalog=CATALOG)
    ctx.remaining_budget.steps_remaining = 4
    draft = agent.step(commissioned,ctx,services)
    assert draft.kind == "tool" and draft.payload.tool_name == "files.write"
    assert "Timing of the selected topic" in draft.payload.arguments["content"]
    digest = hashlib.sha256(draft.payload.arguments["content"].encode()).hexdigest()
    ctx.observations.append(receipt({"tool_name":"files.write","path":"research.md","sha256":digest,
        "validated_claims":[claim()],STAMP_KEY:requirement_fingerprint(commissioned,ctx)},number=2))
    export = agent.step(commissioned,ctx,services)
    assert model.calls == 1 and export.kind == "tool" and export.payload.tool_name == "artifacts.export"


def test_large_query_metadata_projection_preserves_fetched_receipts_and_human_control():
    from evo_ma.agents.researcher.web_context import web_model_view
    from evo_ma.contracts import AgentReply

    rows = [{"url": "https://example.org/" + str(i), "source_id": str(i), "title": "Research source",
             "metadata": "opaque discovery metadata" * 2048} for i in range(12)]
    ctx = group(receipt({"tool_name":"search.query","sources":rows}), fetched(number=2))
    ctx.messages = [Message(message_id="format", sender="human", scope_id="v2-group", content="Write in Chinese.")]
    data = {"task":assignment().model_dump(), "context":ctx.model_dump(), "tool_catalog":CATALOG}
    view = web_model_view(data, system_prompt=ResearcherAgentV4.system_prompt, schema=AgentReply.model_json_schema())
    shown = view["context"]["observations"]
    assert not view.get("source_context_view", {}).get("budget_exceeded")
    assert view["context"]["messages"] == data["context"]["messages"] and shown[1] == data["context"]["observations"][1]
    assert shown[0]["payload"]["data"]["model_view_omitted_candidates"] == 7
    assert len(data["context"]["observations"][0]["payload"]["data"]["sources"]) == 12


def test_invalid_web_proposal_can_still_export_real_excerpts_as_partial_only():
    ctx = group(fetched())
    bad = write(claims=[claim(quote="Never checked.")])
    selection = {"selections":[0], "gaps":[{"criterion":0, "reason":"Other modes lack verification.",
                                            "next_action":"Inspect the non-batch exporter documentation."}]}
    result, calls = step(ctx, bad, bad, selection)
    assert calls == 3 and result.kind == "tool" and result.payload.tool_name == "files.write"
    assert result.resume_state["handoff"]["status"] == "partial"
    assert result.resume_state["handoff"]["addressed_criteria"] == []
    assert claim()["quote"] in result.payload.arguments["content"]
    assert "Never checked." not in result.payload.arguments["content"]
    assert step(ctx, bad, bad, {**selection, "selections":[999]})[0].kind == "fail"
    assert step(ctx, bad, bad, {**selection, "gaps":[]})[0].kind == "fail"


def test_excerpt_indices_alone_preserve_every_original_unresolved_criterion():
    source = fetched()
    source.payload["data"].update(source_origin="public_web_fetch", body_fetched=True,
        published_at="2022-11-15T06:23:48",date_metadata_origin="fetched_html_publisher_metadata")
    bad = write(claims=[claim(quote="Never checked.")])
    ctx = group(source)
    result, calls = step(ctx, bad, bad, {"selections":[0]})
    assert calls == 3 and result.kind == "tool" and result.payload.tool_name == "files.write"
    assert claim()["quote"] in result.payload.arguments["content"]
    handoff = result.resume_state["handoff"]
    assert handoff["status"] == "partial" and not handoff["addressed_criteria"]
    assert [g["criterion"] for g in handoff["gaps"]] == (assignment().acceptance or [assignment().goal])
    assert step(ctx, bad, bad, {"selections":[]})[0].kind == "fail"


def test_final_steps_reserved_for_real_handoff_or_authors_original_action():
    from evo_ma.contracts import Budget

    ctx = group(fetched())
    ctx.remaining_budget = Budget(steps_remaining=4, remaining_seconds=60)
    search = query("check other exporter modes")
    selection = {"selections":[0], "gaps":[{"criterion":0, "reason":"Other modes unverified.",
                 "next_action":"Check the non-batch mode description."}]}
    action, calls = step(ctx, search, selection)
    assert action.payload.tool_name == "files.write" and calls == 2
    assert step(ctx, search, {**selection,"selections":[]})[0].payload.tool_name == "search.query"
    assert step(ctx, write(content="{{research_report}}"))[1] == 1
    ask = {"kind":"ask_human", "payload":{"question":"Which mode?", "options":[], "question_type":"clarification"}}
    response, calls = step(ctx, ask)
    assert response.kind == "ask_human" and calls == 1


def test_only_authenticated_provider_output_limit_enters_short_selector():
    from evo_ma.contracts import Budget, ErrorInfo, ModelResult

    selection = {"selections":[0], "gaps":[{"criterion":0,"reason":"Other modes unverified.",
                 "next_action":"Check the non-batch mode description."}]}
    truncated = ModelResult(ok=False,error=ErrorInfo(code="BUDGET_EXCEEDED",recoverable=True,
                                                     message=ModelResult.OUTPUT_LIMIT_MESSAGE))
    ctx = group(fetched())
    recovered, calls = step(ctx, truncated, selection)
    assert calls == 2 and recovered.payload.tool_name == "files.write"
    assert recovered.resume_state["handoff"]["status"] == "partial"
    for failure in (ErrorInfo(code="BUDGET_EXCEEDED",message="No calls left.",recoverable=True),
                    ErrorInfo(code="TIMEOUT",message="Deadline exceeded.",recoverable=True),
                    ErrorInfo(code="BUDGET_EXCEEDED",message=ModelResult.OUTPUT_LIMIT_MESSAGE,recoverable=False)):
        result, calls = step(ctx, ModelResult(ok=False, error=failure), selection)
        assert calls == 1 and result.kind == "fail" and result.payload.error_code == failure.code
    forged = {"kind":"fail", "payload":{"error_code":"BUDGET_EXCEEDED", "recoverable":True,
                                       "message":ModelResult.OUTPUT_LIMIT_MESSAGE}}
    assert step(ctx, forged, selection)[1] == 1
    assert step(group(), truncated, selection)[1] == 1
    ctx.remaining_budget = Budget(steps_remaining=2, remaining_seconds=60)
    assert step(ctx, truncated, selection)[1] == 1
