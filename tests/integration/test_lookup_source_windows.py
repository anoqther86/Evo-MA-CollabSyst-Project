from evo_ma.integration.native_team import lookup_handoff


def opened(url, body, offset=0, **fields):
    return {"tool":"search.fetch", "result":{"url":url, "ok":True, "body_fetched":True,
            "retrieved_at":"2026-11-23T10:30:00Z","text":body, "offset":offset, **fields}}


def test_handoff_retains_late_facts_dates_and_multiple_windows():
    body = "Visitors may enter. " * 350 + "The west hall opens at 17:00."
    one = opened("https://example.org/hours", body, next_offset=len(body))
    two = opened("https://example.org/hours", "The lift closes at 18:00.", offset=len(body))
    other = opened("https://example.org/exhibitions", "Separate autumn exhibition.", raw_truncated=True)
    result = lookup_handoff({"observations":[one, two, other, one]})
    assert body in result and "The lift closes at 18:00." in result
    assert result.count(body) == 1 and result.count("2026-11-23T10:30:00Z") == 3
    assert f"Next page-text offset: {len(body)}" in result and "Upstream retrieval was limited." in result


def test_large_windows_retain_every_source_with_explicit_omissions():
    pages = [opened("https://example.org/short", "All of a short source."),
             opened("https://example.org/long", "開" * 24000, 4000),
             opened("https://example.org/final", "終" * 23999 + "閉")]
    result = lookup_handoff({"observations":pages})
    assert len(result.encode()) < 52 * 1024 and "\ufffd" not in result
    assert "All of a short source." in result and result.count("Handoff omitted range") == 2
    assert all(source["result"]["url"] in result for source in pages) and result.endswith("閉")
