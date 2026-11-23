from copy import deepcopy
from hashlib import sha256

from evo_ma.config import Settings
from evo_ma.integration import engine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.integration.submission_evidence import reconcile
from evo_ma.providers import MockModelClient


def test_return_reviewed_museum_permit_repairs_unknown_receipts_without_rewriting(tmp_path, monkeypatch):
    delegate = {"kind":"delegate","payload":{"target_agent":"reviewer","goal":"Inspect permit.md.",
        "input_refs":["ref1"],"acceptance":["Two blue stamps are required."],"reason":"Verify the label count."}}
    review = {"ref1":{"verdict":"pass","excerpt":"two blue stamps","reason":"The requested count is present."}}
    offer = {"kind":"submit","payload":{"result_type":"answer","summary":"Return the inspected original permit.",
        "artifact_refs":["ref1"],"evidence_event_ids":["evt-000046", "evt-000056"]}}
    client = MockModelClient([delegate, review, offer, {"verdict":"complete","reason":"Permit checked."}])
    monkeypatch.setattr(engine, "TrustedModelClient", lambda *args:client)
    sessions = Sessions(tmp_path,engine.TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("museum"),"live",source_mode="local_only")
    result = sessions.post("museum","Independently review permit.md and forward the unchanged original.",
                            run_id="return-permit",options={"materials":{"permit.md":"Use two blue stamps."}})
    state = sessions.engine.snapshot("return-permit")
    assert result["status"] == "DONE"
    event, = [e for e in state["events"] if e["type"] == "submission_evidence_corrected"]
    assert event["data"]["invalid_ids"] == ["evt-000046","evt-000056"]
    assert event["data"]["artifact_refs"] == state["supplied_refs"]
    corrected = event["data"]["corrected_ids"]
    assert corrected and set(corrected) <= {e["event_id"] for e in state["events"] if e["scope_id"] == event["scope_id"]}
    assert len(state["tasks"]) == 2


class ReceiptEngine:
    def __init__(self):
        self.scope = "group:harbor"
        self.task = {"input":{"task_id":"leader","scope_id":self.scope,"assigned_agent":"coordinator",
                              "acceptance":["Return the notice."]}, "observations":[]}
        self.ref = {"artifact_id":"notice","version":2,"sha256":sha256(b"new notice").hexdigest()}
        self.state = {"tasks":{"leader":self.task},"root_task_id":"leader","events":[],"requests":{}}

    def _check_refs(self, refs, scope):
        assert refs == [self.ref] and scope == self.scope

    def _event(self, typ, task, scope, **kw):
        eid = "event-" + str(len(self.state["events"]))
        self.state["events"].append({"event_id":eid,"task_id":task,"scope_id":scope,"type":typ,"data":kw})
        return eid

    def _observation(self, task, ev, typ, status, payload, evidence):
        task["observations"].append(payload)

    def _finish(self, task, status, reason):
        task.update(status=status,summary=reason)

    def read(self, scope, ref):
        reqid = "req-" + str(len(self.state["requests"]))
        self.state["requests"][reqid] = {"type":"tool", "scope_id":scope, "task_id":"reader","status":"DONE",
            "request_id":reqid,"payload":{"tool_name":"files.read","arguments":{"artifact_ref":ref}},
            "result":{"ok":True,"request_id":reqid,"data":{"tool_name":"files.read","artifact_ref":ref,
                "sha256":ref["sha256"], "text":"new notice"}}}
        return self._event("tool_receipt","reader",scope,ok=True,request_id=reqid)

    def reply(self, ids, summary="The notice is attached."):
        return {"kind":"submit","payload":{"summary":summary,"evidence_event_ids":ids,"artifact_refs":[self.ref]}}


def test_metadata_repair_keeps_valid_ids_and_uses_only_exact_visible_bytes():
    e = ReceiptEngine()
    valid = e._event("human_reply","leader",e.scope)
    private = e.read("dm:reader",e.ref)
    read = e.read(e.scope,e.ref)
    reply = e.reply([valid,private,"missing"])
    original = deepcopy(reply["payload"])
    assert not reconcile(e,e.task,reply)
    assert reply["payload"] == {**original, "evidence_event_ids":[valid,read]}
    assert not reconcile(e,e.task,reply)
    assert sum(x["type"]=="submission_evidence_corrected" for x in e.state["events"]) == 1


def test_stale_bytes_and_private_reads_cannot_repair_and_never_redispatch_author():
    e = ReceiptEngine()
    e.read("dm:reader", e.ref)
    e.read(e.scope, {**e.ref, "version":1})
    reply = e.reply(["wrong"])
    assert reconcile(e,e.task,reply)
    assert e.task["observations"][-1]["code"] == "CORRECT_SUBMISSION_EVIDENCE"
    assert reconcile(e,e.task,{"kind":"delegate","payload":{"target_agent":"coder"}})
    assert e.task["status"] == "BLOCKED"


def test_visible_receipt_for_an_old_version_cannot_repair_a_submitted_new_version():
    e = ReceiptEngine()
    stale = e.read(e.scope, {**e.ref, "version":1})
    assert reconcile(e, e.task, e.reply(["invalid"]))
    assert reconcile(e, e.task, e.reply([stale]))
    assert e.task["status"] == "BLOCKED"


def test_bad_in_text_citation_needs_leader_to_correct_the_note_even_with_exact_receipt():
    e = ReceiptEngine()
    read = e.read(e.scope,e.ref)
    reply = e.reply(["wrong"],"The file was read at wrong.")
    assert reconcile(e,e.task,reply)
    assert e.task["observations"][-1]["candidate"]["artifact_refs"] == [e.ref]
    fixed = e.reply([read],f"The file was read at {read}.")
    assert not reconcile(e,e.task,fixed)
    assert "submission_evidence_repair" not in e.task


def test_only_registered_author_can_repair_and_sibling_inputs_are_not_export_receipts():
    e = ReceiptEngine()
    sibling = e.read(e.scope, e.ref)
    child = {"input":dict(e.task["input"], task_id="notice-editor", parent_task_id="leader", task_kind="work"),
             "observations":[{"evidence_event_ids":[sibling]}], "work_order":{"capability":"author"}}
    e.state["tasks"]["notice-editor"] = child
    assert not reconcile(e,child,e.reply(["evt-909090"]))
    e.task["children"] = ["notice-editor"]
    assert reconcile(e,child,e.reply(["evt-909090"]))
    assert sibling not in child["submission_evidence_repair"]["eligible_ids"]
    assert reconcile(e,child,e.reply([sibling]))
    assert child["status"] == "BLOCKED"


def test_unavailable_receipt_in_cover_note_alone_requires_a_note_correction():
    e = ReceiptEngine()
    read = e.read(e.scope,e.ref)
    assert reconcile(e,e.task,e.reply([read],"This follows the ruling in evt-937501."))
    assert e.task["observations"][-1]["code"] == "CORRECT_SUBMISSION_EVIDENCE"
    assert not reconcile(e,e.task,e.reply([read],"The unchanged notice is attached."))
