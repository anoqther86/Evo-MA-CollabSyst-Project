"""The production controller brokers fixed roles; model transport and deployment are fixtures."""
import json
from pathlib import Path
import shlex
import sys

import httpx
import pytest

from evo_ma.config import Settings, load_settings
from evo_ma.contracts import ModelResult, RoleExecutionRequest
from evo_ma.integration import engine
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.model import TrustedModelClient
from evo_ma.integration.role_process import FixedRoleBackend
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


def _launcher(tmp_path, body=None):
    path = tmp_path / "fixture-role-launcher"
    if body is None:
        path.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable)
                        + ' -I -m evo_ma.role_worker --team-role "$1"\n')
    else:
        path.write_text("#!" + sys.executable + "\n" + body)
    path.chmod(0o700)
    return path


def _environment(tmp_path, monkeypatch, launcher):
    settings = Settings(tmp_path / "data", provider="hkgai", model="synthetic",
                        base_url="https://api1.hkgai.net", api_key="fixture", team_role_launcher=launcher)
    calls = []

    def transport(request):
        body = json.loads(request.content)
        calls.append(body["messages"])
        response = {"kind": "submit", "payload": {"result_type": "answer", "summary": "Receipt verified.",
                                                  "artifact_refs": [], "evidence_event_ids": []}}
        return httpx.Response(200, json={"model": "synthetic",
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(response)}}],
            "usage": {"prompt_tokens": 6, "completion_tokens": 4, "total_tokens": 10}})

    monkeypatch.setattr(engine, "TrustedModelClient", lambda s, _path: TrustedModelClient(
        s, tmp_path / "fixture-ledger.json", transport=httpx.MockTransport(transport)))
    return settings, calls


def test_live_session_uses_configured_worker_and_pins_launcher_across_resume(tmp_path, monkeypatch):
    launcher = _launcher(tmp_path)
    settings, calls = _environment(tmp_path, monkeypatch, launcher)
    team = engine.TeamEngine(settings)
    sessions = Sessions(settings.data_dir, team)
    sessions.create(build_scenario("fixed"), "live")
    sessions.post("fixed", "Verify the receipt.", run_id="one")
    snap = team.snapshot("one")
    assert snap["status"] == "DONE" and snap["role_launcher_sha256"] and len(calls) == 1
    assert snap["tasks"][snap["root_task_id"]]["summary"] == "Receipt verified."
    events = [e for e in snap["events"] if e["type"] == "role_step"]
    assert events[-1]["data"]["usage"]["total_tokens"] == 10
    launcher.write_text(launcher.read_text() + "# changed deployment\n")
    with pytest.raises(ValueError, match="same role launcher"):
        team.advance("one")
    assert len(calls) == 1


@pytest.mark.parametrize("script, expected", [
    ("import sys; sys.stdin.readline(); print('[]', flush=True)", "INVALID_REPLY"),
    ("import sys, time; sys.stdin.readline(); time.sleep(20)", "TIMEOUT"),
    ("""import sys, os, json
assert 'EVO_LLM_API_KEY' not in os.environ
assert 'HOME' not in os.environ
assert not os.listdir('.')
frame = json.loads(sys.stdin.readline())
model = {'kind':'model','schema':{},'messages':[{'role':'user','content':'check'}]}
print(json.dumps(model), flush=True)
sys.stdin.readline()
print(json.dumps(model), flush=True)
""", "INVALID_REPLY"),
])
def test_worker_protocol_fault_is_bounded_and_brokers_at_most_once(tmp_path, monkeypatch, script, expected):
    launcher = _launcher(tmp_path, script)
    settings, calls = _environment(tmp_path, monkeypatch, launcher)
    monkeypatch.setenv("EVO_LLM_API_KEY", "private-test-sentinel")
    scenario = build_scenario("sample")
    context = {"scenario": {**scenario, **scenario["actors"][0]},
               "remaining_budget": {"remaining_seconds": 0.4 if expected == "TIMEOUT" else 15}}
    request = RoleExecutionRequest(execution_id="step", mode="real", task={"task_id":"t1","run_id":"r1",
        "scope_id":"group:sample", "assigned_agent":"coordinator","goal":"Count the boxes."}, context=context)
    backend = FixedRoleBackend(launcher, engine.TrustedModelClient(settings, tmp_path / "unused"),
                               PhaseToolGateway(settings.data_dir))
    result = backend.run_role(request)
    assert not result.ok and result.error.code == expected and result.execution_id == "step"
    assert len(calls) == (1 if "model =" in script else 0)
    assert backend.active == {}


def test_only_operator_settings_enable_fixed_worker_and_verified_code_runner(tmp_path):
    config = tmp_path / "deployment.env"
    config.write_text("EVO_TEAM_ROLE_LAUNCHER=/operator/fixed-role\n")
    assert load_settings(env_file=config, data_dir=tmp_path).team_role_launcher == Path("/operator/fixed-role")
    with pytest.raises(ValueError, match="absolute executable"):
        FixedRoleBackend(Path("relative-file"), None, None)
    class FixtureRunner:
        isolation_verified = True
        verification_id = "deployment-fixture"

        def run_snapshot(self, request, files):
            raise AssertionError("catalog probe does not execute code")
    settings = Settings(tmp_path, provider="hkgai", model="synthetic", base_url="https://api1.hkgai.net",
                        api_key="synthetic")
    team = engine.TeamEngine(settings, code_runner=FixtureRunner())
    group = build_scenario("catalog")
    assert "code.test" in team._dispatcher(group, "live", {}).tools.catalog("reviewer")
    assert "code.test" not in team._dispatcher(group, "offline", {}).tools.catalog("coder")


@pytest.mark.parametrize("stage,expected", [
    ("researcher", "files.write"), ("original-review", "pass"), ("omission-review", "changes_requested"),
])
def test_fixed_role_b_worker_replays_supplied_materials_and_internal_checks(tmp_path, stage, expected):
    case = Path(__file__).resolve().parents[2] / "docs/reports/course_final_transfer/oral-history" / stage / "step-01"
    packet = json.loads((case / "public/input.json").read_bytes())
    role = packet["task"]["assigned_agent"]
    group = build_scenario("oral-history", researcher_implementation="researcher")
    actor = next(row for row in group["actors"] if row["slot"] == role)
    packet["context"]["scenario"] = {**group, **actor, "source_mode": "local_only"}
    responses = [ModelResult.model_validate_json(path.read_bytes()) for path in sorted(case.glob("call-*-result.json"))]

    class RecordedModel:
        def generate_json(self, messages, schema, budget):
            return responses.pop(0)

    gateway = PhaseToolGateway(tmp_path)
    backend = FixedRoleBackend(_launcher(tmp_path), RecordedModel(), gateway)
    request = RoleExecutionRequest(execution_id="course-replay", mode="real", **{
        name: packet[name] for name in ("task", "context")})
    result = backend.run_role(request)
    assert result.ok and result.usage.calls == 2 and not responses, result
    if stage == "researcher":
        assert result.reply.payload.tool_name == expected
        assert result.reply.resume_state["proposal_audit"]["verdict"] == "pass"
    else:
        assert result.reply.payload.verdict == expected
