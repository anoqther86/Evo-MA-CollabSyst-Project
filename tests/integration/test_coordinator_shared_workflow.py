"""Requester scope and an unapproved deployment limitation, with local model responses."""
import json

import httpx

from evo_ma.config import Settings
from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.integration import engine
from evo_ma.integration.coordinator import ModelCoordinator
from evo_ma.integration.model import TrustedModelClient
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.providers.mock import MockModelClient


GOAL = "A field crew releases sample custody; the depot signs for it from a separate terminal."
CRITERION = "The depot can see the field crew's handoff and the crew can see the depot's signature."
LIMIT = "The available test exercised one terminal; the depot could not see the field handoff."
ANSWER = "Keep the two-terminal requirement; a single-terminal demonstration is insufficient."


def test_shared_custody_uses_requester_scope_at_assignment_and_handoff(tmp_path, monkeypatch):
    question = "Only one terminal has been demonstrated. Would a single-terminal prototype be acceptable?"
    decisions = iter([
        {"kind": "plan", "payload": {"items": [{"local_key": "trial", "proposed_agent": "researcher",
            "goal": "Check the sample handoff from both terminals.", "acceptance": [CRITERION]}],
            "updates": [], "wait_for": [{"local_key": "trial"}]}},
        {"kind": "submit", "payload": {"result_type": "answer", "summary": LIMIT,
                                     "artifact_refs": [], "evidence_event_ids": []}},
        {"kind": "ask_human", "payload": {"question_type": "clarification", "question": question, "options": []}},
        {"kind": "fail", "payload": {"error_code": "DEPENDENCY_FAILED", "message": LIMIT, "recoverable": False}},
    ])
    prompts = []

    def respond(request):
        messages = json.loads(request.content)["messages"]
        instructions = "\n".join(m["content"] for m in messages if m["role"] == "system")
        prompts.append((instructions, json.loads(messages[-1]["content"])))
        return httpx.Response(200, json={"model": "fixture", "choices": [
            {"finish_reason": "stop", "message": {"content": json.dumps(next(decisions))}}]})

    monkeypatch.setattr(engine, "TrustedModelClient", lambda cfg, ledger: TrustedModelClient(
        cfg, tmp_path / "usage.json", transport=httpx.MockTransport(respond)))
    settings = Settings(data_dir=tmp_path, mode="real", provider="hkgai", model="fixture",
                        base_url="https://api1.hkgai.net", api_key="fixture")
    sessions = Sessions(tmp_path, engine.TeamEngine(settings))
    sessions.create(build_scenario("courier"), "live")
    pending = sessions.post("courier", GOAL, run_id="custody", options={"acceptance": [CRITERION], "web_search": False})
    assert pending["status"] == "WAITING_HUMAN"
    assert "independent participants or clients" in prompts[0][0]
    assert prompts[0][1]["task"]["goal"] == GOAL
    assert prompts[1][1]["task"]["acceptance"] == [CRITERION]
    lead = prompts[2][1]
    assert lead["task"]["goal"] == GOAL and lead["task"]["acceptance"] == [CRITERION]
    assert any(obs["type"] == "child" and obs["payload"]["summary"] == LIMIT for obs in lead["observations"])
    assert any(msg["sender"] == "coordinator" and CRITERION in msg["content"] for msg in lead["messages"])
    request, = pending["pending_requests"]
    sessions.reply("courier", request["request_id"], answer=ANSWER)
    assert sessions.resume("courier")["status"] == "FAILED"
    assert any(obs["type"] == "human" and obs["status"] == "success" and obs["payload"].get("answer") == ANSWER
               for obs in prompts[3][1]["observations"])
    state = sessions.engine.snapshot("custody")
    root = state["tasks"][state["root_task_id"]]
    assert root["input"]["acceptance"] == [CRITERION, ANSWER]
    assert not root["artifact_refs"] and not root["summary"]


def test_compact_retry_keeps_shared_workflow_and_can_request_a_scope_decision():
    prompts = []

    class Capture(MockModelClient):
        def generate_json(self, messages, schema, budget):
            prompts.append(messages)
            return super().generate_json(messages, schema, budget)

    model = Capture([{"action": "ask", "text": "Can both terminals be connected for the custody trial?"}])
    task = TaskInput(run_id="custody", task_id="lead", assigned_agent="coordinator", scope_id="group:courier",
                     goal=GOAL, acceptance=[CRITERION])
    retry = {"type": "error", "status": "error", "request_id": "e1", "evidence_event_ids": ["e1"],
             "payload": {"code": "MODEL_ERROR", "retry_cause": "hkgai_output_truncated"}}
    reply = ModelCoordinator().step(task, AgentContext(observations=[retry]), AgentServices(model=model))
    messages, = prompts
    assert "Ask before narrowing" in messages[0]["content"]
    visible = json.loads(messages[-1]["content"])
    assert visible["goal"] == GOAL and visible["acceptance"] == [CRITERION]
    assert reply.kind == "ask_human" and model.usage.calls == 1
