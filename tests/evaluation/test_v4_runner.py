"""Campaign comparison, privacy and recovery assessment without paid requests."""
from collections import defaultdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import evaluate_role_b_v4 as runner
from evo_ma.contracts import BoundToolRequest


def test_cache_order_counterbalanced_per_case_and_all_assignments_retained():
    rows = runner.cache_assignments(runner.prior.public_cases(), 2)
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["case_id"]].append(row["cache_layout"])
    assert len(rows) == 24 and len(grouped) == 6
    assert all(order in ([True, False, False, True], [False, True, True, False]) for order in grouped.values())


def test_unknown_cache_records_do_not_become_zero():
    unknown = [{"cache_usage": {"status": "unknown", "hit_tokens": None, "miss_tokens": None}}]
    assert runner.cache_totals(unknown)["hit_rate"] is None
    known = [{"cache_usage": {"status": "known", "hit_tokens": 90, "miss_tokens": 10}}]
    total = runner.cache_totals(known + unknown)
    assert total["hit_rate"] == .9 and total["known_records"] == 1
    assert total["unknown_or_invalid_records"] == 1


def test_discovery_input_contains_no_source_body_or_private_checks(tmp_path):
    for public in runner.old.read_json(runner.DATASET / "public/discovery.json"):
        run = runner.V4CaseRun(public, tmp_path / public["case_id"], None, search=object())
        raw = run.save_case().read_text()
        value = json.loads(raw)
        assert value["context"]["observations"] == []
        assert not value["task"]["inputs"]
        assert "Not projected" not in raw and "https://" not in raw
        assert "V4_HOST_ONLY" not in raw and "patterns" not in raw
        assert value["task"]["scope_id"] == runner.SCOPE


def test_empty_fault_injection_is_once_then_real_backend():
    calls = []
    class Backend:
        def execute(self, request):
            calls.append(request)
            return "actual backend result"
    wrapped = runner.FirstQueryEmpty(Backend())
    request = BoundToolRequest(request_id="q1", run_id="r1", task_id="t1", caller="researcher",
        scope_id=runner.SCOPE, tool_name="search.query", arguments={"query": "HashMap Java"})
    first = wrapped.execute(request)
    assert first.ok and not first.data["sources"] and first.data["backend"] == "controlled_empty_result"
    assert not calls
    assert wrapped.execute(request) == "actual backend result" and calls == [request]


def test_recovery_cannot_pass_from_keywords_or_same_query_alone():
    row = {"terminal_status": "DONE", "artifact_text": "HashMap null synchronization modification https://docs.oracle.com/x",
        "search_events": [{"tool": "search.query", "arguments": {"query": "HashMap Java"}, "ok": True, "data": {}}]}
    rule = {"patterns": ["HashMap", "null"], "domains": ["docs.oracle.com"]}
    assert not runner.discovery_grade(row, rule, recovery=True)["success"]
    row["search_events"].extend([
        {"tool": "search.query", "arguments": {"query": " hashmap   JAVA "}, "ok": True, "data": {}},
        {"tool": "search.fetch", "arguments": {}, "ok": True,
         "data": {"url": "https://docs.oracle.com/x", "text": "Actual reference body"}}])
    assert not runner.discovery_grade(row, rule, recovery=True)["success"]
    row["search_events"][1]["arguments"]["domains"] = ["docs.oracle.com"]
    assert runner.discovery_grade(row, rule, recovery=True)["success"]
    row["search_events"][1]["arguments"].pop("domains")
    row["search_events"][1]["arguments"]["query"] = "Java HashMap null key synchronized"
    assert runner.discovery_grade(row, rule, recovery=True)["success"]
