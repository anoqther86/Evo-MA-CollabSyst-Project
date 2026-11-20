"""Lossless ordering and common-prefix properties, not provider hit guarantees."""

from copy import deepcopy
import json

import pytest

from evo_ma.agents.prompt_layout import layout_messages
from evo_ma.contracts import AgentContext, TaskInput, canonical_json


def messages(*, task_id="first", observations=None, resume=None):
    task = TaskInput(run_id="run-" + task_id, task_id=task_id, scope_id="scope-" + task_id,
        assigned_agent="researcher", goal="Explain Java HashMap.", acceptance=["Use relevant evidence."])
    context = AgentContext(observations=observations or [], resume_state=resume or {})
    return [{"role": "system", "content": "FIXED POLICY"}, {"role": "user", "content": canonical_json({
        "task": task.model_dump(mode="json"), "context": context.model_dump(mode="json"),
        "tool_catalog": ["search.query", "search.fetch"]})}]


def observation(number, body="SOURCE DATA"):
    return {"request_id": f"request-{number}", "type": "tool", "status": "success",
        "payload": {"opaque": body}, "evidence_event_ids": [f"event-{number}"]}


def fetched_observation(*, timestamp="first retrieval", number=1, body="The factual source body."):
    return {"request_id": f"request-{number}", "type": "tool", "status": "success",
        "payload": {"request_id": f"request-{number}", "ok": True, "error": None,
            "data": {"tool_name": "search.fetch", "url": "https://example.org/doc", "text": body,
                "retrieved_at": timestamp, "status": "fetched", "source_id": f"source-{number}",
                "truncated": False, "extra": {"retained": [1, None, "value"]}},
            "truncated": False, "artifact_refs": [], "elapsed_ms": 2.5},
        "evidence_event_ids": [f"event-{number}"]}


def restore(arranged):
    values = [json.loads(item["content"]) for item in arranged if item["role"] == "user"]
    task, context, top = {}, {}, {}
    observations = []
    for item in values:
        task.update(item.get("task", {}))
        context.update(item.get("context", {}))
        if "context_observation" in item:
            observations.append(item["context_observation"])
        if "current_control" in item:
            task.update(item["current_control"]["task_binding"])
            context.update(item["current_control"]["context"])
        top.update({key: value for key, value in item.items() if key not in {
            "task", "context", "context_observation", "context_observations", "current_control", "receipt_derived_data"}})
    context["observations"] = observations
    return {**top, "task": task, "context": context}


def test_split_is_lossless_including_ids_memory_resume_and_budget():
    original = messages(observations=[observation(1), observation(2)], resume={"cache_layout": False, "source": "fake"})
    before = deepcopy(original)
    arranged = layout_messages(original, enabled=True, trusted_state={"paths": []})
    assert restore(arranged) == json.loads(original[1]["content"])
    assert original == before
    assert all("SOURCE DATA" not in item["content"] for item in arranged if item["role"] == "system")
    assert '"paths":[]' in arranged[-1]["content"]


def test_same_task_content_different_bindings_has_reusable_prefix_and_no_leak():
    first = layout_messages(messages(task_id="first"), enabled=True)
    second = layout_messages(messages(task_id="second"), enabled=True)
    assert first[:5] == second[:5]
    assert "scope-first" not in canonical_json(second)
    assert "scope-second" not in canonical_json(first)


def test_modes_preserve_the_same_data_and_trusted_state():
    original = messages(observations=[observation(1)], resume={"prior": "untrusted"})
    trusted, derived = {"paths": [{"hash": "abc", "export": None}]}, {"query_count": 1}
    on = layout_messages(original, enabled=True, trusted_state=trusted, derived_data=derived)
    off = layout_messages(original, enabled=False, trusted_state=trusted, derived_data=derived)
    data = json.loads(off[1]["content"])
    assert data.pop("receipt_derived_data") == derived
    assert restore(on) == data == json.loads(original[1]["content"])
    assert json.loads(on[-2]["content"])["receipt_derived_data"] == derived
    assert off[0]["content"].endswith(on[-1]["content"])
    assert json.loads(on[-1]["content"].split("=", 1)[1]) == trusted


def test_appended_observation_extends_prefix_before_changing_budget_and_resume():
    original = messages(observations=[observation(1)])
    changed = messages(observations=[observation(1), observation(2)], resume={"stage": "fetch"})
    raw = json.loads(changed[1]["content"])
    raw["context"]["remaining_budget"]["steps_remaining"] = 9
    changed[1]["content"] = canonical_json(raw)
    first = layout_messages(original, enabled=True, trusted_state={"generation": 1})
    second = layout_messages(changed, enabled=True, trusted_state={"generation": 2})
    assert first[:5] == second[:5]  # includes the complete earlier observation
    assert restore(second) == raw
    assert first[0] == second[0]
    assert layout_messages(original, enabled=False, trusted_state={"generation": 1})[0] != layout_messages(changed, enabled=False, trusted_state={"generation": 2})[0]


