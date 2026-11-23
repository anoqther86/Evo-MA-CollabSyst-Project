"""Checked releases publish the exact package independently tested by the active QA task."""

from copy import deepcopy

import pytest

from evo_ma.config import Settings
from evo_ma.contracts import ToolResult
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.group_updates import update_lock
from evo_ma.integration.scenarios import build_archived_scenario, build_scenario
from evo_ma.agents.local_materials import local_material_context
from evo_ma.contracts import TaskInput
from evo_ma.runtime.store import atomic_json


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


def test_usage_error_prompts_a_changed_invocation_on_the_same_snapshot(session):
    runtime, root = session
    class ArgumentRunner(ReceiptRunner):
        supports_entry_arguments = True
        def run_snapshot(self, request, files):
            success = request.arguments.get("args") == ["inspect", "blue bin"]
            return ToolResult(request_id=request.request_id, ok=True, data={
                "exit_code": 0 if success else 2, "output":"24" if success else "usage: convert.py inspect LABEL"})
    runtime.tools.code_runner = ArgumentRunner()
    order = runtime._new_task("coder", "Inspect the blue bin.", root["input"]["scope_id"],
                              root["input"]["task_id"], [], [])
    code = next(ref for ref in order["input"]["inputs"] if ref["media_type"] == "text/x-python")
    args = {"entry":"convert.py","artifact_refs":[code]}
    first = tool(runtime, order, "code.run", **args)
    assert first["payload"]["data"]["exit_code"] == 2
    before = len(runtime.state["requests"])
    runtime._apply(order, {"kind":"tool","payload":{"tool_name":"code.run","arguments":args},"resume_state":{}})
    assert order["observations"][-1]["payload"]["code"] == "CHANGE_CLI_ARGUMENTS"
    assert len(runtime.state["requests"]) == before
    fixed = tool(runtime, order, "code.run", **args, args=["inspect", "blue bin"])
    assert fixed["payload"]["data"]["output"] == "24"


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


@pytest.mark.parametrize("explicit_review", [False, True])
def test_public_release_switch_preserves_explicit_broad_review(tmp_path, monkeypatch, explicit_review):
    from evo_ma.cli import build_parser
    from evo_ma.integration.session import Sessions
    from evo_ma.integration.session_cli import dispatch_team

    received = {}
    def capture(self, session, goal, **kwargs):
        received.update(kwargs["options"])
        return {"status": "DONE"}
    monkeypatch.setattr(Sessions, "post", capture)
    args = ["team", "post", "--session", "scope", "--goal", "Deliver the program.",
            "--require-reviewed-code", "--run-entry", "convert.py"]
    dispatch_team(build_parser().parse_args(args + (["--review"] if explicit_review else [])), Settings(data_dir=tmp_path))
    assert received["review"] and received["require_reviewed_code"] and received["run_entry"] == "convert.py"
    assert received.get("code_review_only", False) is not explicit_review


@pytest.mark.parametrize("mode", ["default_formal", "internal_current", "internal_old", "no_internal"])
def test_engineering_brief_admission_depends_on_checked_bytes(tmp_path, monkeypatch, mode):
    from hashlib import sha256
    from pathlib import Path

    roster = Path(__file__).resolve().parents[2] / "fixtures/dev/team_four_release/01_role_initialization.md"
    scenario = build_archived_scenario("units", "software", roster=roster, researcher_implementation="researcher")
    engine = TeamEngine(Settings(data_dir=tmp_path))
    engine.create(run_id="units", goal="Deliver a tested unit converter.", scenario=scenario, messages=[],
                  prior_artifacts=[], mode="offline", options={"source_mode": "local_only", "review": True,
                  "require_reviewed_code": True, "code_review_only": mode != "default_formal"})
    runtime = engine._for_run("units")
    runtime.state = engine.snapshot("units")
    runtime._active_tools = runtime.tools
    scope, root = scenario["scope_id"], runtime.state["root_task_id"]
    researcher = runtime._new_task("researcher", "Provide engineering units.", scope, root, [], [])
    coder = runtime._new_task("coder", "Convert the measurement.", scope, root, [], [])
    coder.update(status="READY", accepted=True)
    # Stub only the upstream critic. The actual write, versioned export, review
    # dispatch, matching, scope checks and delivery receipts are exercised here.
    def critic(key, text):
        if mode == "no_internal":
            return {}
        audited = "Superseded unit guidance." if mode == "internal_old" else text
        return {"validated_proposal_audit": {"verdict": "pass", "report_sha256": sha256(audited.encode()).hexdigest()}}
    monkeypatch.setattr(runtime.tools, "_research_write_evidence", critic)
    body = "Round to the nearest whole millilitre."
    write = tool(runtime, researcher, "files.write", path="units.md", content=body, mode="create")
    ref, = tool(runtime, researcher, "artifacts.export", paths=["units.md"])["payload"]["artifact_refs"]
    researcher["resume_state"]["handoff"] = {"status": "complete", "addressed_criteria": [],
                                             "implementation_steps": [], "test_ideas": [], "gaps": []}
    runtime._submit(researcher, {"result_type": "research", "artifact_refs": [ref], "summary": "Units ready.",
                                 "evidence_event_ids": write["evidence_event_ids"]})
    runtime._reconcile()
    if mode == "default_formal":
        assert researcher["status"] == "WAITING_REVIEW" and ref not in coder["input"]["inputs"]
        reviewer = runtime.state["tasks"][researcher["review_task_id"]]
        submit(runtime, reviewer, [], "review", verdict="pass", reviewed_artifacts=[ref], issues=[])
        runtime._reconcile()
    else:
        assert researcher["status"] == "DONE" and researcher["review_task_id"] is None
    receipts = [o["payload"]["data"] for o in coder["observations"] if o["payload"].get("data", {}).get("artifact_ref") == ref]
    if mode in {"default_formal", "internal_current"}:
        assert ref in coder["input"]["inputs"] and len(receipts) == 1 and receipts[0]["text"] == body
    else:
        assert ref not in coder["input"]["inputs"] and not receipts


