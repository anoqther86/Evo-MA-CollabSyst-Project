import json
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from evo_ma.config import Settings
from evo_ma.contracts import Budget
from evo_ma.integration.model import TrustedModelClient
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.native_provider import group_provider
from evo_ma.contracts import ModelUsage


def official(tmp_path):
    return Settings(tmp_path, provider="deepseek", model="deepseek-v4-pro",
                    base_url="https://api.deepseek.com/v1", api_key="test-key",
                    credential_provider="deepseek", timeout_s=90, max_output_tokens=8192)


@pytest.mark.parametrize(("first", "expected"), [("connect","timeout"), ("read","timeout"),
                                                  ("length","output_truncated"), ("quota","http_402")])
def test_team_transport_recovery_and_shared_usage(tmp_path, first, expected):
    attempts = []
    def answer(req):
        packet = json.loads(req.content)
        assert req.url == "https://api.deepseek.com/v1/chat/completions"
        assert packet["thinking"] == {"type":"disabled"} and packet["model"] == "deepseek-v4-pro"
        assert packet["max_tokens"] == 8192 and packet["temperature"] == 0
        assert req.extensions["timeout"]["read"] == 45
        attempts.append(packet)
        if len(attempts) == 1:
            if first in {"read","connect"}:
                exc = httpx.ReadTimeout if first == "read" else httpx.ConnectTimeout
                raise exc("synthetic slow response", request=req)
            if first == "quota":
                return httpx.Response(402)
        finish = "length" if len(attempts) == 1 and first == "length" else "stop"
        return httpx.Response(200,json={"model":"deepseek-v4-pro","choices":[{"finish_reason":finish,
            "message":{"content":"{\"ready\":true}"}}],"usage":{"prompt_tokens":18,"completion_tokens":2,
            "total_tokens":20,"prompt_cache_hit_tokens":14,"prompt_cache_miss_tokens":4}})

    path = tmp_path / "ledger.json"
    client = TrustedModelClient(official(tmp_path),path,max_calls=2,transport=httpx.MockTransport(answer))
    budget = Budget(steps_remaining=1, remaining_seconds=45)
    initial = client.generate_json([],{},budget)
    assert not initial.ok and client.last_transport_error == expected
    assert initial.output_truncated == (first == "length")
    assert client.generate_json([],{},budget).content == {"ready":True}
    assert client.last_transport_error is None
    next_member = TrustedModelClient(official(tmp_path),path,max_calls=2,transport=httpx.MockTransport(answer))
    assert next_member.generate_json([],{},budget).error.code == "BUDGET_EXCEEDED"
    failed, passed = read(path)["calls"]
    assert len(attempts) == 2 and failed["status"] == expected
    if first in {"read","connect"}:
        assert failed["timeout_phase"] == first.title()+"Timeout"
    assert passed["cache_usage"]["hit_tokens"] == 14 and passed["cache_usage"]["miss_tokens"] == 4
    assert passed["reported_model"] == "deepseek-v4-pro"


def test_session_cannot_cross_provider_even_before_first_call(tmp_path,monkeypatch):
    settings = official(tmp_path)
    with pytest.raises(ValueError,match="credential"):
        TrustedModelClient(replace(settings,credential_provider="hkgai"),tmp_path/"calls")
    with pytest.raises(ValueError,match="official"):
        TrustedModelClient(replace(settings,base_url="https://hkust.azure-api.net/hkust-genai/v1"),tmp_path/"calls")
    team = NativeTeam(settings,"bound")
    monkeypatch.setattr(team,"space",lambda *_:SimpleNamespace(worker=None))
    roster = {"leader_id":"chair","recognition":{},"leader_evidence":[],"actors":[]}
    team.create(roster,[],1,780,"live","local_only",2,2)
    state = read(team.path)
    assert state["model_provider"] == "deepseek"
    team.settings = replace(settings,provider="hkgai",credential_provider="hkgai")
    for private in (True,False):
        with pytest.raises(ValueError,match="bound to this group"):
            team.decision(state,{},private=private)([{"role":"user","content":"Hi"}],{})
    assert not team.ledger_path.exists()


def test_migrating_course_group_reuses_allowance_and_finishes_in_flight_call(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    path = tmp_path/"model-calls.json"
    official_settings = official(tmp_path)
    course = replace(official_settings,provider="hkgai",credential_provider="hkgai",
                     base_url="https://api1.hkgai.net",model="t2_hkgai-v3_fp8_1m_e10")
    old = TrustedModelClient(course,path,max_calls=2)
    in_flight = old.ledger.reserve(100,"hkgai",course.model)
    hits = []
    def echo(req):
        hits.append(str(req.url))
        return httpx.Response(200,json={"choices":[{"finish_reason":"stop","message":{"content":"{}"}}]})
    def resume(_):
        wire = httpx.MockTransport(echo)
        current = TrustedModelClient(official_settings,path,continue_from_hkgai=True,transport=wire)
        return current.generate_json([],{},Budget()).ok
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(resume,range(2))) == [False,True]
    assert hits == ["https://api.deepseek.com/v1/chat/completions"]
    fresh = TrustedModelClient(official_settings,path,transport=httpx.MockTransport(echo))
    assert fresh.generate_json([],{},Budget()).error.code == "BUDGET_EXCEEDED"
    old.ledger.finish(in_flight,"ok",ModelUsage(calls=1),course.model)
    assert old.generate_json([],{},Budget()).error.code == "BUDGET_EXCEEDED"
    data = read(path)
    assert data["max_calls"] == 2 and len(data["previous_bindings"]) == 1
    assert data["binding"]["provider"] == group_provider({"model_provider":"hkgai"},path) == "deepseek"
    assert [(r["status"],r["provider"]) for r in data["calls"]] == [("ok","hkgai"),("ok","deepseek")]
