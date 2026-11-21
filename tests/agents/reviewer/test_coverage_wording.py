import pytest

from evo_ma.agents.reviewer.coverage_wording import source_backed_edit


@pytest.mark.parametrize("source, excerpt", [
    ("If the light is off, leave the enclosure closed.", "leave the enclosure closed"),
    ("Technicians must not restart a stopped line until the inspection ends.", "restart a stopped line"),
    ("Visitors may request a paper ticket, but only before 5 p.m.", "request a paper ticket"),
    ("The steward recommends covering the tray during transport.", "covering the tray"),
    ("The observer saw one handler close the lid on Tuesday.", "close the lid"),
    ("据记录，参观者可以选择纸质标签。", "选择纸质标签"),
    ("Example of a rejected proposal:\n\nPublish the names before sign-off.", "Publish the names"),
])
def test_correction_quotes_scope_around_even_a_clipped_witness(source, excerpt):
    edit = source_backed_edit(source, excerpt)
    assert " ".join(source.split()) in edit
    assert edit.startswith("Add ")


def test_same_words_cannot_stand_in_for_different_requirements():
    source = "Operators may open the gate in daylight. Operators must never open the gate at night."
    with pytest.raises(ValueError, match="unique"):
        source_backed_edit(source, "open the gate")


def test_expanded_passage_stays_inside_its_paragraph():
    note = "The bulletin recommends taking the shaded path only when it is open."
    source = "Thirty visitors arrived last week.\n\n" + note + "\n\nThe parking area is closed."
    edit = source_backed_edit(source, "taking the shaded path")
    assert note in edit and "Thirty" not in edit and "parking" not in edit


def test_distinct_actions_in_one_paragraph_do_not_expand_the_edit():
    witness = "Bring a signed release."
    source = "Use the north counter. " + witness + " Green labels go to Box 4."
    edit = source_backed_edit(source, witness)
    assert witness in edit and "counter" not in edit and "labels" not in edit


def test_exception_and_abbreviated_name_remain_attached_to_the_source():
    witness = "Dr. Lucas recommends yellow labels."
    exception = "However, they must never be used on frozen crates."
    edit = source_backed_edit("The wall is white. " + witness + " " + exception, witness)
    assert witness + " " + exception in edit and "wall" not in edit


def test_unbound_or_unbounded_source_detail_needs_a_better_witness():
    with pytest.raises(ValueError):
        source_backed_edit("A local note.", "not in the note")
    with pytest.raises(ValueError):
        source_backed_edit("if " + "a condition and " * 110 + "then open the latch", "open the latch")
