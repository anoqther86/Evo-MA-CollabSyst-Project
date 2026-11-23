"""Exercise a premature clearance via the normal model-backed group entry and real file gateway."""
from evo_ma.config import Settings
from evo_ma.integration import engine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.providers import MockModelClient


def test_leader_clarifies_a_contested_review_and_retains_the_reservation(tmp_path,monkeypatch):
    delegate = {"kind":"delegate","payload":{"target_agent":"reviewer","goal":"Check the count in permit.md.",
        "input_refs":["ref1"],"acceptance":["Two red labels are required."],"reason":"Confirm the required count."}}
    offer = {"kind":"submit","payload":{"result_type":"answer","summary":"Forward the inspected permit.",
        "artifact_refs":["ref1"],"evidence_event_ids":[]}}
    def vote(verdict, reason):
        return {"ref1":{"verdict":verdict,"excerpt":"two red labels","reason":reason}}
    client = MockModelClient([delegate, vote("changes_requested","Add a bold heading."),
        offer, {"action":"clarify","reason":"Is the bold heading required, or does the current label count satisfy the request?"},
        vote("pass_with_notes","The required two red labels are present. A bold heading is an optional visual improvement."),
        offer, {"verdict":"complete","reason":"The exact permit has the requested count."}])
    monkeypatch.setattr(engine,"TrustedModelClient",lambda *args:client)
    sessions = Sessions(tmp_path,engine.TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("permits"),"live",source_mode="local_only")
    result = sessions.post("permits","Independently review permit.md and forward the unchanged original.",
        run_id="advisory-clearance",options={"materials":{"permit.md":"Use two red labels."}})
    state = sessions.engine.snapshot("advisory-clearance")
    assert result["status"] == "DONE", [(t["status"],t.get("error")) for t in result["tasks"]]
    root = state["tasks"][state["root_task_id"]]
    assert [row["action"] for row in root["delivery_rulings"]] == ["clarify"]
    row, = root["accepted_review_record"]
    assert row["read_event"] and row["verdict"] == "pass" and "optional" in row["reservation"]
    reports = [e for e in state["events"] if e["type"] == "artifact_review_recorded"]
    assert [e["data"]["items"][0]["verdict"] for e in reports] == ["changes_requested","pass"]


def test_controller_reads_original_and_waits_for_a_fresh_opinion(tmp_path,monkeypatch):
    goal = "Independently review the permit.md file before release and forward the unchanged file."
    def vote(excerpt):
        return {"ref1":{"verdict":"pass","reason":"The label count matches the requirement.","excerpt":excerpt}}
    model=MockModelClient([
        {"kind":"delegate","payload":{"target_agent":"reviewer","goal":"Check the label count in permit.md.",
         "input_refs":["ref1"],"acceptance":["Check for two red labels."],"reason":"Requested independent review."}},
        vote("three blue labels"), vote("two red labels"),
        {"kind":"submit","payload":{"result_type":"answer","summary":"The approved original permit is attached unchanged.",
         "artifact_refs":["ref1"],"evidence_event_ids":[]}},
        {"verdict":"complete","reason":"The reviewed file is included."}])
    monkeypatch.setattr(engine,"TrustedModelClient",lambda *args:model)
    sessions=Sessions(tmp_path,engine.TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("labels"),"live",source_mode="local_only")
    result=sessions.post("labels",goal,run_id="label-release",options={"materials":{"permit.md":"Use two red labels."}})
    state=sessions.engine.snapshot("label-release")
    assert result["status"] == "DONE"
    events=state["events"]
    inspected,= [e for e in events if e["type"]=="artifact_review_recorded"]
    assert {e["data"]["implementation"] for e in events if e["type"] == "role_step"
            and e["task_id"] == inspected["task_id"]} == {"TeamReviewer"}
    row,=inspected["data"]["items"]
    assert row["verdict"]=="pass" and row["read_event"]
    read=next(e for e in events if e["event_id"]==row["read_event"])
    assert read["seq"] < inspected["seq"]
    assert row["ref"] == state["tasks"][inspected["task_id"]]["input"]["inputs"][0]


