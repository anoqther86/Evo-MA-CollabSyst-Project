"""Literal bounded source views preserve authority and unrelated code topics."""
from copy import deepcopy
import pytest

from evo_ma.agents.source_context import source_model_view
from evo_ma.agents.prompt_layout import layout_messages
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.v4 import search_state
from evo_ma.agents.researcher.v3 import execution_state
from evo_ma.contracts import AgentContext, AgentReply, AgentServices, canonical_json
from test_researcher_v2 import CATALOG, URL, QUOTE, fetched, receipt, task, write, claim
from test_researcher_v4 import CapturingModel, query


def envelope(observations, *, goal="Go Rust Java resource ownership", resume=None):
    bound = task().model_copy(update={"goal": goal})
    context = AgentContext(observations=observations, resume_state=resume or {})
    return {"task": bound.model_dump(mode="json"), "context": context.model_dump(mode="json"), "tool_catalog": CATALOG}


@pytest.mark.parametrize("topic,phrase", [
    ("Go", "Go cancellation propagates through the context tree."),
    ("Java", "Java Duration represents a time-based amount."),
    ("Rust", "Rust ownership transfers when a value moves."),
    ("Unicode", 'Unicode 保留原文与字符位置："é😀\\path"。'),
])
def test_large_sources_keep_literal_relevant_passages_and_provenance(topic, phrase):
    text = ("navigation item unrelated to this request. " * 2200) + phrase + (" trailing reference " * 1200)
    raw = envelope([fetched(text=text, offset=800, readable_scope="full")], goal=phrase)
    before = deepcopy(raw)
    view = source_model_view(raw, system_prompt=ResearcherAgentV4.system_prompt, schema=AgentReply.model_json_schema())
    assert raw == before and len(canonical_json(view).encode()) <= 81920
    data = view["context"]["observations"][0]["payload"]["data"]
    assert data["text"] == "" and data["readable_scope"] == "partial"
    assert data["url"] == URL and data["source_id"] == "source-1"
    assert data["model_view"]["omitted_chars"] > 0 and not data["model_view"]["body_complete"]
    passages = data["model_view_passages"]
    assert any(phrase in passage["text"] for passage in passages)
    for passage in passages:
        assert passage["text"] == text[passage["start_offset"] - 800:passage["end_offset"] - 800]
    assert view["context"]["observations"][0]["evidence_event_ids"] == ["event-1"]
    assert "never join" in view["source_context_view"]["policy"]


def test_small_envelopes_are_lossless_copies_and_existing_claim_quote_is_prioritized():
    small = envelope([fetched()])
    assert source_model_view(small) == small and source_model_view(small) is not small
    text = "unrelated index. " * 6500 + QUOTE + " further index. " * 500
    raw = envelope([fetched(text=text)], resume={"claims": [claim()]})
    data = source_model_view(raw)["context"]["observations"][0]["payload"]["data"]
    assert any(QUOTE in item["text"] for item in data["model_view_passages"])


def test_nested_body_and_query_snippet_are_bounded_without_changing_source_ids():
    sources = [{"source_id": "nested-source", "url": URL, "text": "Rust lifetime " * 8000,
                "snippet": "Rust search navigation " * 8000}]
    raw = envelope([receipt({"tool_name": "search.query", "query": "Rust lifetime", "sources": sources})])
    view = source_model_view(raw)
    nested = view["context"]["observations"][0]["payload"]["data"]["sources"][0]
    assert nested["text"] == nested["snippet"] == ""
    assert nested["source_id"] == "nested-source" and nested["url"] == URL
    assert {p["field"] for p in nested["model_view_passages"]} == {"text", "snippet"}
    assert len(canonical_json(view).encode()) <= 81920


def test_control_human_and_artifact_content_are_not_truncated_or_reinterpreted():
    raw = envelope([fetched(text="navigation " * 15000), receipt({"tool_name": "files.read", "text": "Exact artifact body", "sha256": "a" * 64}, number=2)])
    raw["context"]["messages"] = [{"content": "New human condition: preserve Unicode and old compatibility", "arbitrary": "untouched"}]
    before = deepcopy(raw)
    view = source_model_view(raw)
    assert view["task"] == before["task"] and view["context"]["messages"] == before["context"]["messages"]
    assert view["context"]["observations"][1] == before["context"]["observations"][1]
    assert view["context"]["remaining_budget"] == before["context"]["remaining_budget"]


@pytest.mark.parametrize("enabled", [True, False])
def test_full_provider_input_with_layout_schema_and_max_repair_stays_under_cap(enabled):
    observations = [fetched(number=i, text=('Go Rust Java Unicode "é😀" \\path ' * 3000), url=f"https://docs.example.org/{i}") for i in range(1, 9)]
    raw = envelope(observations)
    view = source_model_view(raw, system_prompt=ResearcherAgentV4.system_prompt, schema=AgentReply.model_json_schema())
    context = AgentContext.model_validate(raw["context"])
    messages = [{"role": "system", "content": ResearcherAgentV4.system_prompt}, {"role": "user", "content": canonical_json(view)}]
    arranged = layout_messages(messages, enabled=enabled, trusted_state={"file_execution_state": execution_state(context)}, derived_data={"search_state": search_state(context)})
    arranged.append({"role": "user", "content": "R" * 12288})
    formatted = [{"role": "system", "content": "Return exactly one JSON object matching this schema.\n" + canonical_json(AgentReply.model_json_schema())}, *arranged]
    assert len(canonical_json(formatted).encode()) < 131072


def test_oversized_control_is_preserved_and_marked_for_safe_failure():
    raw = envelope([fetched()], goal="human acceptance " * 12000)
    view = source_model_view(raw)
    assert view["task"] == raw["task"] and view["source_context_view"]["budget_exceeded"]


def test_malformed_non_source_observations_and_claim_state_are_preserved():
    raw = envelope([fetched(text="source navigation " * 9000)], resume={"claims": {"not": "a list"}})
    malformed = [{"payload": None}, {"payload": {"data": None}}, {"payload": {"data": []}}]
    raw["context"]["observations"].extend(malformed)
    view = source_model_view(raw)
    assert view["context"]["observations"][-3:] == malformed


def test_v4_uses_projected_view_but_guard_rejects_invented_quotes_against_original():
    source = fetched(text="Go reference details. " * 7000 + QUOTE)
    context = AgentContext(observations=[source])
    before = context.model_dump(mode="json")
    model = CapturingModel([write(claims=[claim(quote="Fabricated and absent source quote.")])] * 2)
    result = ResearcherAgentV4().step(task(), context, AgentServices(model=model, tool_catalog=CATALOG))
    assert result.kind == "fail" and model.calls == 2
    assert context.model_dump(mode="json") == before
    assert any('"projected":true' in message["content"] for message in model.prompts[0])


def test_v4_large_original_context_can_still_research_and_write_real_supported_claim():
    source = fetched(text="Go reference details. " * 7000 + QUOTE)
    context = AgentContext(observations=[source], resume_state={"claims": [claim()]})
    for response in (query("Rust ownership"), write()):
        model = CapturingModel([response])
        result = ResearcherAgentV4().step(task(), context, AgentServices(model=model, tool_catalog=CATALOG))
        assert result.kind == "tool" and model.calls == 1