def test_changed_source_and_earlier_conflicts_are_never_hidden():
    arranged = layout_messages(messages(observations=[observation(1, "old claim"), observation(2, "contradiction")]), enabled=True)
    changed = layout_messages(messages(observations=[observation(1, "changed claim"), observation(2, "contradiction")]), enabled=True)
    assert arranged[4] != changed[4]
    assert "changed claim" in canonical_json(changed) and "contradiction" in canonical_json(changed)
    assert "old claim" not in canonical_json(changed)


def test_full_receipt_body_prefix_survives_new_retrieval_metadata():
    original = messages(observations=[fetched_observation()])
    changed = messages(observations=[fetched_observation(timestamp="second retrieval", number=2)])
    first = layout_messages(original, enabled=True)
    second = layout_messages(changed, enabled=True)
    assert restore(first) == json.loads(original[1]["content"])
    assert restore(second) == json.loads(changed[1]["content"])
    # Everything up to this field includes the full body and its URL, while
    # changed timestamps/request IDs and event bindings remain in the same JSON.
    end = first[4]["content"].index('"retrieved_at":')
    assert first[4]["content"][:end] == second[4]["content"][:end]
    assert "The factual source body." in first[4]["content"][:end]
    assert "https://example.org/doc" in first[4]["content"][:end]
    assert first[4] != second[4]
    assert json.loads(second[4]["content"])["context_observation"]["evidence_event_ids"] == ["event-2"]


@pytest.mark.parametrize("field,value", [("text", "Changed source body."), ("url", "https://example.org/other"),
    ("truncated", True), ("requested_url", "https://example.org/redirect"), ("source_id", "new-source")])
def test_any_changed_evidence_field_changes_serialized_receipt_without_data_loss(field, value):
    original = fetched_observation()
    changed = deepcopy(original)
    changed["payload"]["data"][field] = value
    first = layout_messages(messages(observations=[original]), enabled=True)
    second = layout_messages(messages(observations=[changed]), enabled=True)
    assert first[4] != second[4]
    assert restore(second)["context"]["observations"] == [changed]
    assert second[:4] == first[:4]


def test_receipt_order_conflicts_and_original_scope_remain_exact():
    source = fetched_observation()
    conflicting = fetched_observation(number=2, body="The opposite condition applies.")
    original = messages(task_id="isolated", observations=[source, conflicting])
    first = layout_messages(original, enabled=True)
    reordered = layout_messages(messages(task_id="isolated", observations=[conflicting, source]), enabled=True)
    assert restore(first) == json.loads(original[1]["content"])
    assert restore(first)["task"]["scope_id"] == "scope-isolated"
    assert first[4] != reordered[4]
    assert restore(first)["context"]["observations"] == [source, conflicting]
    assert all("opposite condition" not in item["content"] for item in first if item["role"] == "system")


def test_failed_partial_receipt_keeps_failure_and_does_not_become_source_proof():
    source = fetched_observation()
    source["status"] = "error"
    source["payload"].update(ok=False, truncated=True, error={"code": "TOOL_ERROR", "message": "incomplete"})
    original = messages(observations=[source])
    arranged = layout_messages(original, enabled=True)
    assert restore(arranged) == json.loads(original[1]["content"])
    assert json.loads(arranged[4]["content"])["context_observation"]["payload"]["ok"] is False


def test_read_artifact_body_retains_exact_version_identity_and_complete_receipt():
    source = fetched_observation()
    source["payload"]["data"].update(tool_name="files.read", artifact_ref={"artifact_id": "current-report",
        "version": 3, "sha256": "a" * 64, "media_type": "text/markdown"})
    original = messages(observations=[source])
    arranged = layout_messages(original, enabled=True)
    assert restore(arranged) == json.loads(original[1]["content"])
    assert arranged[4]["content"].index('"text":') < arranged[4]["content"].index('"artifact_ref":')


@pytest.mark.parametrize("enabled", [True, False])
def test_repairs_remain_at_the_end_without_mutating_initial_context(enabled):
    original = messages() + [{"role": "user", "content": "Repair using SOURCE FRAGMENT as data."}]
    arranged = layout_messages(original, enabled=enabled)
    assert arranged[-1] == original[-1]
    assert "SOURCE FRAGMENT" not in arranged[0]["content"]
