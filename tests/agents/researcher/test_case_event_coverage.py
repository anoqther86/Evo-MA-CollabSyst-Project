"""Explicit two-axis coverage is separate from quote provenance and semantic validation."""
import json
from pathlib import Path

import pytest

from evo_ma.agents.researcher.case_coverage import case_event_axes, requests_source_boundary, unrecorded_cells
from evo_ma.agents.researcher import v4
from evo_ma.contracts import AgentContext, ErrorInfo, ModelResult, TaskInput
from test_proposal_audit import audits, run
from test_researcher_v2 import task


GOAL = "For each of the modes cold and warm, describe what happens at startup and shutdown."


def question(goal=GOAL):
    return task().model_copy(update={"goal": goal, "acceptance": []})


def finding(text, limits="The cited case only."):
    return {"statement": text, "limitations": limits}


def cells(claims, gaps=(), goal=GOAL, boundary=False):
    handoff = {"gaps": [{"reason": reason} for reason in gaps]}
    return [(row["case"], row["event"]) for row in
            unrecorded_cells(case_event_axes(question(goal)), claims, handoff, boundary_answers=boundary)]


@pytest.mark.parametrize("goal", [
    "Compare cold and warm. Discuss startup and shutdown.",
    "Compare cold at startup and warm at shutdown respectively.",
    GOAL + " Skip cold shutdown.",
    "比较启动和停止，另外请列出在线和离线模式。",
    "请比较在线、离线两种模式下，启动和停止分别如何处理？无需比较离线停止。",
])
def test_no_unrequested_cartesian_product(goal):
    assert case_event_axes(question(goal)) is None


def test_respectively_changes_only_its_own_clause_and_preserves_explicit_both():
    expected = (("cold", "warm"), ("startup", "shutdown"))
    assert case_event_axes(question(GOAL + " Label the two rows C and W, respectively.")) == expected
    assert case_event_axes(question(GOAL.replace("at startup", "at both startup").replace(".", ", respectively."))) == expected
    assert case_event_axes(question(GOAL.replace(".", ", respectively."))) is None


def test_bounded_public_axes_and_compound_adjacent_identifiers():
    assert case_event_axes(question()) == (("cold", "warm"), ("startup", "shutdown"))
    goal = "请比较x=0、x=1与y=2两种情形下，启动和停止分别如何处理？"
    assert case_event_axes(question(goal)) == (("x=0", "x=1与y=2"), ("启动", "停止"))
    assert cells([finding("当x=0时，启动和停止均返回空值。"),
                  finding("当x=1且y=2时，启动和停止均刷新记录。")], goal=goal) == []


def test_distinct_scoped_outcomes_and_explicit_partial_gaps():
    first = finding("Cold resets the counter at startup.", "At shutdown the counter freezes.")
    second = finding("Warm resumes the counter at startup.")
    assert cells([first, second]) == [("warm", "shutdown")]
    assert cells([first, second], ["There is no evidence for warm at shutdown."]) == []
    assert cells([first, second], ["Cold has no evidence at shutdown."]) == [("warm", "shutdown")]
    assert cells([finding("Both cold and warm reset at startup and shutdown.")]) == []


@pytest.mark.parametrize("empty", [
    "Warm: startup and shutdown.", "Warm events include startup and shutdown.",
    "Warm: what happens at startup and shutdown?", "Warm: startup and shutdown are documented.",
    "Warm has no data on startup and shutdown.", "Warm startup and shutdown are not covered.",
])
def test_inventory_questions_or_unresolved_limits_cannot_establish_complete(empty):
    supported = finding("Cold resets at startup and shutdown.")
    assert cells([supported, finding(empty)]) == [("warm", "startup"), ("warm", "shutdown")]
    assert cells([supported, finding("Warm is a separate mode.", empty)]) == [("warm", "startup"), ("warm", "shutdown")]


