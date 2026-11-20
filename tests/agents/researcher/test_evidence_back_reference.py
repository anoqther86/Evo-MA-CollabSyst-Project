"""A quoted preference needs the alternatives and the referring sentence together."""
from evo_ma.agents.researcher.evidence_choices import _rank_score
from test_evidence_choices import choices
from test_researcher_v2 import fetched, task


def test_reference_context_ranking_is_generic_and_relevance_bound():
    antecedent = "Clients can queue the parcel or return it."
    conclusion = "The latter option avoids storage."
    connected = antecedent + " " + conclusion
    dangling = conclusion + " " + antecedent
    assert _rank_score(connected, {"parcel": 1}) > _rank_score(dangling, {"parcel": 1})
    assert _rank_score(connected, {}) < _rank_score("Parcel.", {"parcel.": 2})


def test_comparison_and_its_preference_are_selectable_from_one_receipt():
    options = "The gateway can enqueue a message or ask the caller to retry."
    reason = "The latter option avoids retaining the payload."
    text = ("The gateway buffers incoming messages for a bounded interval. " * 10
            + options + " " + reason + " Network health is reported separately." * 10)
    bound = task().model_copy(update={"goal": "Explain the gateway retry and payload behavior."})
    rows = choices([fetched(text=text)], bound)
    assert any(options + " " + reason in row["quote"] for row in rows)
    assert all(row["quote"] == text[row["receipt_start"]:row["receipt_end"]] for row in rows)
