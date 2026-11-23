from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.config import Settings
from evo_ma.integration.console_events import GroupFeed, debug_lines
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import read_roster, recognize_roster
from evo_ma.runtime.store import atomic_json


@pytest.fixture
def team(tmp_path):
    room = NativeTeam(Settings(tmp_path), "hall")
    fixture = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    room.create(recognize_roster(read_roster(fixture)), [], 1, 600, "offline", "local_only", 2, 2)
    return room


def plan(review=True):
    orders = [{"id":"write","actor_id":"quill","capability":"produce","goal":"Write the sign.",
               "acceptance":["Name the gate."],"tools":["files.write","artifacts.export"],
               "outputs":["gate.txt"],"depends_on":[]}]
    if review:
        orders.append({"id":"check","actor_id":"reed","capability":"review","goal":"Verify the gate.",
                       "acceptance":["Read the gate name."],"tools":["files.read"],"outputs":[],"depends_on":["write"]})
    return {"deliverables":["gate.txt"],"orders":orders}


def test_legacy_block_resumes_in_place_through_independent_review(team):
    text = "Use the east gate."
    author = {"kind":"submit","summary":"Named the gate.","files":[{"name":"gate.txt","text":text}]}
    review = {"kind":"review","verdict":"pass","items":[{"name":"gate.txt","sha256":sha256(text.encode()).hexdigest(),
              "verdict":"pass","reason":"The sign directs visitors to the east gate.","correction":""}]}
    start = team.start(goal="Publish a notice.", script=[plan(False), plan(), author, review,
        {"decision":"deliver","name":"","reason":"The submitted sign matches its independent review."}])
    assert start["status"] == "BLOCKED"
    state = read(team.path)
    run = state["runs"][0]
    run.pop("rejected_plan")
    run["error"] = run["decision_retry"] = "Missing a producer and independent review for gate.txt"
    atomic_json(team.path, state)
    reopened = NativeTeam(team.settings, team.session_id)
    before = reopened.view(state)
    assert before["plan_recovery"] == "available" and any("/resume" in line for line in debug_lines(before))
    assert any("/resume" in line for line in GroupFeed().observe(before))
    after = reopened.resume()
    assert after["status"] == "AWAITING_HUMAN" and after["run_id"] == start["run_id"]
    assert after["delivery"]["files"] == [after["reviews"][0]["ref"]]
    assert after["delivery"]["files"][0]["owner"] == "quill" and after["reviews"][0]["actor_id"] == "reed"


def test_last_planning_recovery_is_automatic_and_bounded(team):
    state = read(team.path)
    state["mode"] = "live"
    atomic_json(team.path,state)
    calls = []
    def bad_plan(messages, schema, budget):
        calls.append(messages)
        return SimpleNamespace(ok=True, content=plan(False))
    team._client = SimpleNamespace(generate_json=bad_plan)
    first = team.start(goal="Write and review the sign.")
    assert len(calls) == 3 and first["plan_recovery"] == "used"
    assert "rejected_plan" not in first and not first["orders"]
    second = team.resume()
    assert len(calls) == 3 and second["status"] == "BLOCKED" and second["plan_recovery"] == "used"
    assert second["internal_blocker"]["stage"] == "plan" and second["internal_blocker"]["available_versions"] == []
    assert any("/files" in line and "/continue" in line for line in debug_lines(second))
    assert team.resume()["status"] == "BLOCKED" and len(calls) == 3


@pytest.mark.parametrize("limit",[300,53])
def test_timeout_without_a_plan_uses_compact_bounded_retry_then_preserves_validation(team,limit):
    state = read(team.path)
    state["mode"] = "live"
    atomic_json(team.path,state)
    goal = "Write and independently check a notice giving the gate name."
    attempts = []
    def generate(messages,schema,budget):
        attempts.append((messages,schema,budget.remaining_seconds))
        if len(attempts) == 1:
            team._client.last_transport_error = "timeout"
            return SimpleNamespace(ok=False,error=SimpleNamespace(code="TIMEOUT"))
        team._client.last_transport_error = None
        return SimpleNamespace(ok=True,content=plan(False))
    team._client = SimpleNamespace(generate_json=generate)
    final = team.start(goal=goal,timeout_seconds=limit,delegate_routine=True)
    assert final["status"] == "BLOCKED" and not final["orders"]
    first, compact, validation = attempts
    assert first[2] == 45 and min(74,limit-1) <= compact[2] <= min(75,limit) and validation[2] == 45
    assert "previous planning request timed out" in compact[0][0]["content"]
    assert len(compact[0][0]["content"]) < len(first[0][0]["content"])
    assert first[1] == compact[1] == validation[1]
    initial, retried = (json.loads(attempt[0][1]["content"]) for attempt in (first,compact))
    assert initial["requester_task"] == retried["requester_task"] == goal
    for field in ("team","your_teacher_role","available_tools","source_access","requester_updates","supplied_files"):
        assert initial[field] == retried[field]
    assert validation[0][-1]["content"]["previous_order_structure"]["deliverables"] == ["gate.txt"]
    assert "lacks independent review" in final["error"]


@pytest.mark.parametrize("kind", ["expired", "provider"])
def test_no_new_call_after_deadline_or_provider_failure(team,kind):
    start = team.start(goal="Make a sign.", script=[plan(False), {"question":"Unexpected retry."}])
    assert start["status"] == "BLOCKED"
    state = read(team.path)
    run = state["runs"][0]
    if kind == "expired":
        run["deadline"] = run["started_at"] - 1
    else:
        run.pop("rejected_plan")
        run["error"] = "Model did not return a valid decision: service unavailable"
    atomic_json(team.path, state)
    after = team.resume()
    assert after["status"] == ("TIMED_OUT" if kind == "expired" else "BLOCKED")
    assert "plan_recovery" not in after and not any("/resume" in line for line in debug_lines(after))
    assert read(team.path)["runs"][0]["script"] == [{"question":"Unexpected retry."}]
