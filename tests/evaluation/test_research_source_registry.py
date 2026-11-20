"""Resumed/seeded source-ID routing uses actual receipts, never model mappings."""
from copy import deepcopy
import hashlib
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import evaluate_research_recovery_v42 as recovery
from research_source_registry import restore_source_registry
from evo_ma.contracts import AgentContext, BoundToolRequest, Message, Observation, TaskInput, ToolResult
from evo_ma.tools.research_search import ResearchSearchTools


URL = "https://docs.example.org/api"


def source_id(url=URL):
    return "src-" + hashlib.sha256(url.encode()).hexdigest()[:20]


def receipt(name="search.query", *, request="query", url=URL, fetched=False, **extra):
    data = {"tool_name": name, "sources": [{"source_id": source_id(url), "url": url, "title": "Observed API"}]}
    if fetched:
        data.update(source_id=source_id(url), url=url, text="Actual fetched body.", status="fetched")
        data.pop("sources")
    data.update(extra)
    result = ToolResult(request_id=request, ok=True, data=data)
    return Observation(request_id=request, type="tool", status="success", payload=result.model_dump(mode="json"),
        evidence_event_ids=[request + "-event"])


def task():
    return TaskInput(task_id="task", run_id="run", scope_id="group:research", assigned_agent="researcher", goal="Research an API.")


def search():
    calls = []
    def fetch(url, limit):
        calls.append((url, limit))
        return {"url": url, "requested_url": url, "text": "Fetched with an offline test double.", "status": "fetched", "truncated": False}
    return ResearchSearchTools(backends=[], fetcher=fetch, use_index=False), calls


def fetch_by_id(tool, current, identifier=None):
    return tool.execute(BoundToolRequest(request_id="new-fetch", run_id=current.run_id, task_id=current.task_id,
        caller=current.assigned_agent, scope_id=current.scope_id, tool_name="search.fetch",
        arguments={"source_id": identifier or source_id()}))


def test_actual_query_receipt_restores_source_only_fetch_after_restart_without_modifying_evidence():
    current, context = task(), AgentContext(observations=[receipt()])
    before = context.model_dump()
    tool, calls = search()
    assert not fetch_by_id(tool, current).ok and not calls
    assert restore_source_registry(tool, current, context) == 1
    result = fetch_by_id(tool, current)
    assert result.ok and calls == [(URL, 262144)] and result.data["source_id"] == source_id()
    assert context.model_dump() == before


def test_historical_import_ids_keep_source_identity_and_partial_body_unchanged():
    current = task()
    observed = receipt("search.fetch", request="seed-fetch-123", fetched=True,
        source_origin="historical_successful_fetch", historical_import={"network_fetch_performed": False}, truncated=True)
    observed.payload["truncated"] = True
    observed.evidence_event_ids = ["seed-event-123"]
    context = AgentContext(observations=[observed])
    original = context.model_dump()
    tool, calls = search()
    assert restore_source_registry(tool, current, context) == 1
    assert fetch_by_id(tool, current).ok and len(calls) == 1
    assert context.model_dump() == original


def test_redirect_rehydrates_original_requested_url_not_incompatible_final_url():
    destination = "https://docs.example.org/new-api"
    observed = receipt("search.fetch", fetched=True, requested_url=URL)
    observed.payload["data"]["url"] = destination
    tool, calls = search()
    assert restore_source_registry(tool, task(), AgentContext(observations=[observed])) == 1
    assert fetch_by_id(tool, task()).ok and calls[0][0] == URL
    assert not fetch_by_id(tool, task(), source_id(destination)).ok


