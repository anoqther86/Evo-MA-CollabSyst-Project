"""Stop repeated successful windows without preventing actual retrieval changes."""

from copy import deepcopy
import json

import pytest

from evo_ma.contracts import canonical_json
from test_researcher_v2 import URL, receipt
from test_researcher_v4 import invoke, query
from test_researcher_v4_repair import fetch


def window(offset, *, number=1, size=12000, cap=262144, ok=True, **extra):
    data = {"tool_name": "search.fetch", "status": "fetched", "url": URL,
        "source_id": "visible-source", "offset": offset, "max_chars": size,
        "raw_byte_limit": cap, "raw_truncated": True, "next_offset": offset + size,
        "text": "actual source body", **extra}
    return receipt(data, number=number, ok=ok)


@pytest.mark.parametrize("offset", [0, 12000, 24000])
def test_completed_window_cannot_be_replayed_or_reached_by_backward_loop(offset):
    seen = [window(0, number=1), window(12000, number=2), window(24000, number=3, next_offset=None)]
    bad = fetch(url=URL, offset=offset, max_chars=12000)
    result, model, logs = invoke([bad, query("alternative primary evidence")], seen)
    assert result.kind == "tool" and result.payload.tool_name == "search.query" and model.calls == 2
    text = model.prompts[1][-1]["content"]
    assert "FETCH_WINDOW_ALREADY_READ" in text and "next_offset=null" in text
    data = json.loads(text[text.index('{"already_read_windows":'):])
    assert [item["offset"] for item in data["already_read_windows"]] == [0, 12000, 24000]
    assert data["repeated_window"]["offset"] == offset
    assert "actual source body" not in canonical_json(logs)


def test_observed_live_failure_sequence_allows_initial_windows_then_blocks_every_replay():
    sequence = [0, 12000, 24000, 24000, 24000, 12000, 24000, 12000]
    seen = [receipt({"tool_name": "search.query", "query": "topic", "sources": [{"url": URL, "source_id": "visible-source"}]}, number=9)]
    for index, offset in enumerate(sequence):
        candidate = fetch(url=URL, offset=offset, max_chars=12000)
        if index < 3:
            result, model, _ = invoke([candidate], seen)
            assert result.kind == "tool" and model.calls == 1
            seen.append(window(offset, number=index + 1, next_offset=None if offset == 24000 else offset + 12000,
                text="x" * (9322 if offset == 24000 else 12000)))
        else:
            result, model, _ = invoke([candidate, deepcopy(candidate), query()], seen)
            assert result.kind == "fail" and model.calls == 2
            assert "FETCH_WINDOW_ALREADY_READ" in result.payload.message


@pytest.mark.parametrize("args", [
    {"url": URL, "offset": 12000, "max_chars": 12000},
    {"url": URL, "offset": 0, "max_chars": 18000},
    {"url": URL, "offset": 0, "max_chars": 12000, "max_bytes": 262144},
    {"url": URL, "offset": 0, "max_chars": 12000, "discover_links": True},
])
def test_unread_window_larger_download_and_first_link_discovery_are_allowed(args):
    result, model, _ = invoke([fetch(**args)], [window(0, cap=65536)])
    assert result.kind == "tool" and model.calls == 1


def test_explicit_and_implicit_default_download_caps_are_equivalent():
    bad = fetch(url=URL, offset=0, max_chars=12000, max_bytes=262144)
    result, model, _ = invoke([bad, deepcopy(bad)], [window(0)])
    assert result.kind == "fail" and model.calls == 2


def test_failure_only_or_latest_explicit_failed_window_does_not_prevent_retry():
    for observations in ([window(0, ok=False)], [window(0), window(0, number=2, ok=False)]):
        # Failed-only receipts do not authorize the URL by themselves, so add
        # actual discovery without changing failure/retry semantics.
        discovered = receipt({"tool_name": "search.query", "query": "topic", "sources": [{"url": URL, "source_id": "visible-source"}]}, number=9)
        result, model, _ = invoke([fetch(url=URL, offset=0, max_chars=12000)], [discovered, *observations])
        assert result.kind == "tool" and model.calls == 1


def test_failed_link_discovery_can_retry_but_completed_link_discovery_cannot_loop():
    candidate = fetch(url=URL, offset=0, max_chars=12000, discover_links=True)
    result, model, _ = invoke([candidate], [window(0, link_discovery={"status": "unavailable"})])
    assert result.kind == "tool" and model.calls == 1
    result, model, _ = invoke([candidate, deepcopy(candidate)], [window(0, link_discovery={"status": "ok"})])
    assert result.kind == "fail" and model.calls == 2


def test_source_id_and_redirect_alias_cannot_bypass_the_window_guard():
    original = "https://docs.example.org/original"
    seen = window(0, requested_url=original)
    for candidate in (fetch(source_id="visible-source", offset=0, max_chars=12000),
                      fetch(url=original, offset=0, max_chars=12000)):
        result, model, _ = invoke([candidate, deepcopy(candidate)], [seen])
        assert result.kind == "fail" and model.calls == 2


def test_unknown_legacy_window_metadata_never_fabricates_a_previous_window():
    old = window(0)
    old.payload["data"].pop("offset")
    result, model, _ = invoke([fetch(url=URL, offset=0, max_chars=12000)], [old])
    assert result.kind == "tool" and model.calls == 1


def test_truncated_legacy_raw_byte_count_can_prove_a_genuine_download_increase():
    old = window(0, raw_bytes=65536)
    old.payload["data"].pop("raw_byte_limit")
    result, model, _ = invoke([fetch(url=URL, offset=0, max_chars=12000, max_bytes=262144)], [old])
    assert result.kind == "tool" and model.calls == 1


@pytest.mark.parametrize("damage", ["request", "status", "event"])
def test_inconsistent_receipts_do_not_create_a_successful_window(damage):
    seen = window(0)
    if damage == "request":
        seen.payload["request_id"] = "other-request"
    elif damage == "status":
        seen.status = "error"
    else:
        seen.evidence_event_ids = []
    discovered = receipt({"tool_name": "search.query", "query": "topic", "sources": [{"url": URL, "source_id": "visible-source"}]}, number=9)
    result, model, _ = invoke([fetch(url=URL, offset=0, max_chars=12000)], [discovered, seen])
    assert result.kind == "tool" and model.calls == 1
