"""Source-dependent choices must be executable in the order the team will actually use."""
import pytest

from evo_ma.integration import native_work


TEAM = [{"actor_id":name, "instructions":role} for name, role in [
    ("chair", "Coordinate the group and choose an exhibit."),
    ("curator", "Collect evidence about candidate exhibits."),
    ("reader", "Verify audience information.")]]
LOCAL = ["files.read", "files.write", "artifacts.export"]
WEB = [*LOCAL, "search.query", "search.fetch"]


def order(ident, actor, outputs, depends, source="", tools=LOCAL):
    return {"id":ident, "actor_id":actor, "goal":"Prepare the assigned exhibit material.",
            "activity":"Exhibit selection", "acceptance":["Use the supplied selection criteria."],
            "capability":"produce" if outputs else "review", "tools":list(tools),
            "outputs":outputs, "depends_on":depends, "public_evidence_order":source}


def plan(orders, *, tools=WEB):
    def model(messages, schema):
        required = schema["$defs"]["Order"]["required"]
        assert ("public_evidence_order" in required) == ("search.fetch" in tools)
        return {"orders":orders, "deliverables":["selection.md"]}
    return native_work.plan(model, actor=TEAM[0], roster=TEAM, goal="Choose a documented exhibit.", tools=tools)


def test_evidence_order_cannot_follow_or_depend_on_the_decision_that_needs_it():
    select = order("select", "chair", ["selection.md"], [], "candidates")
    collect = order("candidates", "curator", ["findings.md"], ["select"], "candidates", WEB)
    check = order("check", "reader", [], ["select"], tools=["files.read"])
    with pytest.raises(native_work.InvalidWorkPlan, match="select: public evidence from candidates must arrive before"):
        plan([select, collect, check])
    collect["depends_on"] = []
    select["depends_on"] = ["candidates"]
    accepted = plan([collect, select, check])
    assert accepted["orders"][1]["actor_id"] == "chair"
    assert accepted["orders"][1]["tools"] == LOCAL


def test_evidence_cannot_be_sourced_from_a_file_producer_without_a_source_route():
    collect = order("collect", "curator", ["notes.md"], [])
    select = order("select", "chair", ["selection.md"], ["collect"], "collect")
    check = order("check", "reader", [], ["select"], tools=["files.read"])
    with pytest.raises(native_work.InvalidWorkPlan, match="public evidence from collect"):
        plan([collect, select, check])
    collect["public_evidence_order"] = "collect"
    with pytest.raises(native_work.InvalidWorkPlan, match="lacks search.fetch"):
        plan([collect, select, check], tools=LOCAL)


def test_self_contained_choice_needs_no_web_order_in_either_mode():
    select = order("select", "chair", ["selection.md"], [])
    check = order("check", "reader", [], ["select"], tools=["files.read"])
    for catalog in (WEB, LOCAL):
        assert len(plan([select, check], tools=catalog)["orders"]) == 2


def test_named_earlier_source_is_a_handoff_but_not_an_extra_review_target():
    collect = order("collect", "reader", ["sources.md"], [], "collect", WEB)
    select = order("select", "chair", ["selection.md"], [], "collect", tools=["files.write","artifacts.export"])
    check = order("check", "reader", [], ["select"], "collect", tools=[])
    result = plan([collect, select, check])
    producer, reviewer = result["orders"][1:]
    assert producer["depends_on"] == ["collect"] and "files.read" in producer["tools"]
    assert reviewer["depends_on"] == ["select"] and reviewer["public_evidence_order"] == "collect"
    assert reviewer["tools"] == ["files.read"]