def test_document_review_reads_both_targets_and_scoped_instructions_before_its_first_model_call(tmp_path):
    from evo_ma.contracts import AgentContext, AgentServices, BoundToolRequest, Observation, TaskInput
    from evo_ma.integration.gateway import PhaseToolGateway
    from evo_ma.integration.team import TeamReviewer

    gateway = PhaseToolGateway(tmp_path)
    writer = TaskInput(run_id="transfer",task_id="writer",scope_id="group:transfer",
                       assigned_agent="coder",goal="Prepare repair labels and a packing slip.")
    seq = 0
    def tool(task, name, args):
        nonlocal seq
        seq += 1
        receipt = gateway.execute(BoundToolRequest(request_id=f"request-{seq}",run_id=task.run_id,
            task_id=task.task_id,caller=task.assigned_agent,scope_id=task.scope_id,tool_name=name,arguments=args))
        assert receipt.ok, receipt.error
        return receipt

    docs = {"purchase.md":"Dispatch using the blue crate.", "slip.md":"Dispatch using the blue crate. Keep upright.",
            "label.md":"Dispatch using the red crate."}
    gateway.bind_task(writer)
    for name, text in docs.items():
        tool(writer,"files.write",{"path":name,"content":text})
    refs = tool(writer,"artifacts.export",{"paths":list(docs)}).artifact_refs
    task = writer.model_copy(update={"task_id":"quality","assigned_agent":"reviewer","inputs":refs,
                                     "goal":"Check slip and label against the purchase instruction."})
    reviewer = TeamReviewer(source_mode="local_only",quote_preflight=True)
    context = AgentContext(phase="work",scenario={"instructions":"Check purchased supplies.",
        "source_mode":"local_only","review_support_refs":[refs[0].artifact_id],
        "review_target_refs":[r.artifact_id for r in refs[1:]],
        "input_filenames":{r.artifact_id:n for r,n in zip(refs,docs)}})
    votes = {"ref1":{"verdict":"reference","excerpt":"","reason":"Purchase instruction."},
             "ref2":{"verdict":"pass","excerpt":"the blue crate","reason":"Matches the instruction."},
             "ref3":{"verdict":"changes_requested","excerpt":"the red crate","reason":"Replace red with blue."}}
    model = MockModelClient([votes])
    services = AgentServices(model=model,tool_catalog=["files.read"])
    gateway.bind_task(task)
    for ref in refs:
        reply = reviewer.step(task,context,services)
        assert reply.kind == "tool" and reply.payload.arguments["artifact_ref"] == ref.model_dump()
        assert model.calls == 0
        result = tool(task,"files.read",reply.payload.arguments)
        context.resume_state = reply.resume_state
        context.observations.append(Observation(type="tool",status="success",request_id=result.request_id,
            evidence_event_ids=[f"event-{seq}"],payload=result.model_dump(mode="json")))
    reply = reviewer.step(task,context,services)
    assert model.calls == 1 and reply.resume_state["file_verdicts"] == votes
    assert reply.payload.artifact_refs == refs[1:]
    assert "Replace red with blue" in reply.payload.summary and len(reply.payload.evidence_event_ids) == 3

    # If a later review is given only a reference document, return a specific unfilled prerequisite.
    source_only = task.model_copy(update={"inputs":[refs[0]]})
    source_services = AgentServices(model=MockModelClient([{"ref1":votes["ref1"]}]),tool_catalog=["files.read"])
    reply = reviewer.step(source_only,context,source_services)
    assert reply.kind == "fail" and reply.payload.error_code == "DEPENDENCY_FAILED"
    assert "purchase.md" in reply.payload.message and "actual commissioned drafts" in reply.payload.message


    from evo_ma.contracts import Message
    # A real requester clarification used to convert a valid document answer into an invalid formal blocked verdict.
    context.messages = [Message(message_id="request-change",scope_id=task.scope_id,sender="human",
                                content="Check that the dispatch slip also says to keep the crate upright.")]
    scoped = {"disposition":"compatible", "rationale":"This requirement applies to the slip.",
              "effect":"The slip explicitly specifies upright handling, which matches the request."}
    current_votes = {**votes,"human_decisions":{"h1":scoped}}
    model = MockModelClient([votes,current_votes])
    reply = reviewer.step(task,context,AgentServices(model=model,tool_catalog=["files.read"]))
    assert model.calls == 2 and reply.kind == "submit" and reply.payload.result_type == "answer"
    assert reply.resume_state["human_decisions"] == [{"message_id":"request-change",**scoped}]
    assert reply.resume_state["file_verdicts"] == votes

    # A resumed review can explicitly commission an independent judgment on an earlier source as well.
    both = context.model_copy(deep=True)
    both.scenario["review_target_refs"].append(refs[0].artifact_id)
    assessed = {**current_votes,"ref1":{"verdict":"pass","excerpt":"the blue crate",
                                       "reason":"The source specifies which crate to use."}}
    model = MockModelClient([current_votes,assessed])
    reply = reviewer.step(task,both,AgentServices(model=model,tool_catalog=["files.read"]))
    assert model.calls == 2 and reply.kind == "submit" and reply.payload.artifact_refs == refs

    # An incompatible instruction asks for a decision rather than releasing or inventing a formal rejection.
    conflict = {**scoped,"disposition":"needs_clarification","effect":"Should the crate label or the purchase instruction control?"}
    reply = reviewer.step(task,context,AgentServices(model=MockModelClient([
        {**votes,"human_decisions":{"h1":conflict}}]),tool_catalog=["files.read"]))
    assert reply.kind == "ask_human" and reply.payload.question == conflict["effect"]
    assert reply.resume_state["requirements_state"]["pending_clarification_ids"] == ["request-change"]

    # An unapplied human message cannot be silently reconciled as an accepted change.
    invalid = {**votes,"human_decisions":{"h1":{**scoped,"disposition":"applied"}}}
    reply = reviewer.step(task,context,AgentServices(model=MockModelClient([invalid,invalid]),tool_catalog=["files.read"]))
    assert reply.kind == "fail" and reply.payload.error_code == "INVALID_REPLY"
