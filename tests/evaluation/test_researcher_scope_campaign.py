"""The experiment changes one clause between controls and accounts for every real attempt."""
from copy import deepcopy
from pathlib import Path
import sys

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import researcher_scope_campaign as campaign
from evo_ma.contracts import Budget


def test_provenance_and_minimal_pair():
    actions = campaign.actions()
    saved = campaign.base.load_object(campaign.ARCHIVE / "call-02-result.json")
    assert actions["archived"] == saved["result"]["content"]
    assert actions["archived"]["resume_state"]["handoff"]["status"] == "complete"
    a, b = actions["sample-a"], actions["sample-b"]
    assert a["resume_state"]["handoff"] == b["resume_state"]["handoff"]
    assert b["resume_state"]["handoff"]["status"] == "partial"
    altered = deepcopy(a)
    c3 = altered["resume_state"]["claims"][2]
    assert c3["statement"].count("正常退出 with 上下文时") == 1
    c3["statement"] = c3["statement"].replace("正常退出 with 上下文时", "上下文管理器退出时")
    assert altered == b and a != b


def test_real_provider_failure_is_charged_and_offline_authors_are_not(tmp_path):
    calls = []
    def fail(request):
        calls.append(request)
        return httpx.Response(503, json={})
    plan = campaign.actions()
    budget = Budget(remaining_seconds=400)
    for phase in campaign.PHASES:
        ledger = campaign.PhaseLedger(tmp_path / "ledger.json", {"test":"campaign-scope"}, phase)
        client = campaign.Client("test-only-placeholder", ledger, plan.get(phase), mock_transport=httpx.MockTransport(fail))
        if phase != "fresh":
            assert client.generate_json([], {"title":"AgentReply"}, budget).content == plan[phase]
            for _ in range(3):
                assert not client.generate_json([], {"title":"ResearchProposalAuditFactPacketV1"}, budget).ok
        else:
            for _ in range(5):
                assert not client.generate_json([{"role":"user","content":"fresh"}], {"title":"AgentReply"}, budget).ok
    assert len(calls) == 10
    assert [r["metadata"]["trial"] for r in ledger._read()["calls"]] == [
        "archived", "archived", "sample-a", "sample-a", "sample-b", "sample-b", "fresh", "fresh", "fresh", "fresh"]
