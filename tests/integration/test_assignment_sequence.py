import json
from zipfile import ZipFile

import pytest

from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.integration.task_intake import read_task_pack
from test_sessions import InterruptedController, OFFLINE_POST


def test_two_requested_revisions_share_a_task_then_approve_starts_next_only_once(tmp_path):
    controller = InterruptedController()
    team = Sessions(tmp_path, controller)
    team.create(build_scenario("labels"), "offline", task_queue=["label", "ship", "receipt"], session_seconds=600)
    with pytest.raises(ValueError, match="No assignment"):
        team.post("labels", "label", revision_of="unopened", options=OFFLINE_POST)
    initial = team.start("labels", options=OFFLINE_POST)
    first = initial["run_id"]
    assert "ship" not in json.dumps(controller.runs[first]["messages"])
    for count, feedback in enumerate(["Add the weight.", "Also show the packed volume."], 1):
        review = initial["delivery_review"]
        reply = team.review_delivery("labels", initial["run_id"], review["delivery_id"], "revise", feedback=feedback)
        repeated = team.review_delivery("labels", initial["run_id"], review["delivery_id"], "revise", feedback=feedback)
        assert repeated["followup_run_id"] == reply["followup_run_id"]
        initial = reply["current_assignment"]
        entry = team._load("labels")["runs"][-1]
        assert initial["assignment_id"] == first and initial["revision_round"] == count
        assert entry["requester_revision"]["source_run_id"] == review["run_id"]
        assert entry["requester_revision"]["feedback"] == feedback and entry["clock_plan"]["task_number"] == 1
    third = team.review_delivery("labels", initial["run_id"], initial["delivery_review"]["delivery_id"],
                                 "revise", feedback="One more change.")
    assert third["status"] == "LIMIT_REACHED" and controller.create_count == 3
    assert third["current_result"]["delivery_id"] == initial["delivery_review"]["delivery_id"]
    with pytest.raises(ValueError, match="Outstanding"):
        team.review_delivery("labels", initial["run_id"], third["delivery_id"], "approve")
    assert team.status("labels")["deferred_revision"]["feedback"] == "One more change."
    accepted = team.review_delivery("labels", initial["run_id"], initial["delivery_review"]["delivery_id"], "accept-current")
    second = accepted["current_assignment"]
    assert second["goal"] == "ship" and second["task_number"] == 2 and second["revision_round"] == 0
    assert "receipt" not in [row["content"] for row in controller.runs[second["run_id"]]["messages"]]
    last = team.review_delivery("labels", second["run_id"], second["delivery_review"]["delivery_id"], "approve")["current_assignment"]
    assert last["task_number"] == 3 and last["goal"] == "receipt"
    terminal = team.review_delivery("labels", last["run_id"], last["delivery_review"]["delivery_id"], "approve")
    assert terminal["next_action"] == "session_finished" and controller.create_count == 5


def test_crash_after_new_run_snapshot_replays_same_decision_without_duplicate(tmp_path):
    controller = InterruptedController()
    team = Sessions(tmp_path, controller)
    team.create(build_scenario("crew"), "offline", task_queue=["one", "two"])
    status = team.start("crew", options=OFFLINE_POST)
    delivery = status["delivery_review"]
    controller.fail_once = True
    with pytest.raises(OSError, match="interrupted"):
        team.review_delivery("crew", status["run_id"], delivery["delivery_id"], "approve")
    recovered = Sessions(tmp_path, controller).review_delivery("crew", status["run_id"], delivery["delivery_id"], "approve")
    assert recovered["current_assignment"]["goal"] == "two" and controller.create_count == 2


def test_explicit_interim_acceptance_hands_only_the_submitted_version_to_next_task(tmp_path):
    team = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    team.create(build_scenario("lab"), "offline", task_count=2)
    producer = [{"kind":"tool","payload":{"tool_name":"files.write","arguments":{"path":"notes.md","content":"Finding A"}}},
                {"kind":"tool","payload":{"tool_name":"artifacts.export","arguments":{"paths":["notes.md"]}}},
                {"kind":"submit","payload":{"result_type":"answer","summary":"Finding A","artifact_refs":"$LAST_EXPORT_ARTIFACTS",
                                            "evidence_event_ids":[]}}]
    from test_coordinator_recovery import plan, FAIL
    first = team.post("lab", "Prepare two exhibits", options={"scripts":{"coordinator":[plan("one"), FAIL], "coder":producer}})
    current = first["current_result"]
    assert first["status"] == "FAILED" and not current["independent_approval"] and len(current["documents"]) == 1
    ref = current["documents"][0]["ref"]
    assert team.artifact("lab", ref["artifact_id"], ref["version"])["files"] == {"notes.md":"Finding A"}
    with pytest.raises(ValueError, match="complete delivery"):
        team.review_delivery("lab", first["run_id"], current["delivery_id"], "approve")
    with pytest.raises(ValueError, match="requester must approve"):
        team.post("lab", "Count exhibits", options=OFFLINE_POST)
    receipt = team.review_delivery("lab", first["run_id"], current["delivery_id"], "accept-current")
    assert receipt["status"] == "ACCEPTED_CURRENT"
    second = team.post("lab", "Count exhibits", options=OFFLINE_POST)
    assert second["imported_artifacts"][0]["ref"] == ref


