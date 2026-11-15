"""Source prompt excerpts never replace full current code or source provenance."""
from copy import deepcopy

from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.reviewer.code_review import CodeReviewer
from evo_ma.contracts import AgentServices, Observation, canonical_json
from test_citation_repair import CapturingModel
from test_reviewer_v4_code import fixture, invoke


def source_context(ctx):
    text = "Slices preserve sequence order.\n" + ("irrelevant-material " * 9000) + "Terminal sentinel is explicit."
    ctx.observations.append(Observation.model_validate({"request_id": "fetch", "type": "tool", "status": "success",
        "evidence_event_ids": ["source"], "payload": {"request_id": "fetch", "ok": True, "artifact_refs": [],
        "data": {"tool_name": "search.fetch", "url": "https://docs.python.org/3/library/stdtypes.html",
            "status": "fetched", "text": text, "readable_scope": "full"}}}))
    return text


def api_reply(good, quote="Slices preserve sequence order."):
    reply = deepcopy(good)
    reply["payload"]["evidence_event_ids"].append("source")
    reply["resume_state"]["api_checks"] = [{"claim": "A slice preserves input order.",
        "code_excerpt": "items[start:start + size]", "source_request_id": "fetch", "quote": quote,
        "assessment": "supported", "reason": "The displayed API passage establishes the bounded sequence property."}]
    return reply


def test_large_source_only_prompt_view_preserves_original_receipts_and_code():
    task, ctx, good = fixture()
    text = source_context(ctx)
    original = ctx.model_dump(mode="json")
    result, model, _ = invoke([api_reply(good)], task=task, ctx=ctx)
    assert result.payload.verdict == "pass" and model.calls == 1
    prompt = "\n".join(m["content"] for m in model.prompts[0])
    assert "model_view_passages" in prompt and "omitted text was not inspected" in prompt
    assert "Slices preserve sequence order." in prompt and "Terminal sentinel is explicit." not in prompt
    assert len(prompt.encode()) < 110000
    assert ctx.model_dump(mode="json") == original and ctx.observations[-1].payload["data"]["text"] == text
    assert "items[start:start + size]" in prompt and task.inputs[0].sha256 in prompt


def test_quote_in_original_but_omitted_from_model_view_requires_fetch():
    task, ctx, good = fixture()
    source_context(ctx)
    hidden = api_reply(good, "Terminal sentinel is explicit.")
    result, model, _ = invoke([hidden, hidden], task=task, ctx=ctx)
    assert result.payload.verdict == "blocked" and model.calls == 2
    assert result.resume_state["review_validation"]["code"] == "CODE_API_VIEW"
    assert "Fetch the relevant source window" in result.payload.summary


def test_fabricated_projection_does_not_override_original_source_guard(monkeypatch):
    from evo_ma.agents import source_context as projection
    task, ctx, good = fixture()
    source_context(ctx)
    real_view = projection.source_model_view
    def altered(data, **kwargs):
        result = real_view(data, **kwargs)
        result["context"]["observations"][-1]["payload"]["data"]["model_view_passages"] = [
            {"text": "Fabricated statement absent from source.", "field": "text", "start_offset": 0, "end_offset": 39}]
        return result
    monkeypatch.setattr(projection, "source_model_view", altered)
    bad = api_reply(good, "Fabricated statement absent from source.")
    result, model, _ = invoke([bad, bad], task=task, ctx=ctx)
    assert result.payload.verdict == "blocked" and model.calls == 2
    assert result.resume_state["review_validation"]["code"] == "CODE_API"


def test_split_passages_cannot_be_joined_into_a_source_quote(monkeypatch):
    from evo_ma.agents import source_context as projection
    task, ctx, good = fixture()
    source_context(ctx)
    real_view = projection.source_model_view
    def split(data, **kwargs):
        result = real_view(data, **kwargs)
        result["context"]["observations"][-1]["payload"]["data"]["model_view_passages"] = [
            {"text": "Slices preserve", "field": "text", "start_offset": 0, "end_offset": 15},
            {"text": "sequence order.", "field": "text", "start_offset": 16, "end_offset": 31}]
        return result
    monkeypatch.setattr(projection, "source_model_view", split)
    bad = api_reply(good)
    result, model, _ = invoke([bad, bad], task=task, ctx=ctx)
    assert result.payload.verdict == "blocked" and result.resume_state["review_validation"]["code"] == "CODE_API_VIEW"


def test_document_mode_keeps_full_sources_for_missing_support_checks():
    task, ctx, good = fixture(media="text/markdown")
    text = source_context(ctx)
    good["payload"].update(verdict="blocked", summary="Complete source comparison is still required.")
    model = CapturingModel([good])
    result = ReviewerAgentV4(cache_layout=False).step(task, ctx, AgentServices(model=model, tool_catalog=["files.read", "search.fetch"]))
    assert result.payload.verdict == "blocked" and model.calls == 1
    prompt = model.prompts[0][-1]["content"]
    assert canonical_json(text)[1:-1] in prompt
    assert "source_context_view" not in prompt and "model_view_passages" not in prompt


def test_current_large_code_is_never_clipped_to_achieve_input_budget():
    code = "# complete source\n" + ("# unchanged artifact bytes\n" * 6000)
    task, ctx, good = fixture(code)
    source_context(ctx)
    before = ctx.model_dump(mode="json")
    result, model, _ = invoke([], task=task, ctx=ctx)
    assert result.kind == "fail" and result.payload.error_code == "BUDGET_EXCEEDED" and model.calls == 0
    assert ctx.model_dump(mode="json") == before
    data = {"task": task.model_dump(mode="json"), "context": before, "available_tools": [], "prompt_version": "test"}
    view = CodeReviewer()._model_data(data)
    assert view["context"]["observations"][0]["payload"]["data"]["text"] == code
