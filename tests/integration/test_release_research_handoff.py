"""A formal research handoff must pin the reviewed report to the intended Coder task."""
from hashlib import sha256
from pathlib import Path

import pytest

from evo_ma.config import Settings
from evo_ma.contracts import BoundToolRequest, TaskInput
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.supplied import receipt_digest


ROSTER = Path(__file__).resolve().parents[2] / "fixtures/dev/team_four_release/01_role_initialization.md"
REPORT = "Source-backed handoff — maintain a stable sort for ties.\r\n"


@pytest.fixture
def release(tmp_path):
    engine = TeamEngine(Settings(data_dir=tmp_path))
    scenario = build_scenario("handoff", "software", roster=ROSTER, researcher_implementation="researcher")
    options = {"source_mode": "local_only", "require_reviewed_code": True, "review": True}
    engine.create(run_id="sorting", goal="Build the sorter from the supplied rules.", scenario=scenario,
                  messages=[], prior_artifacts=[], mode="offline", options=options)
    runtime = engine._for_run("sorting")
    runtime.state = engine.snapshot("sorting")
    runtime._active_tools = runtime.tools
    root = runtime.state["root_task_id"]
    scope = scenario["scope_id"]
    author = runtime._new_task("researcher", "Write the sorting handoff.", scope, root, [], [])
    coder = runtime._new_task("coder", "Implement and test the sorter.", scope, root, [], [])
    coder["accepted"], coder["status"] = True, "READY"
    author["accepted"], author["status"] = True, "READY"
    inp = TaskInput.model_validate(author["input"])

    # Stage an existing author draft in its own temporary workspace. Export,
    # formal review, delivery, registration and the recipient's read are real.
    request = BoundToolRequest(request_id="stage", run_id=inp.run_id, task_id=inp.task_id,
                               scope_id=inp.scope_id, caller="researcher", tool_name="artifacts.export",
                               arguments={"paths": ["sorting.md"]})
    path = runtime.tools._workspace(request) / "sorting.md"

    def export(text):
        path.write_bytes(text.encode())
        runtime._apply(author, {"kind": "tool", "resume_state": {}, "payload": {
            "tool_name": request.tool_name, "arguments": request.arguments}})
        queued = runtime.state["requests"][author["pending_request_id"]]
        runtime._process_tool(queued)
        assert queued["result"]["ok"]
        return queued["result"]["artifact_refs"][0]

    superseded = export("Obsolete draft: tie behavior is unconfirmed.\n")
    approved = export(REPORT)
    assert superseded["artifact_id"] == approved["artifact_id"] and superseded["version"] < approved["version"]
    author["resume_state"]["handoff"] = {"status": "complete", "addressed_criteria": [],
        "implementation_steps": [], "test_ideas": [], "gaps": []}
    runtime._submit(author, {"result_type": "research", "summary": "Sorting handoff.",
                             "artifact_refs": [approved], "evidence_event_ids": []})
    return runtime, author, coder, superseded, approved


def approve(runtime, author):
    review = runtime.state["tasks"][author["review_task_id"]]
    assert review["review_of"] == author["input"]["task_id"]
    runtime._submit(review, {"result_type": "review", "verdict": "pass", "issues": [], "summary": "Approved.",
                             "artifact_refs": [], "reviewed_artifacts": author["artifact_refs"],
                             "evidence_event_ids": []})
    assert review["status"] == author["status"] == "DONE"


def test_approved_sibling_receives_only_the_checked_bytes_once(release):
    runtime, author, coder, superseded, approved = release
    approve(runtime, author)
    runtime._reconcile()
    assert coder["input"]["inputs"] == [approved]
    assert superseded not in coder["input"]["inputs"]
    observation, = coder["observations"]
    read = observation["payload"]["data"]
    assert read["tool_name"] == "files.read" and read["artifact_ref"] == approved
    assert read["text"] == REPORT
    assert read["sha256"] == approved["sha256"] == sha256(REPORT.encode()).hexdigest()
    receipt_id, = observation["evidence_event_ids"]
    event, = [e for e in runtime.state["events"] if e["event_id"] == receipt_id]
    assert (event["type"], event["task_id"], event["scope_id"]) == (
        "bound_input_receipt", coder["input"]["task_id"], coder["input"]["scope_id"])
    assert event["data"]["receipt_sha256"] == receipt_digest(observation)
    # Reconciliation can run multiple times, including after process recovery.
    runtime._save()
    runtime.state = runtime.store.load("sorting")
    assert not runtime._reconcile()
    restored = runtime.state["tasks"][coder["input"]["task_id"]]
    assert restored["input"]["inputs"] == [approved] and restored["observations"] == [observation]
    assert sum(e["event_id"] == receipt_id for e in runtime.state["events"]) == 1


def test_existing_coder_read_prevents_second_automatic_receipt(release):
    runtime, author, coder, _, approved = release
    approve(runtime, author)
    # The coordinator already attached this exact report and Coder opened it.
    coder["input"]["inputs"].append(approved)
    runtime._apply(coder, {"kind": "tool", "resume_state": {}, "payload": {
        "tool_name": "files.read", "arguments": {"artifact_ref": approved}}})
    request = runtime.state["requests"][coder["pending_request_id"]]
    runtime._process_tool(request)
    original, = coder["observations"]
    assert original["payload"]["ok"] and original["payload"]["data"]["text"] == REPORT
    runtime._reconcile()
    assert coder["observations"] == [original] and coder["input"]["inputs"] == [approved]
    registered = [e for e in runtime.state["events"] if e["task_id"] == coder["input"]["task_id"]
                  and e["type"] in {"tool_receipt", "bound_input_receipt"}]
    assert [(e["type"], e["event_id"]) for e in registered] == [("tool_receipt", original["evidence_event_ids"][0])]


@pytest.mark.parametrize("condition", ["waiting_for_approval", "stale_approval", "missing_handoff",
                                       "unrelated_parent", "private_recipient", "classroom_persona"])
def test_report_does_not_cross_handoff_boundaries(release, condition):
    runtime, author, coder, superseded, approved = release
    if condition != "waiting_for_approval":
        approve(runtime, author)
    scope = coder["input"]["scope_id"]
    if condition == "stale_approval":
        runtime.state["tasks"][author["review_task_id"]]["formal_review"]["reviewed_artifacts"] = [superseded]
    elif condition == "missing_handoff":
        author["resume_state"].pop("handoff")
    elif condition == "classroom_persona":
        actor = next(a for a in runtime.state["scenario"]["actors"] if a["slot"] == "researcher")
        actor["implementation"] = "persona"
    elif condition == "unrelated_parent":
        other = runtime._new_task("coordinator", "Coordinate a separate feature.", scope,
                                  runtime.state["root_task_id"], [], [])
        coder = runtime._new_task("coder", "Implement that feature.", scope, other["input"]["task_id"], [], [])
        coder["accepted"], coder["status"] = True, "READY"
    elif condition == "private_recipient":
        private = "private:separate"
        runtime.state["scopes"][private] = ["human", "coder"]
        coder = runtime._new_task("coder", "A separate private request.", private,
                                  author["input"]["parent_task_id"], [], [])
        coder["accepted"], coder["status"] = True, "READY"
    runtime._reconcile()
    assert approved not in coder["input"]["inputs"] and superseded not in coder["input"]["inputs"]
    assert not coder["observations"]
    assert not any(e["task_id"] == coder["input"]["task_id"] and e["type"] == "bound_input_receipt"
                   for e in runtime.state["events"])
