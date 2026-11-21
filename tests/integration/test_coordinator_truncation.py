"""Synthetic checks for the approved transport's short Coordinator retry."""
import json

import httpx
import pytest

from evo_ma.config import Settings
from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.integration import engine
from evo_ma.integration.coordinator import ModelCoordinator
from evo_ma.integration.model import TrustedModelClient
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.providers.mock import MockModelClient


@pytest.mark.parametrize("reason,short_reply,expected", [
    ("length", {"action":"ask", "text":"Which instrument should be calibrated?"}, "WAITING_HUMAN"),
    ("length", {"action":"deliver", "refs":["invented"]}, "FAILED"),
    ("stop", {"kind":"submit", "payload":{"result_type":"answer", "summary":"Received.",
                                         "artifact_refs":[], "evidence_event_ids":[]}}, "DONE"),
])
def test_only_transport_truncation_uses_short_retry(tmp_path, monkeypatch, reason, short_reply, expected):
    requests = []

    def respond(req):
        body = json.loads(req.content)
        requests.append(body)
        finish, text = (reason, "unfinished") if len(requests) == 1 else ("stop", json.dumps(short_reply))
        return httpx.Response(200, json={"model":"synthetic", "choices":[
            {"finish_reason":finish, "message":{"content":text}}]})

    def client(settings, ledger):
        return TrustedModelClient(settings, tmp_path / "calls.json", transport=httpx.MockTransport(respond))

    monkeypatch.setattr(engine, "TrustedModelClient", client)
    settings = Settings(data_dir=tmp_path, mode="real", provider="hkgai", model="synthetic",
                        base_url="https://api1.hkgai.net", api_key="synthetic-credential", max_output_tokens=128)
    runtime = engine.TeamEngine(settings)
    sessions = Sessions(tmp_path, runtime)
    sessions.create(build_scenario("instrument"), "live")
    outcome = sessions.post("instrument", "Assign calibration work.", run_id="calibration")
    assert outcome["status"] == expected
    assert len(requests) == len(json.loads((tmp_path/"calls.json").read_text())["calls"]) == 2
    assert [r["max_tokens"] for r in requests] == [128, 128]
    assert ("ShortDecision" in requests[1]["messages"][0]["content"]) == (reason == "length")
    root = runtime.snapshot("calibration")
    observations = root["tasks"][root["root_task_id"]]["observations"]
    assert any(o["payload"].get("retry_cause") == "hkgai_output_truncated" for o in observations) == (reason == "length")


@pytest.mark.parametrize("has_child,expected", [(True, "submit"), (False, "fail")])
def test_recovery_requires_completed_child_for_delivery(has_child, expected):
    ref = {"artifact_id":"origin", "version":1, "sha256":"a"*64, "media_type":"text/plain"}
    task = TaskInput(run_id="x", task_id="a", assigned_agent="coordinator", scope_id="group:x",
                     goal="Organize calibration", inputs=[ref])
    retry = {"type":"error", "status":"error", "request_id":"e1", "evidence_event_ids":["e1"],
             "payload":{"code":"MODEL_ERROR", "retry_cause":"hkgai_output_truncated"}}
    child = {"type":"child", "status":"success", "request_id":"c1",
             "payload":{"status":"DONE", "artifact_refs":[ref]}}
    context = AgentContext(observations=([child] if has_child else []) + [retry])
    model = MockModelClient([{"action":"deliver", "refs":["ref1"]}])
    result = ModelCoordinator().step(task, context, AgentServices(model=model))
    assert result.kind == expected
    if has_child:
        assert result.payload.artifact_refs[0].model_dump() == ref
    assert model.usage.calls == 1
