"""Team-level artifact review follows the submitted versions and acceptance criteria."""

import hashlib

import pytest

from evo_ma.config import Settings
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions


@pytest.mark.parametrize("revise,extra_criterion,expected_reviews", [
    (False, False, 1),
    (True, False, 2),
    (False, True, 2),
])
def test_review_of_forwarded_child_does_not_approve_new_versions_or_criteria(
        tmp_path, revise, extra_criterion, expected_reviews):
    def action(kind, **payload):
        return {"kind": kind, "payload": payload}

    def submit(refs):
        return action("submit", result_type="answer", summary="Attached the release note.",
                      artifact_refs=refs, evidence_event_ids=[])

    filename = "release.txt"
    export = action("tool", tool_name="artifacts.export", arguments={"paths": [filename]})
    root = [action("tool", tool_name="files.write", arguments={"path": filename, "content": "first"}),
            export,
            action("delegate", target_agent="researcher", goal="Confirm the assigned note.",
                   acceptance=["Read the note"], input_refs="$OBSERVATION_ARTIFACTS", reason="Check the note.")]
    if revise:
        digest = hashlib.sha256(b"first").hexdigest()
        root.extend([action("tool", tool_name="files.write", arguments={
            "path": filename, "content": "revised", "mode": "update", "expected_hash": digest}), export])
    root.append(submit("$OBSERVATION_ARTIFACTS"))
    criteria = ["Read the note"]
    if extra_criterion:
        criteria.append("Check final release formatting")
    review = action("submit", result_type="review", summary="Checked all specified versions.",
                    verdict="pass", issues=[], reviewed_artifacts="$INPUTS", artifact_refs=[], evidence_event_ids=[])
    sessions = Sessions(tmp_path, TeamEngine(Settings(data_dir=tmp_path)))
    sessions.create(build_scenario("release"), "offline")
    status = sessions.post("release", "Deliver the release note.", run_id="reviewed-note", options={
        "review": True, "acceptance": criteria,
        "scripts": {"coordinator": root, "researcher": [submit("$INPUTS")], "reviewer": [review]}})
    assert status["status"] == "DONE"
    state = sessions.engine.snapshot("reviewed-note")
    task = state["tasks"][state["root_task_id"]]
    checks = [t for t in state["tasks"].values() if t["review_of"] is not None]
    assert all(t["status"] == "DONE" and t["input"]["task_kind"] == "review" for t in checks)
    assert len(checks) == expected_reviews
    if expected_reviews == 2:
        assert state["tasks"][task["review_task_id"]]["input"]["inputs"] == task["artifact_refs"]
    else:
        assert checks[0]["input"]["inputs"] == task["artifact_refs"]
    if revise:
        assert {ref["version"] for ref in task["artifact_refs"]} == {1, 2}

    if expected_reviews == 1:
        # Replayed states can contain a closed task without an authoritative pass
        # on the exact version. Its recorded lifecycle alone cannot exempt a delivery.
        runtime = sessions.engine._for_run("reviewed-note")
        runtime.state = state
        payload = {"artifact_refs": task["artifact_refs"]}
        for prior in ({}, {"verdict": "changes_requested", "reviewed_artifacts": task["artifact_refs"]},
                      {"verdict": "pass", "reviewed_artifacts": []}):
            checks[0]["formal_review"] = prior
            assert runtime._needs_review(task, payload)
