from copy import deepcopy
import hashlib
import json
import pytest

from evo_ma.contracts import AgentContext, AgentServices, ArtifactRef, Message, Observation, TaskInput
from evo_ma.integration.coder import TeamCoder
from evo_ma.integration.material_assessment import assessment_order, dependency_findings
from evo_ma.integration.review_ledger import review_rows
from evo_ma.integration.team import TeamResearcher, TeamReviewer
from evo_ma.providers import MockModelClient


SOURCE = "Dock B lost power for six minutes. No cause has been confirmed."
GOAL = "Review the incident records and recommend restoration precautions before the operations lead chooses a plan."
CRITERIA = ["Identify the operational impact.", "Recommend controls and identify uncertainty."]


def sample():
    ref = ArtifactRef(artifact_id="log",version=4,media_type="text/plain",sha256=hashlib.sha256(SOURCE.encode()).hexdigest())
    inp = TaskInput(run_id="audit",task_id="examine",scope_id="group:harbor",task_kind="work",
                    assigned_agent="reviewer",goal=GOAL,acceptance=CRITERIA,inputs=[ref])
    read = Observation(type="tool",status="success",request_id="read-log",evidence_event_ids=["evt-read-log"],
        payload={"request_id":"read-log","ok":True,"data":{"tool_name":"files.read","artifact_ref":ref.model_dump(),
                 "text":SOURCE,"sha256":ref.sha256}})
    context = AgentContext(scenario={"actor_id":"operations_examiner","instructions":"Interpret the incident logs.",
                            "material_assessment":True, "input_filenames":{"log":"incident.txt"}},observations=[read])
    findings = [
        {"criterion":1,"source":"ref1","excerpt":"lost power for six minutes","severity":"high","status":"supported",
         "finding":"Service was interrupted for six minutes.","next_action":"Prioritize dock B continuity."},
        {"criterion":2,"source":"ref1","excerpt":"No cause has been confirmed","severity":"medium","status":"limited",
         "finding":"The cause and repair plan remain unknown.","next_action":"Check the breaker log before selecting a repair."}]
    return inp,context,findings


def task_graph(task):
    owner = {"input":task.model_dump(), "dependencies":[]}
    consumer={"input":{"task_id":"decide","assigned_agent":"coder","scope_id":task.scope_id},
              "dependencies":[task.task_id]}
    return {"tasks":{task.task_id:owner,"decide":consumer}},owner,consumer


@pytest.mark.parametrize(("member","factory"),[("reviewer",TeamReviewer),("researcher",TeamResearcher),("coder",TeamCoder)])
def test_actor_returns_anchored_actionable_advice_without_signing_off_any_file(member,factory):
    task, context, findings = sample()
    task.assigned_agent = member
    class Model(MockModelClient):
        def generate_json(self, messages,schema,budget):
            assert schema["title"] == "TeamMaterialAssessment"
            packet = json.loads(messages[1]["content"])
            assert packet["teacher"]["actor_id"] == "operations_examiner"
            assert packet["files"][0]["text"] == SOURCE
            return super().generate_json(messages,schema,budget)
    agent, model = factory(), Model([{"findings":findings}])
    services=AgentServices(model=model,tool_catalog=["files.read"])
    empty=context.model_copy(update={"observations":[]})
    requested=agent.step(task,empty,services)
    assert requested.kind=="tool" and requested.payload.arguments["artifact_ref"] == task.inputs[0].model_dump() and not model.calls
    reply=agent.step(task,context,services)
    assert reply.kind=="submit" and reply.payload.result_type=="answer" and reply.payload.verdict is None
    assert reply.payload.artifact_refs==task.inputs and reply.payload.evidence_event_ids==["evt-read-log"]
    assert "breaker log" in reply.payload.summary and "limited" in reply.payload.summary and "incident.txt v4" in reply.payload.summary
    assert "file_verdicts" not in reply.resume_state
    state, owner, consumer=task_graph(task)
    owner.update(assessment_assignment=True,status="DONE",summary=reply.payload.summary,
                 artifact_refs=[ref.model_dump() for ref in task.inputs])
    assert review_rows(state,owner,{"summary":reply.payload.summary}) == []
    handoff,=dependency_findings(state,consumer)
    assert handoff.payload["summary"] == reply.payload.summary and handoff.payload["artifact_refs"] == owner["artifact_refs"]
    consumer["input"]["scope_id"]="group:elsewhere"
    assert not list(dependency_findings(state,consumer))


def test_unbound_or_incomplete_findings_need_repair_before_handoff():
    task,context,findings=sample()
    bad=deepcopy(findings)
    bad[0]["excerpt"]="Shutdown lasted an hour"
    bad[1]["criterion"]=1
    answer=TeamReviewer().step(task,context,AgentServices(model=MockModelClient([{"findings":bad},{"findings":bad}]),
                                                          tool_catalog=["files.read"]))
    assert answer.kind=="fail" and answer.payload.error_code=="INVALID_REPLY"