def test_task_packet_reads_one_scenario_and_orders_future_goals(tmp_path):
    archive = tmp_path / "packet.zip"
    with ZipFile(archive, "w") as out:
        for i in (3, 1, 2):
            out.writestr(f"scenario_2_newsroom 2/0{i+1}_task_{i}.md", f"# Task {i}\n\n```text\nGoal {i}\n```\n")
        out.writestr("scenario_1_software_engineering/02_task_1.md", "Other topic")
        out.writestr("__MACOSX/scenario_2_newsroom 2/02_task_1.md", "ignore")
    assert read_task_pack(archive, "newsroom") == ["Goal 1", "Goal 2", "Goal 3"]
    (tmp_path / "task_2.txt").write_text("B")
    with pytest.raises(ValueError, match="consecutive"):
        read_task_pack(tmp_path)


def test_requester_can_advance_unsigned_after_rework_without_signing_any_version(tmp_path):
    controller = InterruptedController()
    team = Sessions(tmp_path, controller)
    team.create(build_scenario("labels"), "offline", task_queue=["prepare", "audit"])
    first = team.start("labels", options=OFFLINE_POST)
    revised = team.review_delivery("labels",first["run_id"],first["delivery_review"]["delivery_id"],
                                   "revise",feedback="Explain the weights.")["current_assignment"]
    args = ("labels",revised["run_id"],revised["delivery_review"]["delivery_id"],"continue-unsigned")
    with pytest.raises(ValueError, match="explicit requester"):
        team.review_delivery(*args, provenance="coordinator")
    next_task = team.review_delivery(*args, feedback="Proceed to the independent audit.")
    assert next_task["status"] == "CONTINUED_UNSIGNED"
    assert next_task["current_assignment"]["goal"] == "audit"
    assert next_task["current_assignment"]["task_number"] == 2
    replay = team.review_delivery(*args, feedback="Proceed to the independent audit.")
    assert replay["followup_run_id"] == next_task["followup_run_id"]
    prior = team.export("labels")["runs"][1]
    assert prior["delivery_review"]["status"] == "UNSIGNED"
    assert prior["progression_decision"]["status"] == "CONTINUED_UNSIGNED"
    assert any("Proceed to the independent audit." in m["content"] for m in prior["messages"])
    assert "delivery_decision" not in team._load("labels")["runs"][1]
    assert not next_task["current_assignment"]["imported_artifacts"]


def test_incomplete_task_allows_explicit_next_without_accepting_staged_files(tmp_path):
    from test_coordinator_recovery import FAIL
    team = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    team.create(build_scenario("lab"), "offline", task_count=2)
    first = team.post("lab","Prepare the findings",options={"scripts":{"coordinator":[FAIL]}})
    packet = first["current_result"]
    assert not packet["documents"]
    with pytest.raises(ValueError, match="requester must approve"):
        team.post("lab","Unrelated task", options=OFFLINE_POST)
    with pytest.raises(ValueError, match="No matching"):
        team.review_delivery("lab",first["run_id"],"other","continue-unsigned")
    rejected = team.review_delivery("lab",first["run_id"],packet["delivery_id"],"reject")
    assert rejected["status"] == "REJECTED"
    with pytest.raises(ValueError, match="requester must approve"):
        team.post("lab","Unrelated task", options=OFFLINE_POST)
    receipt = team.review_delivery("lab",first["run_id"],packet["delivery_id"],"continue-unsigned")
    assert receipt["next_action"] == "await_next_task"
    assert team.status("lab")["current_result"]["status"] == "REJECTED"
    original = team._load("lab")["runs"][0]
    assert original["delivery_decision"]["status"] == "REJECTED"
    assert original["progression_decision"]["status"] == "CONTINUED_UNSIGNED"
    with pytest.raises(ValueError, match="revision must retry"):
        team.post("lab",first["goal"],revision_of=first["run_id"])
    second = team.post("lab","Unrelated task", options=OFFLINE_POST)
    assert not second["imported_artifacts"] and second["task_number"] == 2


def test_incomplete_recoveries_have_their_own_finite_limit(tmp_path):
    from test_coordinator_recovery import FAIL
    team = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    team.create(build_scenario("lab"), "offline", task_count=2, max_revisions=2, max_recoveries=1)
    first = team.post("lab", "Produce a chart.", options={"scripts": {"coordinator": [FAIL]}})
    second = team.post("lab", first["goal"], revision_of=first["run_id"])
    assert (second["recovery_round"], second["requester_revision_round"]) == (1, 0)
    with pytest.raises(ValueError, match="recovery limit"):
        team.post("lab", first["goal"], revision_of=second["run_id"])
    assert len(team._load("lab")["runs"]) == 2


def test_legacy_recovery_of_failed_customer_edit_counts_the_original_request_once():
    from evo_ma.integration.assignment_sequence import continuation_counts
    feedback = {"source_run_id":"original", "feedback":"Change the title."}
    rows = [
        {"run_id":"original", "delivery_decision":{"status":"CHANGES_REQUESTED"}},
        {"run_id":"first-edit", "revision_of":"original", "requester_revision":feedback},
        {"run_id":"resumed-edit", "revision_of":"first-edit", "requester_revision":feedback},
    ]
    assert continuation_counts({"runs":rows}, rows[-1]) == {"requester_revision_round":1, "recovery_round":1}
