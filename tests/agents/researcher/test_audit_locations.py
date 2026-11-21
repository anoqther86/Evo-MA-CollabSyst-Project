import json
from pathlib import Path

from evo_ma.agents.researcher.audit_locations import literal_part_locations


def test_location_preserves_source_conditions_and_never_borrows_another_claims_quote():
    part = "The shop ships the parcel."
    qualified = "According to the distributor,\nonly if a permit is current, the shop ships the parcel.\nThis excludes frozen goods."
    rows = literal_part_locations(
        [{"claim_id": "C1", "quote": qualified}, {"claim_id": "C2", "quote": "The shop packs the parcel."}],
        [{"claim_id": key, "statement_parts": [part]} for key in ("C1", "C2")])
    assert rows == [{"claim_id": "C1", "part_index": 0, "matched_text": "the shop ships the parcel",
                     "source_context": qualified}]


def test_negative_quotation_is_returned_in_full_and_cannot_become_a_verdict():
    quote = 'The report denies the assertion "reservations are permanent"; reservations expire daily.'
    rows = literal_part_locations([{"claim_id": "C", "quote": quote}],
                                 [{"claim_id": "C", "statement_parts": ["Reservations are permanent."]}])
    assert rows == [{"claim_id": "C", "part_index": 0, "matched_text": "reservations are permanent",
                     "source_context": quote}]


def test_skips_ambiguous_occurrences_and_substrings_within_words():
    part = "stable versions ship tomorrow."
    quote = "Unstable versions ship tomorrow. Earlier unstable versions ship tomorrow."
    for source in (quote, part + " An editor denied that " + part):
        assert literal_part_locations([{"claim_id": "C", "quote": source}],
                                      [{"claim_id": "C", "statement_parts": [part]}]) == []


def test_saved_failed_critic_selected_a_prefix_of_a_located_literal_clause():
    path = (Path(__file__).resolve().parents[3] / "docs/reports/course_internal_audit"
            / "final/campus-good/researcher/final.json")
    events = json.loads(path.read_text(encoding="utf-8"))["events"]
    first = next(event["data"] for event in events if "raw_judgment" in event.get("data", {}))
    packet = first["audit_input"]
    rows = literal_part_locations(packet["proposed_report"]["claims"], packet["claim_fragment_catalog"])
    row = next(row for row in rows if row["claim_id"] == "C3" and row["part_index"] == 1)
    check = next(c for c in first["raw_judgment"]["claim_checks"] if c["claim_id"] == row["claim_id"])
    short_witness = check["assertion_checks"][1]["quote_excerpt"]
    assert short_witness in row["matched_text"] and check["uncovered_excerpt"] not in short_witness
    assert check["uncovered_excerpt"] in row["matched_text"]
    assert row["matched_text"] in row["source_context"]
