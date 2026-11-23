"""Exercise the model-backed team entry offline, including the separate check step."""
import pytest

from evo_ma.config import Settings
from evo_ma.integration import engine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.providers import MockModelClient


def submit(text):
    return {"kind": "submit", "payload": {"result_type": "answer", "summary": text,
                                         "artifact_refs": [], "evidence_event_ids": []}}


def run_case(tmp_path, monkeypatch, steps, goal="Report the numeric outcome."):
    model = MockModelClient(steps)
    monkeypatch.setattr(engine, "TrustedModelClient", lambda *args: model)
    sessions = Sessions(tmp_path, engine.TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("meters"), "live")
    status = sessions.post("meters", goal, run_id="readout", options={"on_stall": "stop"})
    return status, sessions.engine.snapshot("readout")


def item(key, role, goal):
    return {"local_key": key, "proposed_agent": role, "goal": goal, "acceptance": []}


def plan(*items):
    return {"kind": "plan", "payload": {"items": list(items), "updates": [],
            "wait_for": [{"local_key": i["local_key"]} for i in items]}}


FAIL = {"kind": "fail", "payload": {"error_code": "TOOL_ERROR",
                                    "message": "The source cannot be opened.", "recoverable": False}}


@pytest.mark.parametrize("repaired", [False, True])
def test_risky_submission_is_checked_and_can_deliver_complete_inline_answer(tmp_path, monkeypatch, repaired):
    partial = submit("The external source was unavailable. Waiting for a reading.")
    outcome = {"verdict": "incomplete", "reason": "The requested numeric difference is missing."}
    final = submit("Given 8 and 3, the difference is 5.") if repaired else partial
    status, state = run_case(tmp_path, monkeypatch, [
        plan(item("reading", "coder", "Look for optional independent measurements.")),
        FAIL, partial, outcome, final,
        {"verdict": "complete", "reason": "Provides the requested difference, 5."} if repaired else outcome],
        goal="Compute the difference between 8 and 3. Independent verification is optional.")
    assert status["status"] == ("DONE" if repaired else "BLOCKED")
    root = state["tasks"][state["root_task_id"]]
    assert ("difference is 5" if repaired else "difference is missing") in root["summary"]
    assert sum(row["type"] == "delivery_revision_requested" for row in state["events"]) == 1


def test_plan_check_binds_missing_handoff_before_consumers_start(tmp_path, monkeypatch):
    status, state = run_case(tmp_path, monkeypatch, [
        plan(item("log", "coder", "Extract the voltage from the instrument's log."),
             item("quality", "reviewer", "Check the extracted value against the threshold.")),
        {"edges": [{"producer": "log", "consumer": "quality"}]}, FAIL,
        {"kind": "fail", "payload": {"error_code": "DEPENDENCY_FAILED", "message": "No reading to verify.",
                                     "recoverable": False}}])
    tasks = {t["input"]["assigned_agent"]: t for t in state["tasks"].values()}
    assert tasks["reviewer"]["dependencies"] == [tasks["coder"]["input"]["task_id"]]
    assert tasks["reviewer"]["status"] == "BLOCKED"
    assert status["status"] == "FAILED"


def test_two_reworded_retries_of_same_limit_require_a_changed_route(tmp_path):
    brief = "Read the full maintenance history and identify the highest recorded pressure"
    steps = [plan(item("p", "researcher", brief + tail)) for tail in
             (" in 300 words.", " in 200 words.", " in 100 words.", " in 50 words.")]
    failure = {"kind": "fail", "payload": {"error_code": "BUDGET_EXCEEDED",
               "message": "Research context exceeds the 128 KiB prompt limit.", "recoverable": False}}
    sessions = Sessions(tmp_path, engine.TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("meters"), "offline")
    status = sessions.post("meters", brief, run_id="pressure", options={
        "scripts": {"coordinator": steps, "researcher": [failure]}})
    assert status["status"] == "BLOCKED"
    assert len(status["tasks"]) == 3


