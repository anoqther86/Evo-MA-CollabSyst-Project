"""Deterministic transport/role boundaries; no project credential or network."""
from concurrent.futures import ThreadPoolExecutor
import json

import httpx
import pytest

from evo_ma.config import Settings
from evo_ma.contracts import AgentContext, AgentServices, Budget, ModelUsage, TaskInput
from evo_ma.integration.coordinator import ModelCoordinator
from evo_ma.integration.model import TrustedModelClient
from evo_ma.providers.mock import MockModelClient


def _settings(tmp_path, **changes):
    values = {"data_dir": tmp_path, "mode": "real", "provider": "hkgai", "model": "course-deployment",
              "base_url": "https://api1.hkgai.net", "api_key": "synthetic-project-key"}
    return Settings(**{**values, **changes})


def test_shared_allowance_survives_crash_like_http_error_and_fresh_clients(tmp_path):
    """Launching several workers must not spend more than one attempt total."""
    ledger = tmp_path / "calls.json"
    seen = []

    def reject(req):
        assert str(req.url) == "https://api1.hkgai.net/v1/chat/completions"
        seen.append(req)
        return httpx.Response(503)

    def attempt(_):
        model = TrustedModelClient(_settings(tmp_path), ledger, max_calls=1,
                                   transport=httpx.MockTransport(reject))
        return model.generate_json([{"role": "user", "content": "synthetic"}], {}, Budget())

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))
    assert len(seen) == 1
    assert sorted(r.error.code for r in results) == ["BUDGET_EXCEEDED"] * 3 + ["MODEL_ERROR"]
    assert attempt(None).error.code == "BUDGET_EXCEEDED"
    rows = json.loads(ledger.read_text())["calls"]
    assert len(rows) == 1 and rows[0]["status"] == "http_503"
    assert "synthetic-project-key" not in ledger.read_text()


def test_hkgai_does_not_follow_redirect_or_retry(tmp_path):
    urls = []

    def redirect(req):
        urls.append(str(req.url))
        return httpx.Response(307, headers={"Location": "https://outside.invalid/collect"})

    model = TrustedModelClient(_settings(tmp_path), tmp_path / "ledger",
                               transport=httpx.MockTransport(redirect))
    result = model.generate_json([], {}, Budget())
    assert not result.ok and result.usage.calls == 1
    assert urls == ["https://api1.hkgai.net/v1/chat/completions"]


