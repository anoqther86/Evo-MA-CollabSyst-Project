"""Rebuild source-ID routing from trusted observations after controller restart.

This restores URL lookup only. It neither fetches a page nor creates evidence,
changes observations, or treats model-authored state as a source registry.
"""
from __future__ import annotations

import hashlib
from urllib.parse import urlsplit

from evo_ma.agents.evidence import _public_url, source_evidence
from evo_ma.contracts import AgentContext, TaskInput, ToolResult


def restore_source_registry(search, task, context):
    task, context = TaskInput.model_validate(task), AgentContext.model_validate(context)
    if any(message.scope_id != task.scope_id for message in context.messages):
        raise ValueError("Source registry cannot reconstruct a cross-scope context.")
    key = (task.run_id, task.assigned_agent, task.scope_id)
    sources = {}
    fetched = {source.request_id for source in source_evidence(context)}

    def scope_matches(data):
        return (data.get("scope_id", task.scope_id) == task.scope_id
                and data.get("run_id", task.run_id) == task.run_id
                and data.get("caller", task.assigned_agent) == task.assigned_agent)

    def register(source_id, url, row):
        if not isinstance(row, dict) or not scope_matches(row) or _public_url(url) is None:
            return
        try:
            if urlsplit(url).port not in {None, 80, 443}:
                return
        except ValueError:
            return
        if source_id != "src-" + hashlib.sha256(url.encode()).hexdigest()[:20]:
            return
        # Only URL-routing metadata is rebuilt; body evidence stays in the
        # original observation with its original hash, events and limitations.
        source = {"source_id": source_id, "url": url}
        for field in ("title", "backend", "query", "source_origin", "retrieved_at"):
            if isinstance(row.get(field), str):
                source[field] = row[field]
        if type(row.get("fallback_used")) is bool:
            source["fallback_used"] = row["fallback_used"]
        sources[(key, source_id)] = source

    for observation in context.observations:
        if observation.type != "tool" or observation.status not in {"ok", "success"} or not observation.evidence_event_ids:
            continue
        try:
            result = ToolResult.model_validate(observation.payload)
        except ValueError:
            continue
        if not result.ok or result.request_id != observation.request_id or not scope_matches(result.data):
            continue
        data = result.data
        if data.get("tool_name") == "search.query":
            rows = data.get("sources", [])
        elif data.get("tool_name") == "search.fetch" and observation.request_id in fetched:
            # Source IDs hash the original requested URL, including a redirect
            # source. Choose only the observed URL whose canonical ID matches.
            for url in (data.get("requested_url"), data.get("url")):
                register(data.get("source_id"), url, data)
            discovery = data.get("link_discovery", {})
            rows = data.get("sources", []) if isinstance(discovery, dict) and discovery.get("status") == "ok" else []
        else:
            continue
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    register(row.get("source_id"), row.get("url"), row)
    # Replace this exact run/role/scope partition, preserving unrelated keys.
    # Existing in-memory mappings are not authority when receipts disagree.
    for existing in list(search.sources):
        if isinstance(existing, tuple) and len(existing) == 2 and existing[0] == key:
            del search.sources[existing]
    search.sources.update(sources)
    return len(sources)
