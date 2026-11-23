from itertools import permutations
from zipfile import ZipFile

import pytest

from evo_ma.integration.roster_identity import LeaderClarificationRequired, read_roster, recognize_roster
from evo_ma.providers.mock import MockModelClient


def actor(number, text):
    return {"actor_id":f"p{number}","name":f"Station {number}", "instructions":text}


def press():
    return [actor(1, "Inspect incisions and gather evidence. Write a short account."),
            actor(2, "Gather witness observations and write a report."),
            actor(3, "You coordinate the whole team and assign work to its members."),
            actor(4, "Check the finished report and prepare a copy for the requester.")]


def markdown(rows):
    return "# Incoming roster\n" + "".join(
        f'\n## {a["name"]} ({a["actor_id"]})\n\n```text\n{a["instructions"]}\n```\n' for a in rows)


def test_unknown_actors_retain_teacher_id_and_prompt_and_share_competencies_under_all_permutations(tmp_path):
    rows = press()
    for perm in permutations(rows):
        (tmp_path/"01_role_initialization.md").write_bytes(markdown(perm).encode())
        result = recognize_roster(read_roster(tmp_path))
        assert result["leader_id"] == "p3"
        assert result["leader_evidence"] == rows[2]["instructions"]
        assert len({a["actor_id"] for a in result["actors"]}) == 4
        for row, original in zip(result["actors"], perm):
            assert original == {k:row[k] for k in original}
            assert "slot" not in row
        shared = [a for a in result["actors"] if {"author", "research"} <= set(a["capabilities"])]
        assert {a["actor_id"] for a in shared} >= {"p1","p2"}


@pytest.mark.parametrize("prompt", [
    "You are responsible for coordinating the team's work and discussing editorial judgments.",
    "You are responsible for understanding the request, shaping the overall technical approach, and coordinating delivery.",
    "You are responsible for setting the investment objectives and portfolio direction, and explaining trade-offs.",
])
def test_authority_from_the_duties_without_access_to_an_actor_name(prompt):
    rows = press()
    rows[2]["instructions"] = prompt
    rows[0].update(name="Director-in-Chief", actor_id="lead")
    assert recognize_roster(rows)["leader_id"] == "p3"
    with pytest.raises(ValueError, match="explicitly assigned"):
        recognize_roster(rows,leader_id="lead")


@pytest.mark.parametrize("prompt", [
    "You must not coordinate the team or allocate work to its members.",
    "You help coordinate the whole team under another member's supervision.",
    "You report to the person who assigns tasks to the others.",
    "You are the leader of the team only if authorized by its current lead.",
    "Another member will lead the team. You own the event posters.",
])
def test_mentions_and_negated_delegation_do_not_gain_authority(prompt):
    rows = press()
    rows[2]["instructions"] = prompt
    with pytest.raises(LeaderClarificationRequired) as error:
        recognize_roster(rows)
    assert {"p1","p2","p4"} <= set(error.value.candidates)


def test_local_coordination_and_senior_titles_do_not_override_leader():
    members = press()
    members[1]["instructions"] = "You coordinate the team's photography bookings."
    assert recognize_roster(members)["leader_id"] == "p3"
    members[1]["instructions"] = "You assign work to the photography interns."
    assert recognize_roster(members)["leader_id"] == "p3"
    members[1]["instructions"] = "You do not lead the team. You assign tasks to the proofreaders."
    assert recognize_roster(members)["leader_id"] == "p3"


def test_shared_authority_requests_clarification_even_if_model_offers_a_guess():
    rows = press()
    rows[0]["instructions"] = "You lead the entire group."
    model = MockModelClient([{"leader_id":"p1","evidence":rows[0]["instructions"]}])
    with pytest.raises(LeaderClarificationRequired) as error:
        recognize_roster(rows,model=model)
    assert set(error.value.candidates) == {"p1","p3"}
    assert recognize_roster(rows,model=model,leader_id="p1")["recognition"] == "human"
    with pytest.raises(ValueError, match="eligible"):
        recognize_roster(rows,leader_id="p2")


def test_semantic_resolution_requires_exact_grounded_authority_for_its_own_actor():
    rows = press()
    unusual = "When the four proposals diverge, the casting vote rests with you."
    rows[1]["instructions"] += " " + unusual
    rows[2]["instructions"] = "Prepare the visitor information sheet."
    result = recognize_roster(rows,model=MockModelClient([{"leader_id":"p2","evidence":unusual}]))
    assert result["leader_id"] == "p2" and result["recognition"] == "model" and result["leader_evidence"] == unusual
    for ident, quote in [("p1",unusual),("p2","casting vote"),("p3",rows[2]["instructions"]),("outsider",unusual)]:
        with pytest.raises(LeaderClarificationRequired):
            recognize_roster(rows,model=MockModelClient([{"leader_id":ident,"evidence":quote}]))


def test_zip_and_utf8_original_markdown_blocks_and_ambiguous_pack(tmp_path):
    data = markdown(press()).replace("\n","\r\n").encode("utf-8-sig")
    bundle = tmp_path/"test.zip"
    with ZipFile(bundle,"w") as arc:
        arc.writestr("Arbitrary folder/01_role_initialization.md",data)
        arc.writestr("__MACOSX/01_role_initialization.md",b"ignored")
    assert read_roster(bundle) == press()
    with ZipFile(bundle,"a") as arc:
        arc.writestr("Another scene/01_role_initialization.md",data)
    with pytest.raises(ValueError, match="one scenario"):
        read_roster(bundle)


@pytest.mark.parametrize("kind", ["short","repeated","reserved","malformed","empty"])
def test_bad_rosters_fail_before_assigning_any_authority(tmp_path,kind):
    rows = press()
    if kind == "short":
        rows.pop()
    if kind == "repeated":
        rows[-1]["actor_id"] = rows[0]["actor_id"]
    if kind == "reserved":
        rows[-1]["actor_id"] = "human"
    if kind == "empty":
        rows[-1]["instructions"] = "  "
    text = markdown(rows)
    if kind == "malformed":
        text = text.replace("```text", "```md", 1)
    (tmp_path / "01_role_initialization.md").write_text(text, encoding="utf-8")
    with pytest.raises(ValueError):
        read_roster(tmp_path)