class FixtureEntryRunner(ReceiptRunner):
    """Execute only the small, whitelisted programs authored by this test."""
    def run_snapshot(self, request, files):
        import subprocess
        import sys

        if request.tool_name != "code.run":
            return super().run_snapshot(request, files)
        entry = request.arguments["entry"]
        body = files[entry]
        assert body in {b"print(1)\n", b"print(2)\n", b"print(3)\n", b"raise SystemExit(5)\n"}
        completed = subprocess.run([sys.executable, "-I", "-S", "-c", body.decode()], text=True,
                                   capture_output=True, timeout=3)
        return ToolResult(request_id=request.request_id, ok=True, data={
            "exit_code": completed.returncode, "output": completed.stdout})


@pytest.mark.parametrize("revision_fails", [False, True])
def test_early_submission_executes_required_entry_on_each_exact_version(session, revision_fails):
    runtime, root = session
    runtime.state["team_options"].update(run_entry="convert.py", code_review_only=True)
    runtime.tools.code_runner = FixtureEntryRunner()
    coder = runtime._new_task("coder", "Ship the program.", root["input"]["scope_id"], root["input"]["task_id"], [], [])
    tool(runtime, coder, "files.write", path="convert.py", content="print(1)\n", mode="create")
    tool(runtime, coder, "files.write", path="other.py", content="print(3)\n", mode="create")
    refs = tool(runtime, coder, "artifacts.export", paths=["convert.py", "other.py"])["payload"]["artifact_refs"]
    alternate = tool(runtime, coder, "code.run", entry="other.py", artifact_refs=refs)
    assert alternate["payload"]["data"]["output"] == "3\n"

    def required_run(snapshot, expected, exit_code):
        smoke = tool(runtime, coder, "code.test", artifact_refs=snapshot, suite="public")
        submit(runtime, coder, snapshot, "code", smoke["evidence_event_ids"])
        assert coder["status"] == "WAITING_TOOL"
        request = runtime.state["requests"][coder["pending_request_id"]]
        assert request["payload"] == {"tool_name": "code.run",
                                     "arguments": {"entry": "convert.py", "artifact_refs": snapshot}}
        runtime._process_tool(request)
        data = request["result"]["data"]
        assert data["artifact_refs"] == snapshot and data["output"] == expected and data["exit_code"] == exit_code
        submit(runtime, coder, snapshot, "code", smoke["evidence_event_ids"])

    required_run(refs, "1\n", 0)
    assert coder["status"] == "WAITING_REVIEW"
    reviewer = runtime.state["tasks"][coder["review_task_id"]]
    submit(runtime, reviewer, [], "review", verdict="changes_requested", reviewed_artifacts=refs,
           issues=[{"criterion": "Output", "location": "convert.py", "expected": "Print 2",
                    "observed": "Prints 1", "severity": "error", "evidence_event_ids": []}])
    body = "raise SystemExit(5)\n" if revision_fails else "print(2)\n"
    tool(runtime, coder, "files.write", path="convert.py", content=body, mode="update", expected_hash=refs[0]["sha256"])
    revised = tool(runtime, coder, "artifacts.export", paths=["convert.py", "other.py"])["payload"]["artifact_refs"]
    assert revised[0] != refs[0] and revised[1] == refs[1]
    required_run(revised, "" if revision_fails else "2\n", 5 if revision_fails else 0)
    if revision_fails:
        assert coder["status"] == "BLOCKED"
    else:
        assert coder["status"] == "WAITING_REVIEW" and reviewer["input"]["inputs"] == revised
    assert sum(e["type"] == "release_entry_requested" for e in runtime.state["events"]) == 2