def test_course_team_keeps_cache_receipt_and_recognizes_output_limit(tmp_path):
    from evo_ma.providers.course import MODEL

    def truncated(request):
        payload = json.loads(request.content)
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}
        assert payload["max_tokens"] == 8192
        return httpx.Response(200, json={
            "model": MODEL, "choices": [{"finish_reason": "length", "message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 25, "completion_tokens": 3, "total_tokens": 28,
                      "prompt_tokens_details": {"cached_tokens": 16}},
        })

    ledger = tmp_path / "ledger"
    model = TrustedModelClient(_settings(tmp_path, model=MODEL, max_output_tokens=8192), ledger,
                               transport=httpx.MockTransport(truncated))
    response = model.generate_json([], {}, Budget())
    assert response.output_truncated and response.content is None
    entry, = json.loads(ledger.read_text())["calls"]
    assert entry["status"] == "output_truncated" and entry["usage"]["calls"] == 1
    assert entry["cache_usage"]["cached_tokens"] == 16


@pytest.mark.parametrize(("provider", "url", "model_id"), [
    ("deepseek", "https://api.deepseek.com/v1", "deepseek-v4-pro"),
    ("hkgai", "https://api1.hkgai.net/v1", "course-deployment"),
])
def test_allowed_provider_records_real_response_model_and_usage(tmp_path, provider, url, model_id):
    def answer(req):
        assert req.headers["authorization"] == "Bearer synthetic-project-key"
        payload = json.loads(req.content)
        assert req.url.path == "/v1/chat/completions" and payload["model"] == model_id
        assert json.loads(payload["messages"][-1]["content"]) == {"a": 1}
        return httpx.Response(200, json={
            "model": "reported-deployment", "choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}],
            "usage": {"prompt_tokens": 2, "completion_tokens": 3, "total_tokens": 5},
        })

    ledger = tmp_path / "calls.json"
    settings = _settings(tmp_path, provider=provider, base_url=url, model=model_id)
    model = TrustedModelClient(settings, ledger, transport=httpx.MockTransport(answer))
    res = model.generate_json([{"role": "user", "content": {"a": 1}}], {}, Budget())
    assert res.ok and res.content == {"ok": True} and res.usage.total_tokens == 5
    assert res.provider == provider and model.usage.calls == 1
    row, = json.loads(ledger.read_text())["calls"]
    assert row["model"] == model_id and row["reported_model"] == "reported-deployment"
    assert row["usage"]["total_tokens"] == 5


@pytest.mark.parametrize("provider, url, model_id", [
    ("hkgai", "https://api1.hkgai.net", "course-deployment"),
    ("deepseek", "https://api.deepseek.com/v1", "deepseek-v4-pro"),
])
def test_uncapped_team_preserves_old_ledger_and_allows_next_call(tmp_path, provider, url, model_id):
    path = tmp_path / "calls.json"
    settings = _settings(tmp_path, provider=provider, base_url=url, model=model_id)
    old = TrustedModelClient(settings, path, max_calls=30)
    for _ in range(30):
        old.ledger.reserve(100, provider, model_id)
    original = path.read_text()
    calls = json.loads(original)["calls"]
    # A long usage history can also exceed the finite campaign file-size bound.
    path.write_text(" " * (1024 * 1024) + original)
    def answer(request):
        return httpx.Response(200, json={"model": model_id, "usage": {},
            "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]})

    client = TrustedModelClient(settings, path, transport=httpx.MockTransport(answer))
    assert client.generate_json([], {}, Budget()).ok
    saved = json.loads(path.read_text())
    assert saved["calls"][:-1] == calls and saved["calls"][-1]["status"] == "ok"
    assert saved["max_calls"] is None and saved["max_reserved_tokens"] is None
    restarted = TrustedModelClient(settings, path, transport=httpx.MockTransport(answer))
    assert restarted.generate_json([], {}, Budget()).ok
    assert len(json.loads(path.read_text())["calls"]) == 32


def test_wrong_route_and_invalid_explicit_budget_do_not_expose_key(tmp_path):
    with pytest.raises(ValueError):
        TrustedModelClient(_settings(tmp_path, base_url="https://other.invalid/v1"), tmp_path / "calls")
    with pytest.raises(ValueError):
        TrustedModelClient(_settings(tmp_path), tmp_path / "calls", max_calls=0)
    client = TrustedModelClient(_settings(tmp_path), tmp_path / "calls")
    assert client.generate_json([], {}, Budget(steps_remaining=0)).error.code == "BUDGET_EXCEEDED"
    assert not (tmp_path / "calls").exists()


def test_leader_clarifies_then_plans_for_actual_roster_and_submits_child_reference():
    profile = {"actor_id": "editor_chief", "slot": "coordinator", "session_id": "daily",
               "instructions": "Choose stories for faculty.",
               "actors": [{"actor_id": "editor_chief", "slot": "coordinator"},
                          {"actor_id": "writer", "slot": "researcher"}]}
    task = TaskInput(run_id="a", task_id="root", goal="Prepare the town brief",
                     assigned_agent="coordinator", scope_id="group:daily")
    answer = {"request_id": "h1", "status": "success", "type": "human", "payload": {"answer": "Faculty."}}
    artifact = {"artifact_id": "draft", "version": 1, "sha256": "d" * 64, "media_type": "text/markdown"}
    child = {"request_id": "c1", "status": "success", "type": "child",
             "payload": {"task_id": "child1", "summary": "A sourced brief", "artifact_refs": [artifact]},
             "evidence_event_ids": ["e1"]}
    observed = []

    class CaptureModel(MockModelClient):
        def generate_json(self, messages, schema, budget):
            observed.append(json.loads(messages[-1]["content"]))
            for name in ("PlanItem", "PlanUpdate", "DelegatePayload"):
                field = schema["$defs"][name]["properties"]["input_refs"]
                array = next(option for option in field.get("anyOf", [field]) if option.get("type") == "array")
                assert array.get("maxItems") == (None if observed[-1]["available_refs"] else 0)
            return super().generate_json(messages, schema, budget)

    model = CaptureModel([
        {"kind": "ask_human", "payload": {"question_type": "clarification", "question": "Who reads this?", "options": []}},
        {"kind": "plan", "payload": {"items": [{"local_key": "brief", "proposed_agent": "writer",
                                                 "goal": "A sourced brief for faculty.", "acceptance": ["Cite sources"]}],
                                    "updates": [], "wait_for": [{"local_key": "brief"}]}},
        {"kind": "submit", "payload": {"result_type": "answer", "summary": "The sourced brief is ready.",
                                      "artifact_refs": ["ref1"], "evidence_event_ids": ["e1"]}},
    ])
    leader, services = ModelCoordinator(), AgentServices(model=model)
    assert leader.step(task, AgentContext(phase="offer", scenario=profile), services).kind == "accept"
    assert leader.step(task, AgentContext(scenario=profile), services).kind == "ask_human"
    plan = leader.step(task, AgentContext(scenario=profile, observations=[answer]), services)
    assert plan.payload.items[0].proposed_agent == "researcher"
    receipt = leader.step(task, AgentContext(scenario=profile, observations=[answer, child]), services)
    assert receipt.payload.artifact_refs[0].sha256 == artifact["sha256"]
    assert observed[1]["observations"][0]["payload"]["answer"] == "Faculty."
    assert observed[2]["available_refs"] == {"ref1": artifact}
    assert model.usage == ModelUsage(calls=3)


def test_model_cannot_impersonate_a_different_task():
    task = TaskInput(run_id="x", task_id="owned", assigned_agent="coordinator",
                     scope_id="group:x", goal="Coordinate")
    model = MockModelClient([{"kind": "fail", "task_id": "foreign", "payload": {
        "error_code": "TOOL_ERROR", "message": "mock", "recoverable": False,
    }}])
    with pytest.raises(ValueError, match="task_id"):
        ModelCoordinator().step(task, AgentContext(), AgentServices(model=model))


@pytest.mark.parametrize("repeat_failure", [False, True])
def test_team_can_retry_one_recoverable_decision_across_its_shared_ledger(tmp_path, monkeypatch, repeat_failure):
    from evo_ma.integration import engine
    from evo_ma.integration.scenarios import build_scenario
    from evo_ma.integration.session import Sessions

    attempts = []

    def transport(request):
        attempts.append(request.url.path)
        content = "invalid"
        if len(attempts) == 2 and not repeat_failure:
            content = json.dumps({"kind": "submit", "payload": {"result_type": "answer",
                "summary": "Recorded.", "artifact_refs": [], "evidence_event_ids": []}})
        return httpx.Response(200, json={"model": "test-model", "choices": [
            {"finish_reason": "stop", "message": {"content": content}}]})

    def client(settings, ledger):
        return TrustedModelClient(settings, tmp_path / "ledger.json", max_calls=2,
                                  transport=httpx.MockTransport(transport))

    monkeypatch.setattr(engine, "TrustedModelClient", client)
    runtime = engine.TeamEngine(_settings(tmp_path))
    sessions = Sessions(tmp_path, runtime)
    sessions.create(build_scenario("retry-case"), "live")
    result = sessions.post("retry-case", "Record a short answer.", run_id="bounded")
    assert result["status"] == ("FAILED" if repeat_failure else "DONE")
    assert len(attempts) == len(json.loads((tmp_path / "ledger.json").read_text())["calls"]) == 2
    assert sum(e["type"] == "model_retry_scheduled" for e in runtime.snapshot("bounded")["events"]) == 1
