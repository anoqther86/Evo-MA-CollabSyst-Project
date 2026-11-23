from copy import deepcopy
from hashlib import sha256

import pytest

from evo_ma.integration.reviewed_delivery import reviewed_documents
from test_requester_rework import returned_package, revise


def test_reviewed_partial_is_downloadable_while_leader_waits_and_after_cutoff(tmp_path, monkeypatch):
    products = [
        {"requested_item":"Gallery display","filename":"display.html","owner":"coder"},
        {"requested_item":"Visitor map","filename":"map.svg","owner":"coordinator"},
    ]
    sessions, initial, _ = returned_package(tmp_path, monkeypatch, primary_path="display.html",
                                             interim_products=products)
    stopped = revise(sessions, initial, "Edit display.html: change the heading.")
    assert stopped["status"] == "BLOCKED"
    current = stopped["current_result"]
    revised = next(doc for doc in current["documents"] if doc["name"] == "display.html")
    assert revised["file_review"]["verdict"] == "pass"
    assert revised["file_review"]["ref"] == revised["ref"] and revised["file_review"]["read_event"]
    assert not current["independent_approval"] and "Visitor map" in " ".join(current["unresolved"])

    read_snapshot = sessions.engine.snapshot
    snapshot = deepcopy(read_snapshot(stopped["run_id"]))
    root = snapshot["tasks"][snapshot["root_task_id"]]
    snapshot["status"], root["status"] = "RUNNING", "WAITING_CHILD"
    monkeypatch.setattr(sessions.engine, "snapshot", lambda run_id:
                        snapshot if run_id == stopped["run_id"] else read_snapshot(run_id))
    active = sessions.status("catalogue")
    stage = active["reviewed_stage"]
    assert "delivery_review" not in active and "current_result" not in active and "delivery_id" not in stage
    assert stage["documents"] == [revised] and not stage["independent_approval"]
    assert revised["download_name"] in active["messages"][-1]["content"]
    assert any("Interim file available: display.html" in m["content"] for m in active["messages"])
    ref = revised["ref"]
    downloaded = sessions.artifact("catalogue", ref["artifact_id"], ref["version"])
    assert downloaded["status"] == "interim_result"
    assert downloaded["download_names"]["display.html"] == revised["download_name"]
    assert sha256(downloaded["files"]["display.html"].encode()).hexdigest() == ref["sha256"]
    with pytest.raises(ValueError, match="No matching complete delivery"):
        sessions.review_delivery("catalogue", stopped["run_id"], current["delivery_id"], "approve")

    scope = snapshot["scenario"]["scope_id"]
    assert not reviewed_documents(snapshot, "group:another")
    authorship = next(p for p in root["customer_products"] if p["filename"]=="display.html")
    authorship["owner"] = "coordinator"
    writer = snapshot["tasks"][snapshot["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]["source_task_id"]]
    writer["accepted_writer_products"] = [ref]
    draft = reviewed_documents(snapshot, scope)
    assert len(draft) == 1 and draft[0]["pending_owner_handoff"] == ["coordinator"]
    writer["accepted_writer_products"] = []
    assert not reviewed_documents(snapshot, scope)
    authorship["owner"] = "coder"
    examiner = snapshot["tasks"][revised["review_task_id"]]
    original_observations = examiner["observations"]
    examiner["observations"] = []
    assert not reviewed_documents(snapshot, scope)
    examiner["observations"] = original_observations
    snapshot["events"].append({"type":"human_update_applied","scope_id":scope})
    assert not reviewed_documents(snapshot, scope)