@pytest.mark.parametrize("repair_succeeds", [True, False])
def test_invalid_check_retries_same_candidate_once(tmp_path, monkeypatch, repair_succeeds):
    malformed = {"status": "yes", "commentary": "not a valid finding"}
    final = ({"verdict": " Complete ", "reason": "Exact result was given. " * 48}
             if repair_succeeds else malformed)
    status, state = run_case(tmp_path, monkeypatch, [
        plan(item("reading", "coder", "Independently confirm the count.")),
        submit("Twelve crates were counted."), submit("Twelve crates were counted."), malformed, final])
    assert status["status"] == ("DONE" if repair_succeeds else "BLOCKED")
    retry, = [e for e in state["events"] if e["type"] == "team_check_format_retry"]
    assert "verdict" in retry["data"]["diagnostic"] and "missing" in retry["data"]["diagnostic"]
    assert "not a valid finding" not in retry["data"]["diagnostic"]


def test_unknown_plan_edge_retries_existing_plan_without_double_dispatch(tmp_path, monkeypatch):
    status, state = run_case(tmp_path, monkeypatch, [
        plan(item("log", "researcher", "Extract the recorded value."),
             item("quality", "reviewer", "Interpret the extracted value.")),
        {"edges": [{"producer": "unknown", "consumer": "quality"}]},
        {"edges": [{"producer": "log", "consumer": "quality"}]}, FAIL,
        {"kind": "fail", "payload": {"error_code": "DEPENDENCY_FAILED", "message": "No value to interpret.",
                                     "recoverable": False}}])
    assert status["status"] == "FAILED"
    assert len(state["tasks"]) == 3
    assert sum(e["type"] == "team_check_format_retry" for e in state["events"]) == 1


def test_attachment_claim_without_export_cannot_pass_ordinary_complete_verdict(tmp_path, monkeypatch):
    missing = {"verdict": "attachment_required", "reason": "The downloadable roster is missing.", "excerpt": ""}
    candidate = submit("已附上可下载的班次排班表 roster.tsv。")
    status, state = run_case(tmp_path, monkeypatch, [candidate, {"verdict": "complete", "reason": "File attached."},
        missing, candidate, {"verdict": "complete_inline", "reason": "Claims file delivery.", "excerpt": "roster.tsv"}],
        goal="请生成并交付可下载的排班文件。")
    assert status["status"] == "BLOCKED" and not status["artifacts"]
    assert any(e["type"] == "team_check_format_retry" for e in state["events"])


def test_filename_in_question_allows_substantive_inline_answer_without_file(tmp_path, monkeypatch):
    answer = "For measurements.tsv, use a tab between the measured value and its unit."
    status, _ = run_case(tmp_path, monkeypatch, [submit(answer), {"verdict": "complete_inline",
        "reason": "The question asks about the separator.", "excerpt": "use a tab"}],
        goal="What separator should I use in measurements.tsv? Answer in chat.")
    assert status["status"] == "DONE" and not status["artifacts"]


def test_unspaced_rephrased_failures_preserve_distinct_work(tmp_path):
    repeated = [plan(item("mat", "researcher", text)) for text in
                ("从维修档案中查出最高压力，写三百字。", "从维修档案中查出最高压力，写两百字。",
                 "从维修档案中查出最高压力，写一百字。")]
    alt = plan(item("other", "researcher", "核实北岸仓库的可用泊位数量。"))
    failure = {"kind": "fail", "payload": {"error_code": "BUDGET_EXCEEDED",
               "message": "Research context exceeds the 128 KiB prompt limit.", "recoverable": False}}
    sessions = Sessions(tmp_path, engine.TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("works"), "offline")
    result = sessions.post("works", "检查已提供的运行记录。", run_id="chinese", options={"scripts":
        {"coordinator": [*repeated, alt, FAIL], "researcher": [failure]}})
    children = [t for t in result["tasks"] if t["parent_task_id"]]
    assert len(children) == 3 and children[-1]["goal"] == alt["payload"]["items"][0]["goal"]
    state = sessions.engine.snapshot("chinese")
    assert sum(e["type"] == "repeated_assignment_rejected" for e in state["events"]) == 1