@pytest.mark.parametrize("stage", ["pending_offer", "accepted", "formal_qa"])
def test_failed_sibling_does_not_wake_planner_ahead_of_active_coder(session, stage):
    runtime, root = session
    items = [{"local_key": role, "proposed_agent": role, "goal": "Work on the conversion.",
              "input_refs": [], "acceptance": [], "depends_on": []} for role in ("researcher", "coder")]
    runtime._apply(root, {"kind": "plan", "resume_state": {}, "payload": {"items": items, "updates": [],
                    "wait_for": [{"local_key": i["local_key"]} for i in items]}})
    author, coder = (runtime.state["tasks"][key] for key in root["children"])
    if stage != "pending_offer":
        runtime._apply(coder, {"kind": "accept", "resume_state": {}, "payload": {"reason": "Within scope"}})
    if stage == "formal_qa":
        tool(runtime, coder, "files.write", path="convert.py", content="print(1)\n")
        refs = tool(runtime, coder, "artifacts.export", paths=["convert.py"])["payload"]["artifact_refs"]
        tests = tool(runtime, coder, "code.test", artifact_refs=refs, suite="public")
        submit(runtime, coder, refs, "code", tests["evidence_event_ids"])
        assert coder["status"] == "WAITING_REVIEW"
    runtime._finish(author, "FAILED", "No usable engineering report.")
    runtime._reconcile()
    assert root["status"] == "WAITING_CHILD" and root["wait_for"] == [coder["input"]["task_id"]]
    assert sum(t["input"]["assigned_agent"] == "coder" for t in runtime.state["tasks"].values()) == 1
    submit(runtime, root, [])
    assert root["status"] == "WAITING_CHILD" and root["finished_at"] is None
    assert runtime.state["events"][-1]["type"] == "delivery_waits_for_children"
    runtime._finish(coder, "BLOCKED", "Implementation ended without an accepted release.")
    runtime._reconcile()
    assert root["status"] == "READY"
    submit(runtime, root, [])
    assert root["status"] == "READY" and root["observations"][-1]["payload"]["code"] == "MISSING_REVIEWED_CODE"


def test_update_reopens_active_approval_and_supplies_new_evidence_without_altering_candidate(session):
    runtime, root = session
    scope, parent = root["input"]["scope_id"], root["input"]["task_id"]
    initial_policy = root["input"]["inputs"][1]
    research = runtime._new_task("researcher", "Read the policy.", scope, parent, [initial_policy], [])
    coder = runtime._new_task("coder", "Produce an executable conversion.", scope, parent, [], [])
    tool(runtime, coder, "files.write", path="convert.py", content="print(2)", mode="create")
    refs = tool(runtime, coder, "artifacts.export", paths=["convert.py"])["payload"]["artifact_refs"]
    smoke = tool(runtime, coder, "code.test", artifact_refs=refs, suite="public")
    submit(runtime, coder, refs, "code", smoke["evidence_event_ids"])
    qa = runtime.state["tasks"][coder["review_task_id"]]
    tested = tool(runtime, qa, "code.test", artifact_refs=refs, suite="public")
    submit(runtime, qa, [], "review", tested["evidence_event_ids"], verdict="pass",
           reviewed_artifacts=refs, issues=[])
    assert runtime._verified_release(scope, refs)
    update = {"update_id":"scale", "run_id":runtime.state["run_id"], "scope_id":scope,
              "content":"Use centimetres, including a unit label.", "provenance":"human"}
    with update_lock(runtime.store, runtime.state["run_id"]) as path:
        atomic_json(path, {"items":[update]})
    assert runtime._reconcile()
    assert coder["status"] == "WAITING_REVIEW" and qa["status"] == "READY"
    assert "formal_review" not in qa and not runtime._verified_release(scope, refs)
    assert qa["input"]["inputs"] == refs
    assert not any((r["payload"].get("data") or {}).get("tool_name") == "code.test" for r in qa["observations"])
    for task in (research, qa):
        context = local_material_context(TaskInput.model_validate(task["input"]), runtime._context(task))
        assert any(o.payload.get("data", {}).get("text") == update["content"] for o in context.observations
                   if o.payload.get("data", {}).get("tool_name") == "task.material")
    next_role = runtime._new_task("researcher", "Verify the scale.", scope, parent, [initial_policy], [])
    assert next_role["input"]["inputs"] == [initial_policy, *runtime.state["update_sources"]]
    assert "scale" in runtime.state["applied_updates"]


def test_group_update_cannot_supersede_or_disclose_itself_to_private_work(session):
    runtime, root = session
    scope = "private:coder"
    runtime.state["scopes"][scope] = ["human", "coder"]
    private = runtime._new_task("coder", "Summarize a private note.", scope, None, [], [])
    with update_lock(runtime.store, runtime.state["run_id"]) as path:
        atomic_json(path, {"items": [{"update_id": "public-note", "run_id": runtime.state["run_id"],
            "scope_id": root["input"]["scope_id"], "content": "Return the totals in cm.", "provenance": "human"}]})
    submit(runtime, private, [])
    assert private["status"] == "DONE"
    assert not private["input"]["inputs"] and not private["observations"]
    assert not any(m.message_id == "update-public-note" for m in runtime._context(private).messages)
    assert runtime.state["applied_updates"] == ["public-note"]
