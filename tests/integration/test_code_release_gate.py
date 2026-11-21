"""Checked releases publish the exact package independently tested by the active QA task."""

from copy import deepcopy

import pytest

from evo_ma.config import Settings
from evo_ma.contracts import ToolResult
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario


class ReceiptRunner:
    """A test double for the execution service; the actual gateway binds files and events."""

    verification_id = "release-gate-fixture"
    isolation_verified = True

    def run_snapshot(self, request, files):
        assert "convert.py" in files
        return ToolResult(request_id=request.request_id, ok=True,
                          data={"tests_run": 2, "passed": True, "exit_code": 0})


@pytest.fixture
def session(tmp_path):
    engine = TeamEngine(Settings(data_dir=tmp_path))
    engine.create(run_id="conversion", goal="Deliver the tested conversion program and its settings.",
                  scenario=build_scenario("measurements"), messages=[], prior_artifacts=[], mode="offline",
                  options={"source_mode": "local_only", "review": True, "require_reviewed_code": True,
                           "materials": {"convert.py": "print(1)\n", "policy.md": "Use metric units."}})
    runtime = engine._for_run("conversion")
    runtime.state = engine.snapshot("conversion")
    runtime.tools.code_runner = ReceiptRunner()
    runtime._active_tools = runtime.tools
    return runtime, runtime.state["tasks"][runtime.state["root_task_id"]]


def submit(runtime, task, refs, kind="answer", events=(), **extra):
    runtime._apply(task, {"kind": "submit", "resume_state": {}, "payload": {
        "result_type": kind, "summary": "Checked candidate.", "artifact_refs": refs,
        "evidence_event_ids": list(events), **extra}})


def tool(runtime, task, name, **args):
    runtime._apply(task, {"kind": "tool", "resume_state": {}, "payload": {"tool_name": name, "arguments": args}})
    runtime._process_tool(runtime.state["requests"][task["pending_request_id"]])
    observation = task["observations"][-1]
    assert observation["status"] == "success", observation
    return observation


def test_root_cannot_release_original_static_or_empty_and_researcher_keeps_selected_sources(session):
    runtime, root = session
    original, policy = root["input"]["inputs"]
    for refs in ([original], [policy], []):
        submit(runtime, root, refs)
        assert root["status"] == "READY" and root["observations"][-1]["payload"]["code"] == "MISSING_REVIEWED_CODE"
    research = runtime._new_task("researcher", "Explain metric units.", root["input"]["scope_id"],
                                 root["input"]["task_id"], [policy], [])
    assert research["input"]["inputs"] == [policy]
    assert [o["payload"]["data"]["artifact_ref"] for o in research["observations"]] == [policy]


def test_release_requires_an_active_independent_pass_on_exact_complete_snapshot(session):
    runtime, root = session
    scope = root["input"]["scope_id"]
    coder = runtime._new_task("coder", "Stage and test the conversion program.", scope,
                              root["input"]["task_id"], [], [])
    tool(runtime, coder, "files.write", path="convert.py", content="print(1)\n", mode="create")
    old = tool(runtime, coder, "artifacts.export", paths=["convert.py"])["payload"]["artifact_refs"][0]
    old_test = tool(runtime, coder, "code.test", artifact_refs=[old], suite="public")
    tool(runtime, coder, "files.write", path="convert.py", content="print(2)\n", mode="update",
         expected_hash=old["sha256"])
    tool(runtime, coder, "files.write", path="units.json", content='"metric"', mode="create")
    refs = tool(runtime, coder, "artifacts.export", paths=["convert.py", "units.json"])["payload"]["artifact_refs"]
    smoke = tool(runtime, coder, "code.test", artifact_refs=refs, suite="public")
    submit(runtime, coder, refs, "code", smoke["evidence_event_ids"])
    qa = runtime.state["tasks"][coder["review_task_id"]]
    checked = tool(runtime, qa, "code.test", artifact_refs=refs, suite="public")
    submit(runtime, qa, [], "review", checked["evidence_event_ids"],
           verdict="pass", reviewed_artifacts=refs, issues=[])
    assert qa["status"] == coder["status"] == "DONE"

    def rejected(delivered):
        submit(runtime, root, delivered)
        assert root["status"] == "READY"
        assert root["observations"][-1]["payload"]["code"] == "MISSING_REVIEWED_CODE"

    rejected([old, refs[1]])
    rejected(refs[:1])  # An approved program cannot shed a tested runtime data dependency.
    coder["review_task_id"] = "another-qa-task"
    rejected(refs)
    coder["review_task_id"] = qa["input"]["task_id"]
    qa["formal_review"]["evidence_event_ids"] = old_test["evidence_event_ids"]
    qa["observations"].append(deepcopy(old_test))
    rejected(refs)  # A real positive receipt for the old version cannot authorize the revision.
    qa["formal_review"]["evidence_event_ids"] = checked["evidence_event_ids"]
    submit(runtime, root, refs)
    assert root["status"] == "DONE" and root["artifact_refs"] == refs