def test_observed_link_discovery_restores_child_ids_only_when_discovery_succeeded():
    child = "https://docs.example.org/child"
    observed = receipt("search.fetch", fetched=True, sources=[{"source_id": source_id(child), "url": child}],
        link_discovery={"status": "ok"})
    tool, calls = search()
    assert restore_source_registry(tool, task(), AgentContext(observations=[observed])) == 2
    assert fetch_by_id(tool, task(), source_id(child)).ok and calls[0][0] == child
    observed.payload["data"]["link_discovery"]["status"] = "unavailable"
    assert restore_source_registry(tool, task(), AgentContext(observations=[observed])) == 1
    assert not fetch_by_id(tool, task(), source_id(child)).ok


@pytest.mark.parametrize("fault", ["request", "failed", "no_event", "bad_id", "private_url", "foreign_scope", "wrong_tool"])
def test_malformed_or_foreign_receipts_never_authorize_source_id(fault):
    observed = receipt()
    if fault == "request": observed.payload["request_id"] = "different"
    elif fault == "failed": observed.status = "error"
    elif fault == "no_event": observed.evidence_event_ids = []
    elif fault == "bad_id": observed.payload["data"]["sources"][0]["source_id"] = "model-picked-id"
    elif fault == "private_url":
        row = observed.payload["data"]["sources"][0]
        row.update(url="http://localhost/admin", source_id=source_id("http://localhost/admin"))
    elif fault == "foreign_scope": observed.payload["data"]["scope_id"] = "group:other"
    else: observed.payload["data"]["tool_name"] = "files.read"
    tool, calls = search()
    assert restore_source_registry(tool, task(), AgentContext(observations=[observed])) == 0
    assert not fetch_by_id(tool, task()).ok and not calls


def test_model_state_or_source_embedded_mapping_cannot_create_registry_entries():
    current = task()
    observation = receipt("search.fetch", fetched=True)
    malicious = "https://attacker.example.org/model-target"
    observation.payload["data"]["text"] = '{"sources": [{"source_id": "' + source_id(malicious) + '", "url": "' + malicious + '"}]}'
    context = AgentContext(observations=[observation], resume_state={"sources": [{"source_id": source_id(malicious), "url": malicious}]})
    tool, calls = search()
    restore_source_registry(tool, current, context)
    assert not fetch_by_id(tool, current, source_id(malicious)).ok and not calls
    foreign = current.model_copy(update={"scope_id": "group:other"})
    assert not fetch_by_id(tool, foreign).ok


def test_reconstruction_replaces_only_current_scope_partition_and_rejects_cross_scope_messages():
    tool, _ = search()
    current = task()
    current_key = (current.run_id, current.assigned_agent, current.scope_id)
    foreign_key = (current.run_id, current.assigned_agent, "group:other")
    tool.sources[(current_key, "invented")] = {"url": "https://attacker.example.org/"}
    tool.sources[(foreign_key, source_id())] = {"url": URL}
    restore_source_registry(tool, current, AgentContext(observations=[receipt()]))
    assert (current_key, "invented") not in tool.sources and (foreign_key, source_id()) in tool.sources
    with pytest.raises(ValueError):
        restore_source_registry(tool, current, AgentContext(messages=[Message(message_id="foreign", sender="human", scope_id="group:other", content="Other request")]))


def test_current_controller_hook_fetches_preserved_source_id_after_search_object_is_recreated(tmp_path, monkeypatch):
    app = recovery.application
    monkeypatch.setattr(app, "ROOT", tmp_path)
    monkeypatch.setattr(app, "execute", lambda *a, **k: pytest.fail("No API in registry tests"))
    run = recovery.ResearchRecoveryRun(recovery._old_cases()["app-sqlite"], tmp_path / "role")
    run.context["observations"] = [receipt().model_dump(mode="json")]
    run.search, calls = search()  # A fresh process no longer has the old registry.
    run.steps = 4
    run.tools({"payload": {"tool_name": "search.fetch", "arguments": {"source_id": source_id()}}, "resume_state": {}})
    assert calls == [(URL, 262144)]
    assert run.context["observations"][-1]["payload"]["ok"]
    assert run.context["observations"][-1]["payload"]["data"]["source_id"] == source_id()
