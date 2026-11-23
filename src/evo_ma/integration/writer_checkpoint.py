"""Hold a submitted draft until a distinct, same-group Coordinator step accepts it."""
from evo_ma.contracts import TERMINAL_STATUSES


def schedule(engine, writer, check):
    inp = writer["input"]
    scope = inp["scope_id"]
    try:
        engine._delegate(writer, {"target_agent":"coordinator", "goal":inp["goal"],
                       "input_refs":check["candidate"]["artifact_refs"], "acceptance":inp["acceptance"],
                       "reason":"Check the submitted bodies against the producer's assignment."})
    except ValueError as exc:
        if "BUDGET_EXCEEDED" not in str(exc):
            raise
        engine._finish(writer, "BLOCKED", f"Coordinator acceptance unavailable: {exc}")
        return
    gate = engine.state["tasks"][writer["wait_for"][0]]
    gate_id = gate["input"]["task_id"]
    gate.update(writer_checkpoint=inp["task_id"], accepted=True, offer_answered=True, status="READY")
    check = {**check, "writer_task_id":inp["task_id"]}
    event = engine._event("writer_checkpoint_requested", gate_id, scope, writer=inp["task_id"],
                          candidate=check["candidate"]["artifact_refs"])
    engine._observation(gate, event, "error", "error", check, [event])
    writer.update(status="WAITING_CHILD", wait_for=[gate_id], pending_writer_checkpoint=gate_id)


def _last_decision(state, scope):
    return next((m["message_id"] for m in reversed(state["messages"])
                 if m["scope_id"] == scope and m["sender"] == "human"
                 and not m["message_id"].startswith("history-")), None)


def _packet(gate):
    return next(o["payload"] for o in reversed(gate["observations"])
                if o["payload"].get("code") == "CHECK_PROPOSED_DELIVERY")


def resolve(engine, gate, reply):
    """Only an exact pass, a concrete return, or a bounded check failure may affect the writer."""
    writer = engine.state["tasks"][gate["writer_checkpoint"]]
    gate_id, scope = gate["input"]["task_id"], gate["input"]["scope_id"]
    if writer.get("pending_writer_checkpoint") != gate_id or writer["status"] in TERMINAL_STATUSES:
        engine._finish(gate, "CANCELLED", "The writer is no longer waiting for this check.")
        return
    check = _packet(gate)
    candidate = check["candidate"]
    current_decision = _last_decision(engine.state, scope)
    payload = reply["payload"]
    locations = reply.get("resume_state", {}).get("writer_product_paths", [])
    if not isinstance(locations, list):
        locations = []
    verified = [f for f in check["files"] if f["name"] in locations]
    if current_decision != check["last_decision"]:
        disposition, reason = "return", "The requester changed the assignment. Check the draft against the new instruction."
    elif reply["kind"] == "submit" and payload == candidate and (verified or check["allow_inline"] and "inline" in locations):
        disposition, reason = "accept", "The Coordinator verified the commissioned bodies in this delivery."
    elif reply["kind"] == "fail" and payload["error_code"] == "DEPENDENCY_FAILED":
        disposition, reason = "return", payload["message"]
    elif not check.get("format_repair"):
        event = engine._event("team_check_format_retry",gate_id,scope,check="writer_checkpoint")
        engine._observation(gate,event,"error","error",{**check,"format_repair":
            "Return a separate assessment of the same submission using the specified verdict and item fields."},[event])
        gate["status"] = "READY"
        return
    else:
        disposition, reason = "blocked", "The Coordinator could not reach a valid decision on the submitted work."

    writer.pop("pending_writer_checkpoint")
    writer["wait_for"] = []
    gate["summary"] = reason
    gate["notified"] = True  # The decision is delivered directly to the original writer below.
    engine.state["requests"][gate["parent_request_id"]].update(status="DONE")
    engine._finish(gate, "DONE" if disposition != "blocked" else "BLOCKED")
    event = engine._event("writer_checkpoint_decided", gate_id, scope, writer=writer["input"]["task_id"],
                          disposition=disposition, candidate=candidate["artifact_refs"], reason=reason)
    if disposition == "accept":
        observed = {(f["ref"],f["version"],f["sha256"]) for f in verified}
        writer["accepted_writer_products"] = [r for r in candidate["artifact_refs"]
                                             if (r["artifact_id"],r["version"],r["sha256"]) in observed]
        engine._submit(writer, candidate)
        engine._observation(writer,event,"child","success",{"task_id":gate_id,"status":"DONE","summary":reason},[event])
    elif disposition == "return":
        engine._request_delivery_repair(writer,candidate,reason,current_decision,writer=True)
    else:
        engine._finish(writer,"BLOCKED",reason)


def reconcile(engine):
    changed = False
    for writer in engine.state["tasks"].values():
        gate_id = writer.get("pending_writer_checkpoint")
        if gate_id and writer["status"] not in TERMINAL_STATUSES:
            gate = engine.state["tasks"][gate_id]
            if gate["status"] in TERMINAL_STATUSES:
                writer.pop("pending_writer_checkpoint")
                engine._finish(writer,"BLOCKED",f"Coordinator acceptance unavailable: {gate['status']}.")
                changed = True
            elif _last_decision(engine.state, gate["input"]["scope_id"]) != _packet(gate)["last_decision"]:
                resolve(engine,gate,{"kind":"superseded","payload":{}})
                changed = True
    return changed