def test_preparatory_findings_with_a_downstream_writer_do_not_require_a_draft_verdict():
    task, _, _ = sample()
    state, owner, consumer = task_graph(task)
    owner["input"].update(goal="Assess the evidence quality in the survey brief. Return your findings "
                               "directly to the producer of the final presentation.", acceptance=[])
    assert assessment_order(state, owner)
    consumer["dependencies"] = []
    assert not assessment_order(state, owner)
    consumer["dependencies"] = [task.task_id]
    owner["input"]["goal"] = "Review the final presentation against the survey brief. Return your findings."
    assert not assessment_order(state, owner)


@pytest.mark.parametrize("role", ["reviewer", "researcher", "coder"])
def test_bound_materials_advice_can_give_a_feasibility_verdict_before_the_archive_plan_is_written(role):
    task, _, _ = sample()
    state, advisor, consumer = task_graph(task)
    advisor["input"].update(assigned_agent=role,
        goal="Assess the attached incident records. Return your findings in your reply to the archive planner.",
        acceptance=["Give a feasibility verdict for the migration window.",
                    "Intended use of final plan: The manager must approve the plan before release."])
    consumer["input"]["assigned_agent"]="coordinator"
    assert assessment_order(state, advisor)
    advisor["input"]["acceptance"].append("Give a per-file verdict on the completed plan.")
    assert not assessment_order(state, advisor)


def test_indexed_excerpt_and_unresolved_advice_are_tied_to_actual_reads():
    task, context, findings = sample()
    context.scenario["assessment_consumers"] = [{"actor":"duty officer","assignment":"Plan the response."}]
    for row in findings:
        row["excerpt"] = "ref1.p1"
    services = AgentServices(model=MockModelClient([{"findings":findings}]), tool_catalog=["files.read"])
    result = TeamReviewer().step(task,context,services)
    assert result.kind == "submit" and "Dock B lost power" in result.payload.summary
    assert "unresolved_advice" not in result.resume_state
    findings[0]["excerpt"] = "ref2.p1"
    services = AgentServices(model=MockModelClient([{"findings":findings}]*2), tool_catalog=["files.read"])
    result = TeamReviewer().step(task,context,services)
    assert result.kind == "submit" and result.payload.verdict is None
    assert result.resume_state["unresolved_advice"] == CRITERIA
    assert "file_verdicts" not in result.resume_state and "Incomplete advisory" in result.payload.summary
    state, owner, consumer = task_graph(task)
    owner.update(assessment_assignment=True,status="DONE",summary=result.payload.summary,
                 artifact_refs=[r.model_dump() for r in task.inputs],resume_state=result.resume_state)
    receipt, = dependency_findings(state,consumer)
    assert receipt.payload["clearance"] is False and receipt.payload["unresolved_advice"] == CRITERIA


def test_earlier_advice_is_distinct_from_a_missing_commissioned_draft():
    task,context,_=sample()
    state,owner,consumer=task_graph(task)
    assert assessment_order(state,owner)
    consumer["dependencies"]=[]
    assert not assessment_order(state,owner)

    owner["work_order"]={"capability":"assess","extra_tools":[]}
    assert assessment_order(state,owner)
    owner["input"]["goal"]="Review the final article before publication and recommend corrections using the incident records."
    assert not assessment_order(state,owner)
    task.goal=owner["input"]["goal"]
    context.scenario.pop("material_assessment")
    only_reference={"ref1":{"verdict":"reference","excerpt":"","reason":"Incident records; the commissioned article is missing."}}
    reply=TeamReviewer().step(task,context,AgentServices(model=MockModelClient([only_reference]),tool_catalog=["files.read"]))
    assert reply.kind=="fail" and "actual commissioned drafts" in reply.payload.message


