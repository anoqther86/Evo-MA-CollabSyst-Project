from types import SimpleNamespace
from hashlib import sha256

from evo_ma.integration.review_progress import check


def test_leader_contacts_active_reviewer_then_stops_unresolved_work():
    artifact = {"artifact_id":"plan","version":3,"sha256":sha256(b"content").hexdigest()}
    root = {"status":"WAITING_CHILD","input":{"assigned_agent":"coordinator","scope_id":"group:test"}}
    review = {"status":"READY","input":{"task_id":"inspect","scope_id":"group:test","task_kind":"review",
                                        "assigned_agent":"reviewer","inputs":[artifact]},"observations":[]}
    events, notices = [], []
    state = {"root_task_id":"lead","tasks":{"lead":root,"inspect":review},"events":events}
    engine = SimpleNamespace(state=state, _observation=lambda *a: notices.append(a),
                             _event=lambda name,*a,**kw:name,
                             _finish=lambda t,status,reason:t.update(status=status,error=reason))
    def step(seconds, who="inspect"):
        events.append({"type":"role_step","task_id":who,"data":{"elapsed_ms":seconds*1000}})
    assert check(engine)
    step(100,"other")
    assert not check(engine)
    step(50)
    review["status"] = "WAITING_HUMAN"
    assert not check(engine)
    review["status"] = "READY"
    assert check(engine) and len(notices) == 2 and notices[0][1] == "leader_review_check_in"
    assert not check(engine)
    review["observations"].append({"type":"tool","status":"success","request_id":"r","evidence_event_ids":["e"],
        "payload":{"ok":True,"request_id":"r","data":{"tool_name":"files.read",
            "artifact_ref":artifact,"text":"content","sha256":artifact["sha256"]}}})
    assert check(engine) and "check_step" not in review["review_watch"]
    step(46)
    assert check(engine)
    step(46)
    assert check(engine) and review["status"] == "BLOCKED"
    assert notices[-1][1] == "review_escalated" and notices[-1][4]["clearance"] is False