def test_user_request_for_documented_boundaries_does_not_convert_generic_ignorance_to_an_answer():
    supported = finding("Cold resets at startup and shutdown.")
    specific = finding("Warm resumes at startup.", "At shutdown the specification does not specify a shutdown guarantee.")
    assert cells([supported, specific]) == [("warm", "shutdown")]
    assert cells([supported, specific], boundary=True) == []
    generic = finding("Warm resumes at startup.", "At shutdown: no data.")
    assert cells([supported, generic], boundary=True) == [("warm", "shutdown")]


def test_scope_does_not_bleed_from_other_conditions_or_from_their_literal_sources():
    unrelated = finding("Cold persists at startup and shutdown.")
    unrelated["quote"] = "Warm persists at startup and shutdown."
    option = finding("Either cold drains at shutdown or warm resumes at startup. The latter saves a lookup.")
    assert cells([unrelated, option]) == [("warm", "shutdown")]


def test_attributed_boundary_survives_same_case_clause_break_and_never_transfers_to_another_case():
    source = finding("This passage states that warm resets at startup.",
                     "It does not specify a shutdown guarantee.")
    assert cells([source], boundary=True) == [("cold", "startup"), ("cold", "shutdown")]
    unrelated = finding("Cold resets at startup.", "It does not specify a shutdown guarantee.")
    assert cells([source, unrelated], boundary=True) == [("cold", "shutdown")]
    vague = finding("This passage states that warm resets at startup.", "At shutdown we have no data on the guarantee.")
    assert ("warm", "shutdown") in cells([vague], boundary=True)
    changed = finding("The manual establishes warm startup and shutdown are delayed.",
                      "Cold at startup is not covered. It does not specify a shutdown guarantee.")
    assert cells([changed], boundary=True) == [("cold", "startup"), ("cold", "shutdown")]
    assert ("warm", "shutdown") in cells([source], boundary=False)


def test_source_scope_boundaries_and_assignment_paraphrases_in_the_two_real_drafts():
    archive = Path(v4.__file__).resolve().parents[4] / "docs/reports/role_b_python_acceptance_20261120"
    for trial, call in [(1, 4), (2, 2)]:
        root = archive / f"trial-{trial}"
        bound = TaskInput.model_validate(json.loads((root / "public/input.json").read_text(encoding="utf-8"))["task"])
        state = json.loads((root / f"call-{call:02d}-result.json").read_text(encoding="utf-8"))["result"]["content"]["resume_state"]
        missing = unrecorded_cells(case_event_axes(bound), state["claims"], state["handoff"], boundary_answers=True)
        assert {"case": "delete=False", "event": "正常退出 with"} in missing
        assert {"case": "delete=False", "event": "对象最终化"} not in missing
        assert {"case": "delete=False", "event": "关闭文件"} not in missing


def test_shared_gap_predicate_covers_only_the_individually_named_pairs():
    gap = "Cold at startup, as well as warm at shutdown, have no data."
    assert cells([], [gap]) == [("cold", "shutdown"), ("warm", "startup")]
    assert len(cells([], ["Cold at startup, as well as warm at shutdown."])) == 4


def test_compact_pair_lists_bind_only_the_registered_pairs_to_a_shared_gap():
    assert cells([], ["cold–startup, warm–shutdown: no evidence."]) == [
        ("cold", "shutdown"), ("warm", "startup")]
    goal = "请比较在线、离线两种模式下，启动和停止分别如何处理？"
    gap = "在线-启动、离线-停止这些题目要求的配对缺少独立的保证。"
    assert cells([], [gap], goal=goal) == [("在线", "停止"), ("离线", "启动")]
    assert len(cells([], ["在线-启动、离线-停止。"], goal=goal)) == 4
    assert cells([], [gap.replace("离线-停止", "其他-停止")], goal=goal) == [
        ("在线", "停止"), ("离线", "启动"), ("离线", "停止")]


