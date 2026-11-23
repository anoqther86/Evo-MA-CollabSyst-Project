import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from evo_ma.config import Settings
from evo_ma.integration.native_team import NativeTeam, read
from evo_ma.integration.roster_identity import read_roster, recognize_roster
from evo_ma.runtime.store import atomic_json


def test_newly_written_files_are_pinned_for_execution_with_order_scoped_grants(tmp_path):
    from evo_ma.integration import native_file_actions
    from evo_ma.integration.native_space import NativeSpace
    from evo_ma.integration.native_work import tool_turns_remaining
    actors = ["chair","writer","reader","checker"]
    space = NativeSpace(tmp_path, "edition", actors, offline=True)
    grants = ["files.read","files.write","artifacts.export","code.run"]
    order = {"actor_id":"writer","outputs":["report.py"],"tools":grants}
    original = space.supply("report.py","print('previous')")
    draft = space.execute("writer","files.write",{"path":"report.py","text":"print('corrected')"},grants=grants)
    unrelated = space.execute("writer","files.write",{"path":"notes.txt","text":"private"},grants=grants)
    observations = [{"tool":"files.write","result":r} for r in (draft,unrelated)]
    snapshot = {"report.py":original}
    pin = native_file_actions.pin_drafts_for_execution
    assert pin(space,{**order,"tools":["code.run"]},snapshot,observations,10) == []
    receipts = pin(space,order,snapshot,observations,10)
    ref = receipts[0]["result"]
    assert set(snapshot) == {"report.py"} and snapshot["report.py"] == ref
    assert ref["sha256"] == draft["sha256"] and ref["owner"] == "writer"
    assert space.inspect(ref)["text"] == "print('corrected')" and space.inspect(original)["text"] == "print('previous')"
    assert pin(space,order,snapshot,[*observations,*receipts],10) == []
    assert tool_turns_remaining([*observations,*receipts]) == tool_turns_remaining(observations)


@pytest.mark.parametrize("stale", ["never","once","repeated"])
def test_bounded_live_calls_and_chunked_export_submission(tmp_path, stale):
    team = NativeTeam(Settings(tmp_path), "gates")
    fixture = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    team.create(recognize_roster(read_roster(fixture)), [], 2, 780, "offline", "local_only", 2, 2)
    state = read(team.path)
    state["mode"] = "live"
    atomic_json(team.path,state)
    name = "gate.txt"
    def model(messages, schema, budget):
        title = schema["title"]
        if title in {"WorkPlan","ClassroomWorkAction"}:
            data = json.loads(messages[1]["content"])
            assert 0 < data["work_progress"]["task_remaining_s"] <= 390
            assert data["work_progress"]["later_tasks"] == 1
        if title == "WorkPlan":
            assert budget.remaining_seconds == 45
            result = {"deliverables":[name], "orders":[
                {"id":"write","actor_id":"quill","capability":"produce","goal":"Write directions.",
                 "tools":["files.write","artifacts.export"],"outputs":[name],"depends_on":[],"acceptance":["Two gates."]},
                {"id":"check","actor_id":"reed","capability":"review","goal":"Check directions.",
                 "tools":["files.read"],"outputs":[],"depends_on":["write"],"acceptance":["Two gates."]}]}
        elif title == "LeaderAcceptance":
            result = {"decision":"deliver","name":"","reason":"Both gate names verified."}
        elif data["leader_order"]["id"] == "check":
            assert budget.remaining_seconds == 45 and data["opened_files"][0]["text"] == "North and south."
            result = {"kind":"review","verdict":"pass","items":[
                {**data["review_targets"][0],"verdict":"pass","reason":"The two gates are named."}]}
        else:
            assert budget.remaining_seconds == 90
            obs = data["tool_observations"]
            assert all("text" not in o["result"] for o in obs if o["tool"] == "files.write")
            writes = [r for r in obs if r["tool"] == "files.write" and r["result"].get("ok")]
            stale_errors = [r["result"] for r in obs if r["result"].get("code") == "STALE_DRAFT_BASE"]
            if not writes:
                result = {"kind":"tool","tool":"files.write","arguments":{"path":name,"text":"North"}}
            elif len(writes) == 1:
                h = data["file_access"]["draft_hashes"][name]
                if stale_errors:
                    assert stale_errors[-1]["current_sha256"] == h
                incorrect = stale == "repeated" or (stale == "once" and not stale_errors)
                result = {"kind":"tool","tool":"files.write","arguments":{"path":name, "text":" and south.",
                          "append_after_sha256":"0"*64 if incorrect else h}}
            elif not data["file_access"]["ready_exports"]:
                result = {"kind":"tool","tool":"artifacts.export","arguments":{"path":name}}
            else:
                assert data["file_access"]["ready_exports"] == [name]
                result = {"kind":"submit","summary":"Deliver the assembled guide.", "files":[], "use_exports":[name]}
        return SimpleNamespace(ok=True,content=result)

    team._client = SimpleNamespace(generate_json=model)
    final = team.start(goal="Deliver directions to both gates.")
    if stale == "repeated":
        assert final["status"] == "BLOCKED" and "repeated the same stale append" in final["error"]
        assert not final["staged_files"]
        observations = read(team.path)["runs"][-1]["orders"][0]["observations"]
        assert [r["result"]["text"] for r in observations if r["result"].get("ok")] == ["North"]
    else:
        assert final["status"] == "AWAITING_HUMAN", final.get("error")
        artifact, = final["delivery"]["files"]
        assert artifact["version"] == 1 and artifact == final["reviews"][0]["ref"]
        assert team.archived_file(artifact)["text"] == "North and south."


@pytest.mark.parametrize("failure,code,expected_calls", [("output_truncated","BUDGET_EXCEEDED",2),
                                                       ("timeout","TIMEOUT",2), ("http_429","MODEL_ERROR",1),
                                                       (None,"BUDGET_EXCEEDED",1)])
def test_service_limits_and_incomplete_responses_take_different_recovery_paths(tmp_path, failure, code, expected_calls):
    team = NativeTeam(Settings(tmp_path), "response")
    fixture = Path(__file__).resolve().parents[2] / "fixtures/dev/reading_room"
    team.create(recognize_roster(read_roster(fixture)), [], 1, 300, "offline", "local_only", 2, 2)
    state = read(team.path)
    state["mode"] = "live"
    atomic_json(team.path,state)
    attempts = []
    def fail(messages,schema,budget):
        attempts.append(messages[-1]["content"])
        return SimpleNamespace(ok=False, error=SimpleNamespace(code=code))
    team._client = SimpleNamespace(generate_json=fail, last_transport_error=failure)
    final = team.start(goal="Make a route guide.")
    assert final["status"] == "BLOCKED" and len(attempts) == expected_calls
    if failure == "output_truncated":
        assert "smaller complete action" in attempts[-1]
