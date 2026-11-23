"""Synthetic model frames drive the installed role. No network or model credentials."""
import io
import json
import subprocess
import sys

import pytest

from evo_ma.contracts import Budget, RoleExecutionResult
from evo_ma.integration.role_stdio import MAX_FRAME_BYTES, _BrokerModel, run_worker
from evo_ma.integration.scenarios import build_scenario


def _initial(role="coordinator", private=False):
    scenario = build_scenario("dispatch")
    actor = next(item for item in scenario["actors"] if item["slot"] == role)
    scope = scenario["scope_id"]
    if private:
        scope = f"private:{role}:dispatch"
        scenario = {**scenario, "scope_id": scope, "actors": [actor], "participants": ["human", role]}
    return {
        "request": {
            "mode": "real", "execution_id": "step-one",
            "task": {"run_id": "r1", "task_id": "t1", "assigned_agent": role, "scope_id": scope,
                     "goal": "Report that the package is ready."},
            "context": {"scenario": {**scenario, **actor}},
        },
        "tool_catalog": ["files.read"],
    }


def _response():
    return {"kind": "model_result", "result": {
        "ok": True, "provider": "hkgai", "model": "synthetic",
        "usage": {"calls": 1, "total_tokens": 7},
        "content": {"kind": "submit", "task_id": "t1", "payload": {
            "result_type": "answer", "summary": "The package is ready.",
            "artifact_refs": [], "evidence_event_ids": []}},
    }}


def _lines(*frames):
    return b"".join(json.dumps(frame).encode() + b"\n" for frame in frames)


def _exchange(role, frames):
    writer = io.BytesIO()
    code = run_worker(role, io.BytesIO(frames), writer)
    return code, [json.loads(line) for line in writer.getvalue().splitlines()]


def test_installed_worker_exchanges_one_model_frame_and_one_validated_result():
    worker = subprocess.run(
        [sys.executable, "-I", "-m", "evo_ma.role_worker", "--team-role", "coordinator"],
        input=_lines(_initial(), _response()), capture_output=True, timeout=30,
    )
    assert worker.returncode == 0
    model, terminal = map(json.loads, worker.stdout.splitlines())
    assert set(model) == {"kind", "messages", "schema"} and model["kind"] == "model"
    assert model["schema"]["title"] == "AgentReply"
    assert "desk_lead" in json.dumps(model["messages"])
    assert terminal["kind"] == "result"
    result = RoleExecutionResult.model_validate(terminal["result"])
    assert result.mode == "real" and result.execution_id == "step-one"
    assert result.ok and result.reply.kind == "submit" and result.usage.total_tokens == 7


def test_private_actor_does_not_receive_other_actors_in_model_prompt():
    role = "researcher"
    code, (model, terminal) = _exchange(role, _lines(_initial(role, private=True), _response()))
    assert code == 0 and terminal["result"]["reply"]["kind"] == "submit"
    prompt = json.dumps(model["messages"])
    assert "records_analyst" in prompt and "desk_lead" not in prompt and "builder" not in prompt


@pytest.mark.parametrize("role,worker", [
    ("coordinator", "ModelCoordinator"), ("researcher", "TeamResearcher"),
    ("coder", "TeamCoder"), ("reviewer", "TeamReviewer"),
])
def test_actual_worker_receipts_from_legacy_roster_keep_fixed_slot_and_teacher_instructions(role, worker):
    frame = _initial(role, private=True)
    scenario = frame["request"]["context"]["scenario"]
    actor = scenario["actors"][0]
    actor.update(implementation="persona", instructions="Follow the archive team's accession policy.")
    scenario.update(actor)
    code, (model, terminal) = _exchange(role, _lines(frame, _response()))
    assert code == 0
    result = RoleExecutionResult.model_validate(terminal["result"])
    assert result.implementation == worker and result.reply.kind == "submit"
    assert actor["instructions"] in json.dumps(model["messages"])
    assert actor["actor_id"] in json.dumps(model["messages"])


@pytest.mark.parametrize("mismatch", ["mode", "slot", "scope", "actor_id", "message", "participants"])
def test_worker_rejects_unbound_role_or_scope_before_exposing_a_prompt(mismatch):
    initial = _initial(private=True)
    request = initial["request"]
    scope = request["context"]["scenario"]
    if mismatch == "mode":
        request["mode"] = "mock"
    elif mismatch == "slot":
        request["task"]["assigned_agent"] = "coder"
    elif mismatch == "scope":
        scope["scope_id"] = "private:coder:other"
    elif mismatch == "actor_id":
        scope["actor_id"] = "someone-else"
    elif mismatch == "participants":
        scope["participants"] = ["human", "coder"]
    else:
        request["context"]["messages"] = [
            {"message_id": "m1", "scope_id": "private:coder:other", "sender": "human", "content": "sensitive"}
        ]
    code, (terminal,) = _exchange("coordinator", _lines(initial))
    assert code in {2, 3} and terminal["kind"] == "result"
    assert terminal["result"]["error"]["code"] == "PERMISSION_DENIED"
    assert "sensitive" not in json.dumps(terminal)


@pytest.mark.parametrize("packet", [
    b'{"request":{},"request":{},"tool_catalog":[]}\n',
    b"null\n",
    b"\xff\n",
    b"{" + b" " * MAX_FRAME_BYTES + b"}\n",
    b'{"request":{},"tool_catalog":[]}',
])
def test_malformed_first_frame_yields_only_a_bounded_error(packet):
    code, (terminal,) = _exchange("coordinator", packet)
    assert code == 2 and terminal["kind"] == "result"
    assert terminal["result"]["error"]["code"] == "INVALID_REPLY"
    assert len(json.dumps(terminal)) < 1024


def test_rejected_controller_response_stops_without_another_model_exchange():
    response = _response()
    response["kind"] = "unexpected"
    code, frames = _exchange("coordinator", _lines(_initial(), response))
    assert code == 3 and [frame["kind"] for frame in frames] == ["model", "result"]
    assert not frames[-1]["result"]["ok"]


def test_broker_refuses_second_model_call_without_forwarding_it():
    writer = io.BytesIO()
    model = _BrokerModel(io.BytesIO(_lines(_response(), _response())), writer)
    assert model.generate_json([], {}, Budget()).ok
    with pytest.raises(ValueError, match="at most one"):
        model.generate_json([], {}, Budget())
    assert len(writer.getvalue().splitlines()) == 1