def test_cross_language_event_stays_with_the_named_case_and_the_same_kind_of_exit():
    goal = "请比较在线、离线两种模式下，正常退出 with 和对象最终化分别如何处理？"
    for body in ["在线 flushes on context manager exit.", "在线在离开 with 时刷新记录。"]:
        assert cells([finding(body)], goal=goal) == [
            ("在线", "对象最终化"), ("离线", "正常退出 with"), ("离线", "对象最终化")]
    for body in ["在线 flushes on process exit.", "在线 flushes on exceptional context manager exit.",
                 "在线 resumes normal operation on exceptional context manager exit.", "在线: context manager exit."]:
        assert len(cells([finding(body)], goal=goal)) == 4
    paired = "在线 flushes on normal context manager exit, whereas 离线 flushes on exceptional context manager exit."
    assert cells([finding(paired)], goal=goal) == [
        ("在线", "对象最终化"), ("离线", "正常退出 with"), ("离线", "对象最终化")]


def test_actual_addendum_draft_records_requested_pairs_without_using_quotes_as_answers():
    folder = Path(v4.__file__).resolve().parents[4] / "docs/reports/role_b_scope_coverage_20261120/scope-addendum/live"
    bound = TaskInput.model_validate(json.loads((folder / "public/input.json").read_text(encoding="utf-8"))["task"])
    state = json.loads((folder / "call-02-result.json").read_text(encoding="utf-8"))["result"]["content"]["resume_state"]
    axes = case_event_axes(bound)
    assert unrecorded_cells(axes, state["claims"], state["handoff"], boundary_answers=True) == []
    # C2 itself establishes an unqualified context exit under both named flags;
    # the metadata and the other examples do not establish that relation.
    missing = unrecorded_cells(axes, [state["claims"][1]], {}, boundary_answers=True)
    assert {"case": "delete=True 且 delete_on_close=False", "event": "正常退出 with"} not in missing
    assert {"case": "delete=False", "event": "正常退出 with"} in missing
    gaps_only = unrecorded_cells(axes, [], state["handoff"])
    assert len(gaps_only) == 4 and {"case": "delete=False", "event": "正常退出 with"} not in gaps_only


def test_fresh_partial_first_draft_records_eight_named_cells_and_only_implies_close_for_delayed_deletion():
    root = Path(v4.__file__).resolve().parents[4] / "docs/reports/role_b_scope_coverage_20261120/fresh"
    bound = TaskInput.model_validate(json.loads((root / "public/input.json").read_text(encoding="utf-8"))["task"])
    state = json.loads((root / "call-01-result.json").read_text(encoding="utf-8"))["result"]["content"]["resume_state"]
    axes = case_event_axes(bound)
    assert unrecorded_cells(axes, state["claims"], state["handoff"], boundary_answers=True) == [
        {"case": "delete=True 且 delete_on_close=False", "event": "关闭文件"}]
    assert {"case": "delete=False", "event": "正常退出 with"} in unrecorded_cells(
        axes, [state["claims"][4]], {}, boundary_answers=True)


@pytest.mark.parametrize("trial,call", [(1, 4), (2, 2)])
def test_archived_accepted_and_blocked_proposals_receive_a_specific_unmatched_cell_repair(trial, call):
    directory = Path(v4.__file__).resolve().parents[4] / f"docs/reports/role_b_python_acceptance_20261120/trial-{trial}"
    packet = json.loads((directory / "public/input.json").read_text(encoding="utf-8"))
    proposal = json.loads((directory / f"call-{call:02d}-result.json").read_text(encoding="utf-8"))["result"]["content"]
    ctx, bound = AgentContext.model_validate(packet["context"]), TaskInput.model_validate(packet["task"])
    assert requests_source_boundary(bound)
    missing = unrecorded_cells(case_event_axes(bound), proposal["resume_state"]["claims"], proposal["resume_state"]["handoff"],
                               boundary_answers=True)
    assert {"case": "delete=False", "event": "正常退出 with"} in missing
    _, model, logs = run([proposal, ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="end offline replay"))],
                         context=ctx, public_task=bound)
    assert not audits(logs)
    feedback = model.prompts[1][-1]["content"]
    assert "CASE_EVENT_COVERAGE_MISSING" in feedback and "prior_proposal" in feedback
    assert "正常退出 with" in feedback and "PARTIAL" in feedback
