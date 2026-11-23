from evo_ma.integration.delivery_progress import checkpoint, failed_child_inventory, metrics


class Recovery:
    def __init__(self):
        self.root = {"input":{"task_id":"root", "scope_id":"group:x"}, "children":["film", "notes"],
                     "customer_products":[{"requested_item":"Film", "filename":"film.txt", "owner":"coder",
                                           "sources":[]}]}
        writer = {"status":"FAILED", "input":{"task_id":"film", "assigned_agent":"coder"}}
        notes = {"status":"DONE", "input":{"task_id":"notes", "assigned_agent":"researcher"}, "artifact_refs":[]}
        self.state = {"root_task_id":"root", "tasks":{"root":self.root, "film":writer, "notes":notes},
                      "events":[], "artifacts":{}}

    def _event(self, typ, task, scope, **data):
        self.state["events"].append({"type":typ,"scope_id":scope,"task_id":task,"data":data})
        return str(len(self.state["events"]))

    def _observation(self, task, *args):
        assert task is self.root

    def _finish(self, task, status, message):
        task.update(status=status, error=message)


def test_recovery_repeats_require_same_deliverable_inputs_and_have_bounded_cost():
    e = Recovery()
    work = {"target_agent":"coder","goal":"Submit film.txt", "input_refs":[]}
    assert not checkpoint(e, e.root, "delegate", work, {})
    e._event("role_step", "film", "group:x", usage={"calls":3})
    assert checkpoint(e, e.root, "delegate", work, {})
    assert e.root["status"] == "READY"
    assert metrics(e.state)["stalled_recovery_calls"] == 3
    assert not checkpoint(e, e.root, "delegate", {**work, "goal":"Fix audio synchronization in film.txt"}, {})
    assert checkpoint(e, e.root, "delegate", work, {})
    assert e.root["status"] == "BLOCKED" and "Film" in e.root["error"]
    e.root["requirement_version"] = 2
    assert not checkpoint(e, e.root, "delegate", work, {})


def test_evidence_is_not_a_customer_product_and_new_prerequisite_resets_recovery():
    e = Recovery()
    payload = {"status":"FAILED"}
    assert failed_child_inventory(e.state, e.root, "child", "error", payload)["delivery_inventory"]["missing_products"] == ["Film"]
    work = {"target_agent":"coder","goal":"Submit film.txt", "input_refs":[]}
    assert not checkpoint(e, e.root, "delegate", work, {})
    e.state["tasks"]["notes"]["artifact_refs"] = [{"artifact_id":"evidence", "version":1, "sha256":"new evidence"}]
    e._event("task_terminal", "notes", "group:x", status="DONE")
    e._event("role_step", "film", "group:x", usage={"calls":2})
    assert not checkpoint(e, e.root, "delegate", work, {})
    assert metrics(e.state)["stalled_recovery_calls"] == 0