def test_assessor_receives_group_objective_as_context_and_scoped_answer_as_instruction():
    from evo_ma.agents.requirements import human_requirement_control
    from evo_ma.integration.group_updates import project_work_order_messages

    task, context, findings = sample()
    def msg(key, text):
        return Message(message_id=key, scope_id=task.scope_id, sender="human", content=text)
    messages = [msg("brief", "Reopen both docks and prepare a public notice."),
                msg("answer-1", "Should the customer design the repair? — Assess what is known now."),
                msg("answer-2", "Will the duty manager decide? — Route work through the duty manager.")]
    def ticket(key, owner, answer):
        return {"type":"human","scope_id":task.scope_id,"task_id":owner, "answer":{"reply_id":key,"answer":answer}}
    answer = "Assess what is known now."
    state = {"root_task_id":"lead", "scenario":{"scope_id":task.scope_id},
             "messages":[m.model_dump() for m in messages],
             "requests":{"one":ticket("answer-1",task.task_id,answer),
                         "two":ticket("answer-2","planning","Route work through the duty manager.")}}
    context.messages = project_work_order_messages(state,task,messages)
    context.observations.append(Observation(type="human", status="success", request_id="one",
        payload={"answer":answer, "message_id":"answer-1"}, evidence_event_ids=["actual-answer"]))
    downstream_use = "Intended use of response plan: The duty officer reviews the completed restoration plan."
    task.acceptance = [*task.acceptance,answer,downstream_use]
    assert [r["content"] for r in human_requirement_control(task,context)["requests"]] == [answer]
    class Inspect(MockModelClient):
        def generate_json(self, messages, schema, budget):
            packet = json.loads(messages[1]["content"])
            assert set(packet["numbered_criteria"].values()) == set(CRITERIA)
            assert packet["downstream_use"] == [downstream_use]
            assert packet["human_requests"]["h1"]["instruction"] == answer
            assert len(packet["group_context"]) == 2 and "customer design" not in str(packet)
            return super().generate_json(messages,schema,budget)
    resolution = {"disposition":"compatible","rationale":"An intermediate assessment is possible.",
                  "effect":"State verified risks now and reserve design-dependent checks for the next member."}
    result = TeamReviewer().step(task,context,AgentServices(model=Inspect([
        {"findings":findings,"human_decisions":{"h1":resolution}}]),tool_catalog=["files.read"]))
    assert result.kind == "submit" and "limited" in result.payload.summary


def test_only_answered_conflict_is_reopened_and_ambiguity_can_prompt_again():
    from evo_ma.integration.group_updates import bind_clarification, reopen_answered_conflicts

    task,context,findings = sample()
    questions = {"route":"Should we use dock A or dock B?", "date":"Is the public date Tuesday or Friday?"}
    context.messages = [Message(message_id=k,scope_id=task.scope_id,sender="human",content=v)
                        for k,v in questions.items()]
    ask = {f"h{i}":{"disposition":"needs_clarification","rationale":"Two incompatible options.",
                         "effect":text} for i,text in enumerate(questions.values(),1)}
    reviewer = TeamReviewer()
    first = reviewer.step(task,context,AgentServices(model=MockModelClient([{"findings":findings,
                   "human_decisions":ask}]),tool_catalog=["files.read"]))
    assert first.kind=="ask_human"
    record = {"resume_state":first.resume_state}
    ticket = {"scope_id":task.scope_id,"payload":{"question_type":"clarification","question":questions["route"]}}
    bind_clarification(record,ticket,[m.model_dump() for m in context.messages])
    assert ticket["clarification_message_ids"]==["route"]
    assert not reopen_answered_conflicts(record,{"type":"human","scope_id":task.scope_id})  # Unrelated ticket
    assert reopen_answered_conflicts(record,ticket)==["route"]
    context.resume_state = record["resume_state"]
    followup = reviewer.step(task,context,AgentServices(model=MockModelClient([]),tool_catalog=["files.read"]))
    assert followup.kind=="ask_human" and followup.payload.question == questions["date"]


def test_dispatcher_binds_actual_question_and_persists_answer_before_next_step(tmp_path):
    from evo_ma.agents.requirements import human_requirement_control
    from evo_ma.config import Settings
    from evo_ma.integration.engine import TeamEngine
    from evo_ma.integration.scenarios import build_scenario
    from evo_ma.integration.session import Sessions

    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(build_scenario("harbor"), "offline")
    ask = {"kind":"ask_human","payload":{"question_type":"clarification","question":"Which dock is open?","options":[]}}
    waiting = sessions.post("harbor","Report the available landing dock.",run_id="shift",options={
        "scripts":{"coordinator":[ask]}, "learn_memory":False})
    runtime = sessions.engine._for_run("shift")
    runtime.state = sessions.engine.snapshot("shift")
    root = runtime.state["tasks"][runtime.state["root_task_id"]]
    inp = TaskInput.model_validate(root["input"])
    original = human_requirement_control(inp,runtime._context(root))["requests"][0]["message_id"]
    root["resume_state"]["requirements_state"] = {"pending_clarification_ids":[original]}
    # Issue the clarification through the same admission and inbox used by the group CLI.
    first_id = waiting["pending_requests"][0]["request_id"]
    runtime.state["requests"][first_id]["status"] = "CANCELLED"
    runtime._ask(root,ask["payload"])
    ticket = root["pending_request_id"]
    assert runtime.state["requests"][ticket]["clarification_message_ids"] == [original]
    runtime._save()
    sessions.reply("harbor",ticket,answer="Dock B is open.")
    runtime._consume_inbox()
    ctx = runtime._context(root)
    control = human_requirement_control(TaskInput.model_validate(root["input"]),ctx)
    assert control["pending_clarification_ids"]==[]
    assert original in [r["message_id"] for r in control["requests"]]
    assert control["requests"][-1]["content"]=="Dock B is open."
    applied = next(o.payload for o in ctx.observations if o.payload.get("answer_to_question")==ticket)
    assert applied["answered_clarification_ids"]==[original]
