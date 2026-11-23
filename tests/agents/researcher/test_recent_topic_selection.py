"""Pinned-clock, no-network tests through the ordinary delegated Researcher action."""
import pytest

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.recent_topics import selection_date
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentServices, Budget
from evo_ma.providers import MockModelClient
from test_researcher_v2 import CATALOG, URL, claim, fetched, receipt, write
from test_researcher_v4 import query
from test_team_web_recovery import assignment, group


AS_OF = "2026-11-22"
DISCOVERY = "coastal habitats restoration 2025"
GOAL = "Choose a recent coastal conservation initiative and document the verified event."
PASSAGE = "The coastal restoration programme opened on 12 May 2025."
CURRENT = "The wetlands partnership launched on 14 October 2026."


def search_receipt(term, number, ok=True):
    return receipt({"tool_name":"search.query", "query":term, "domains":["docs.example.org"],
                    "sources":[]}, number=number, ok=ok)


class Recorder(MockModelClient):
    def generate_json(self, messages, schema, budget):
        self.prompt = str(messages)
        return super().generate_json(messages, schema, budget)


def run(ctx, response, *, goal=GOAL, mode="web"):
    agent = ResearcherAgentV4(temporal_policy=TemporalPolicy(as_of=AS_OF), source_mode=mode)
    model = Recorder([response])
    result = agent.step(assignment().model_copy(update={"goal":goal}), ctx,
                        AgentServices(model=model, tool_catalog=CATALOG))
    return result, model.prompt


def proposal(passage=PASSAGE, event="event-1"):
    return write(content="{{research_report}}", claims=[
        claim(statement=passage, quote=passage, limitations="The account is attributed to the reporting author.",
              evidence_event_id=event)])


def test_open_selection_requests_one_bounded_current_comparison_and_marks_old_evidence():
    ctx = group(fetched(text=PASSAGE, retrieved_at=AS_OF), search_receipt(DISCOVERY, 2))
    alternate, prompt = run(ctx, proposal())
    assert "research cutoff is 2026-11-22" in prompt
    assert alternate.payload.tool_name == "search.query"
    args = alternate.payload.arguments
    assert args["query"] == "coastal habitats restoration 2026" and args["domains"] == ["docs.example.org"]
    # Even a failed alternative is an actual attempt; never loop or treat retrieval time as event time.
    ctx.observations.append(search_receipt(args["query"], 3, ok=False))
    result, _ = run(ctx, proposal())
    assert result.payload.tool_name == "files.write" and PASSAGE in result.payload.arguments["content"]
    assert "selected passages mention 2025" in result.payload.arguments["content"]
    assert "do not establish a current follow-up as of 2026-11-22" in result.payload.arguments["content"]


@pytest.mark.parametrize("goal", ["Find and verify one specific recent (2025-2026) transit announcement.",
                                  "Select a recent scientific discovery for the bulletin.",
                                  "选择一个近期环境治理活动，列出有依据的事实。"])
def test_open_selection_recognizes_different_domains(goal):
    assert selection_date(assignment().model_copy(update={"goal":goal}), {}, AS_OF) == AS_OF


@pytest.mark.parametrize("goal", ["Choose a recent coastal conservation case in 2024.",
    "Choose one recent transit release (2019–2021) and explain its impact.",
    "Summarize the recent announcement from the North River Board about its East Dam closure.",
    "Find a recent release from this article and describe it.",
    "Choose a recent transit development as of 2023-05-01."])
def test_historical_fixed_source_and_named_event_are_left_intact(goal):
    ctx = group(fetched(text=PASSAGE), search_receipt(DISCOVERY, 2))
    result, prompt = run(ctx, proposal(), goal=goal)
    assert result.payload.tool_name == "files.write" and "Timing of the selected topic" not in result.payload.arguments["content"]
    assert "open_topic_discovery" not in prompt


def test_scarce_steps_hand_off_verified_older_passages_and_current_evidence_needs_no_repeat():
    ctx = group(fetched(text=PASSAGE))
    ctx.remaining_budget = Budget(steps_remaining=4, remaining_seconds=40)
    result, _ = run(ctx, proposal())
    assert result.payload.tool_name == "files.write" and "selected passages mention 2025" in result.payload.arguments["content"]
    ctx = group(fetched(text=CURRENT), search_receipt(DISCOVERY, 2))
    result, _ = run(ctx, proposal(CURRENT))
    assert result.payload.tool_name == "files.write" and "Timing of the selected topic" not in result.payload.arguments["content"]
    # Local-only instructions retain the source boundary even when the goal invites open selection.
    local, prompt = run(group(), query("current coastal conservation initiative"), mode="local_only")
    assert "open_topic_discovery" not in prompt
    assert local.kind != "tool" or local.payload.tool_name != "search.query"


def test_latest_user_constraints_and_named_child_assignment_override_group_openness():
    closed = {"requests":[{"content":"Use only the 2024 report that I supplied."}]}
    assert selection_date(assignment().model_copy(update={"goal":GOAL}), closed, AS_OF) is None
    assert selection_date(assignment(), {"requests":[{"content":GOAL}]}, AS_OF) is None


def test_dated_candidate_is_opened_once_and_not_promoted_from_a_search_snippet():
    newer = "https://docs.example.org/20261014/wetlands"
    current_query = receipt({"tool_name":"search.query","query":"coastal habitats 2026","sources":[
        {"url":newer,"title":"Wetland partnership","snippet":CURRENT,"status":"candidate"}]},number=3)
    ctx = group(fetched(text=PASSAGE),search_receipt(DISCOVERY, 2),current_query)
    inspect, _ = run(ctx,proposal())
    assert inspect.payload.tool_name == "search.fetch" and inspect.payload.arguments["url"] == newer
    assert CURRENT not in str(inspect.resume_state)
    ctx.observations.append(receipt({"tool_name":"search.fetch","requested_url":newer},number=4,ok=False))
    original, _ = run(ctx,proposal())
    assert original.payload.tool_name == "files.write"
    assert CURRENT not in original.payload.arguments["content"] and PASSAGE in original.payload.arguments["content"]
