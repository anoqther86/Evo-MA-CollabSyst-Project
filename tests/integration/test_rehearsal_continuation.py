import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


script = Path(__file__).resolve().parents[2] / "scripts/integration/rehearse.py"
spec = importlib.util.spec_from_file_location("equipment_rehearsal", script)
rehearse = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rehearse)


def rehearsal(tmp_path):
    return rehearse.Rehearsal(SimpleNamespace(session="desk", mode="live", env_file=None,
        data_dir=tmp_path, output=tmp_path / "new.json", continue_session=True, retry_round_two=False))


def test_running_round_resumes_without_post_or_second_reply(tmp_path, monkeypatch):
    run = rehearsal(tmp_path)
    scope = "group:desk"
    scenario = {"scope_id": scope, "profile": "equipment", "session_id": "desk"}
    root = {"task_id": "root", "actor_id": "desk_lead"}
    current = {"run_id": "desk-r1", "goal": run.assignments[0]["goal"], "status": "RUNNING",
               "tasks": [root], "provenance": "proxy-rehearsal"}
    history = {"session_id": "desk", "scenario": scenario, "mode": "live", "runs": [current]}
    reply = {"reply_id": "old-reply", "request_id": "q", "scope_id": scope, "run_id": "desk-r1",
             "provenance": "proxy-rehearsal", "answer": "workshop-17"}
    request = {"request_id": "q", "task_id": "root", "type": "human", "status": "ANSWERED",
               "scope_id": scope, "payload": {"question": "Which batch?", "question_type": "clarification"},
               "answer": reply}
    state = {"mode": "real", "run_id": "desk-r1", "scenario": scenario, "revision": 14,
             "team_options": {"acceptance": run.assignments[0]["acceptance"]}, "consumed_replies": ["old-reply"],
             "requests": {"q": request}}
    calls = []

    def cli(operation, *arguments):
        calls.append(operation)
        if operation == "export":
            return history
        assert operation == "resume"
        return {**current, "status": "DONE"}

    monkeypatch.setattr(run, "command", cli)
    monkeypatch.setattr(run, "snapshot", lambda run_id: state)
    monkeypatch.setattr(run, "evaluate", lambda index, result, snapshot, row: row.update(independent_outcome="passed"))
    assert run.run_round(1, run.recover_round_one())
    assert calls == ["export", "resume"]
    assert [(r["origin"], r["reply_id"]) for r in run.report["rounds"][0]["interactions"]] == [
        ("recovered_from_snapshot", "old-reply")]


@pytest.mark.parametrize(("names", "digest_matches", "passes"), [
    (["workspace/desk-events.json"], True, True),
    (["a/desk-events.json", "b/desk-events.json"], True, False),
    (["workspace/desk-events.json", "extra.json"], True, False),
    (["workspace/desk-events.json"], False, False),
])
def test_manifest_requires_unique_single_file_and_raw_digest(tmp_path, monkeypatch, names, digest_matches, passes):
    run = rehearsal(tmp_path)
    body = json.dumps({"batch": rehearse.BATCH, "records": [
        {"ticket": t, "item": item, "state": state} for t, (item, state) in rehearse.TICKETS.items()]})
    digest = hashlib.sha256(body.encode()).hexdigest()
    ref = {"artifact_id": "ledger", "version": 1, "sha256": digest if digest_matches else "0" * 64}
    result = {"run_id": "desk-r1", "status": "DONE", "artifacts": [{"ref": ref, "source_run_id": "desk-r1"}],
              "tasks": [{"task_id": "root", "artifact_refs": [ref]}]}
    state = {"root_task_id": "root", "scenario": {"scope_id": "group:desk"}, "requests": {}}
    monkeypatch.setattr(run, "command", lambda *args: {"ref": ref, "files": dict.fromkeys(names, body)})
    row = {"interactions": []}
    run.evaluate(1, result, state, row)
    assert row["task_gates"]["exported_json_bytes"] is passes


@pytest.mark.parametrize("scenario", ["failed_original", "extra_assignment", "changed_assignment", "already_passed"])
def test_round_two_retry_preserves_first_attempt_and_posts_once(tmp_path, monkeypatch, scenario):
    run = rehearsal(tmp_path)
    run.args.continue_session, run.args.retry_round_two = False, True
    team = {"scope_id": "group:desk", "profile": "equipment", "session_id": "desk"}
    runs, states = [], {}
    root = {"task_id": "root", "actor_id": "desk_lead"}
    for n, outcome in enumerate(["DONE", "FAILED"], start=1):
        goal = run.assignments[n-1]
        run_id = f"desk-r{n}"
        runs.append({"run_id": run_id, "status": outcome, "goal": goal["goal"], "provenance": "proxy-rehearsal",
                     "tasks": [root], "execution_time_s": 20})
        states[run_id] = {"mode": "real", "run_id": run_id, "scenario": team, "revision": n, "root_task_id": "root",
                          "tasks": {"root": {"error": "MODEL_ERROR" if n==2 else None}}, "requests": {},
                          "team_options": {"acceptance": goal["acceptance"]}}
    if scenario == "extra_assignment":
        runs.append(dict(runs[-1]))
    elif scenario == "changed_assignment":
        runs[-1]["goal"] = "A different assignment"
    elif scenario == "already_passed":
        runs[-1]["status"] = "DONE"
    posts, graded = [], []

    def command(op, *args):
        if op == "export":
            return {"runs": runs, "scenario": team, "session_id": "desk", "mode": "live"}
        assert op == "post"
        posts.append(args)
        fresh = {**runs[1], "status": "DONE", "run_id": args[args.index("--run-id")+1]}
        states[fresh["run_id"]] = {**states["desk-r2"], "run_id": fresh["run_id"]}
        return fresh

    def grade(index, status, snapshot, row):
        graded.append(status["run_id"])
        row.update(independent_outcome="passed" if status["status"]=="DONE" else "failed")

    monkeypatch.setattr(run, "command", command)
    monkeypatch.setattr(run, "snapshot", states.__getitem__)
    monkeypatch.setattr(run, "evaluate", grade)
    outcome = run.run()
    if scenario != "failed_original":
        assert outcome == 1 and not posts
        return
    assert outcome == 0 and graded == ["desk-r1", "desk-r2", "desk-r2-retry1"]
    assert len(posts) == 1 and posts[0][posts[0].index("--goal")+1] == run.assignments[1]["goal"]
    assert run.report["round_two_retry"]["prior_root_error"] == "MODEL_ERROR"
    assert run.report["metrics"]["attempt_pass_rate"] == 2 / 3
