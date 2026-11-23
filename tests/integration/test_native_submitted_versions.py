import json

import pytest

from evo_ma.integration import native_review_versions, native_work
from evo_ma.integration.native_space import NativeSpace


READ = ["files.read"]
WRITE = ["files.read","files.write","artifacts.export"]
CHECK = {"id":"check","actor_id":"reader","goal":"Verify this public notice.",
         "capability":"review","tools":READ,"outputs":[],"depends_on":["write"],
         "acceptance":["Reflect the requester's opening-hours amendment."]}
ACTORS = ["writer","reader","witness","speaker"]


def test_current_package_keeps_the_selected_base_across_multiple_targeted_revisions(tmp_path):
    space = NativeSpace(tmp_path,"halls",ACTORS,offline=True)
    def submit(name, body):
        return space.publish("writer",name,body,grants=WRITE)
    v1 = submit("board.md","Gate A\n")
    other = submit("key.txt","Initial\n")
    run = {"orders":[{"id":"write","baseline":[v1,other]}],"events":[]}
    native_review_versions.record_request(run, [v1], "Add the new hours.")
    v2 = submit("board.md","Gate A\nNew hours\n")
    opens = space.open_files("reader",[v2,other],grants=READ)
    rows, old = native_review_versions.context(run,CHECK,[v2,other],opens,space)
    changed, unaffected = rows
    assert changed["relation"] == "revised" and changed["base"]["version"] == 1
    assert changed["current"]["version"] == 2 and changed["request"] == "Add the new hours."
    assert changed["delta"]["added"] == "New hours\n" and changed["delta"]["removed"] == ""
    assert changed["delta"]["complete"] and "request" not in unaffected and not old
    native_review_versions.record_request(run,[v2],"Delete the A.")
    v3 = submit("board.md","Gate\nNew hours\n")
    run["events"] = [{"event":"independent_review","order_id":"check","ref":v2}]
    opens = space.open_files("reader",[v3],grants=READ)
    rows, old = native_review_versions.context(run,CHECK,[v3],opens,space)
    assert rows[0]["base"]["version"] == 2 and rows[0]["request"] == "Delete the A."
    assert rows[0]["delta"]["removed"] == " A" and old["board.md"] == "Gate A\nNew hours\n"
    with pytest.raises(ValueError,match="must open"):
        native_review_versions.context(run,CHECK,[v3],[{**opens[0],"opened_by":"someone-else"}],space)


def test_ambiguous_identical_bytes_require_current_version_and_artifact_in_actual_vote(tmp_path):
    space = NativeSpace(tmp_path,"stations",ACTORS,offline=True)
    v1 = space.publish("writer","log.md","Open.",grants=WRITE)
    space.publish("writer","log.md","Closed.",grants=WRITE)
    current = space.publish("writer","log.md","Open.",grants=WRITE)
    support = space.publish("reader","log.md","Open.",grants=WRITE)
    run = {"orders":[],"events":[{"event":"independent_review","order_id":"check","ref":v1}]}
    # Last row is the reviewer's own copy. Only the writer's edition is the target.
    opened = space.open_files("reader",[current,support],grants=READ)
    versions,_ = native_review_versions.context(run,CHECK,[current],opened,space)
    assert versions[0]["relation"] == "reverted" and versions[0]["requires_identity_echo"]
    def vote(**echo):
        def decide(messages,schema):
            packet = json.loads(messages[-1]["content"])
            assert packet["review_targets"][0]["version"] == 3
            assert packet["opened_files"][0]["owner"] == "writer"
            return {"kind":"review","verdict":"pass","items":[
                {"name":"log.md","sha256":current["sha256"],"verdict":"pass","reason":"Opening matches the request.",**echo}]}
        return native_work.perform(decide, actor={"actor_id":"reader","instructions":"Read the current log."},
            order=CHECK, goal=CHECK["goal"], inputs=opened, review_targets=[current], version_context=versions)
    for wrong in ({}, {"version":1,"artifact_id":current["artifact_id"]},
                  {"version":3,"artifact_id":support["artifact_id"]}):
        with pytest.raises(ValueError, match="submitted identity"):
            vote(**wrong)
    assert vote(version=3,artifact_id=current["artifact_id"])["verdict"] == "pass"
    with pytest.raises(ValueError, match="artifact ID and version"):
        native_work._input_map(opened[1:], [current])


def test_large_revision_describes_the_actual_bounded_change_without_claiming_it_is_complete():
    diff = native_review_versions._delta("unchanged\nold\n", "unchanged\n"+"ñ"*1800+"\n")
    assert diff["line"] == 2 and len(diff["added"]) == 1200
    assert diff["added_characters"] == 1800 and diff["removed"] == "old" and not diff["complete"]
