"""Actual dispatcher, file gateway and stage verdicts on unnamed commissioned products."""
import pytest
from evo_ma.config import Settings
from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.contracts.models import SubmitPayload
from evo_ma.integration.delivery_check import check_delivery
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from evo_ma.providers import MockModelClient


@pytest.mark.parametrize("filename", ["routing-note.txt", "finished-draft.txt"])
def test_leader_submits_own_named_file_directly_to_independent_reader(tmp_path, filename):
    engine = TeamEngine(Settings(tmp_path))
    engine.create(run_id="transfer", scenario=build_scenario("trail-transfer"), mode="offline", prior_artifacts=[],
        messages=[], goal="Give visitors an entrance note.", options={"source_mode":"local_only",
        "materials":{"closure.md":"Use the east entrance."}})
    runtime = engine._for_run("transfer")
    runtime.state = engine.snapshot("transfer")
    runtime.mode = "real"
    runtime._active_tools = runtime.tools
    runtime._active_sandbox = runtime.sandbox
    root = runtime.state["tasks"][runtime.state["root_task_id"]]
    send(runtime, root, "plan", items=[
        {"local_key":"produce","proposed_agent":"coordinator","goal":"Write routing-note.txt using closure.md.",
         "acceptance":["Deliver routing-note.txt."],"input_refs":root["input"]["inputs"],"depends_on":[]},
        {"local_key":"verify","proposed_agent":"reviewer","goal":"Inspect the final notice and confirm the entrance.",
         "acceptance":[],"input_refs":[],"depends_on":[{"local_key":"produce"}]}],
         updates=[],wait_for=[{"local_key":"verify"}])
    writer, reader = [runtime.state["tasks"][key] for key in root["children"]]
    for member in (writer, reader):
        send(runtime, member, "accept", reason="Within role.")
    basis, = writer["input"]["inputs"]
    body = "Visitors should enter through the east entrance."
    tool(runtime, writer, "files.write", path=filename, content=body)
    original, = tool(runtime, writer, "artifacts.export", paths=[filename])["artifact_refs"]
    submit = SubmitPayload(result_type="answer", summary=f"Submitted {filename}.",
                           artifact_refs=[original], evidence_event_ids=["evt-909090"])
    send(runtime, writer, "submit", **submit.model_dump(mode="json"))
    assert writer["status"] == "DONE" and not writer["children"]
    repair, = [e for e in runtime.state["events"] if e["type"] == "submission_evidence_corrected"]
    assert repair["task_id"] == writer["input"]["task_id"] and repair["data"]["artifact_refs"] == [original]
    assert any(e["type"] == "tool_receipt" and e["task_id"] == writer["input"]["task_id"]
               and e["event_id"] in repair["data"]["corrected_ids"] for e in runtime.state["events"])
    submitted, = writer["accepted_writer_products"]
    assert submitted["sha256"] == original["sha256"] and writer["artifact_refs"] == [submitted]
    assert runtime.tools.inspect(original, writer["input"]["scope_id"]) == {filename: body}
    if filename != "routing-note.txt":
        assert submitted != original
        assert any(e["type"] == "authored_filename_corrected" and e["data"]["original"] == original
                   and e["data"]["presented"] == submitted for e in runtime.state["events"])
    runtime._reconcile()
    assert reader["exact_review_targets"] == [submitted] and reader["review_support_refs"] == [basis]
    read = tool(runtime, reader, "files.read", artifact_ref=submitted)["data"]
    assert read["path"] == "routing-note.txt" and read["text"] == body
    from evo_ma.integration.review_ledger import pending_file_reviews
    gaps = pending_file_reviews(runtime.state, root, {"artifact_refs":[submitted]})
    assert gaps[0]["status"] == "reread" and gaps[0]["ref"] == submitted


def send(runtime, task, kind, **payload):
    runtime._apply(task, {"kind":kind, "payload":payload, "resume_state":{}})


def tool(runtime, task, name, **args):
    send(runtime, task, "tool", tool_name=name, arguments=args)
    runtime._process_tool(runtime.state["requests"][task["pending_request_id"]])
    result = task["observations"][-1]["payload"]
    assert result["ok"]
    return result


def test_source_only_submission_returns_to_editor_and_review_receives_body_and_basis(tmp_path):
    engine = TeamEngine(Settings(tmp_path))
    engine.create(run_id="fieldday", scenario=build_scenario("trails"), mode="offline", prior_artifacts=[],
        messages=[], goal="Prepare material for walkers and station staff.",
        options={"source_mode":"local_only","materials":{"route.md":"Use the east gate."}})
    runtime = engine._for_run("fieldday")
    runtime.state = engine.snapshot("fieldday")
    runtime.mode = "real"  # exercise production policy with local, scripted decisions
    runtime._active_tools = runtime.tools
    runtime._active_sandbox = runtime.sandbox
    runtime._active_sandbox.mode = "real"
    state = runtime.state
    root = state["tasks"][state["root_task_id"]]
    criterion = "Draft an arrival guide and a staff reminder using the route information."
    send(runtime,root,"plan",items=[
        {"local_key":"author","proposed_agent":"coder","goal":criterion,
         "acceptance":["Deliver: arrival guide","Deliver: staff reminder"],
         "input_refs":root["input"]["inputs"],"depends_on":[]},
        {"local_key":"check","proposed_agent":"reviewer","goal":"Verify both published instructions.",
         "acceptance":[],"input_refs":[],"depends_on":[{"local_key":"author"}]}],
        updates=[],wait_for=[{"local_key":"check"}])
    writer, reviewer = [state["tasks"][k] for k in root["children"]]
    for worker in (writer,reviewer):
        send(runtime,worker,"accept",reason="Within role.")
    basis, = writer["input"]["inputs"]
    summary = "I prepared both documents."
    def submit(refs):
        payload = SubmitPayload(result_type="answer",summary=summary,artifact_refs=refs,evidence_event_ids=[])
        send(runtime, writer, "submit", **payload.model_dump(mode="json"))
    submit([basis])
    assert writer["status"] == "READY" and reviewer["status"] == "WAITING_DEPENDENCY"
    assert writer["observations"][-1]["payload"]["code"] == "MISSING_DELIVERY"
    tool(runtime,writer,"files.write",path="guide.md",content="Walkers enter through the east gate.")
    first = tool(runtime,writer,"artifacts.export",paths=["guide.md"])["artifact_refs"]
    submit(first)
    def assess(decision):
        gate, = (state["tasks"][tid] for tid in writer["wait_for"])
        assert gate["input"]["assigned_agent"] == "coordinator"
        check = gate["observations"][-1]["payload"]
        assert check["writer_stage"]
        runtime._active_sandbox.model = MockModelClient([decision])
        runtime._graph_step({"task_id":gate["input"]["task_id"]})
        assert any(e["type"] == "role_step" and e["task_id"] == gate["input"]["task_id"]
                   and e["data"].get("implementation") == "ModelCoordinator" for e in state["events"])
    assess({"verdict":"complete","reason":"The guide is ready.","items":[
        {"requested_item":"arrival guide","location":"guide.md","excerpt":"Walkers enter through the east gate."}]})
    assert "staff reminder" in writer["observations"][-1]["payload"]["message"]
    tool(runtime,writer,"files.write",path="staff.txt",content="Staff should greet walkers at the east gate.")
    final = first + tool(runtime,writer,"artifacts.export",paths=["staff.txt"])["artifact_refs"]
    submit(final)
    assess({"verdict":"complete","reason":"Both requested bodies exist.","items":[
        {"requested_item":"arrival guide","location":"guide.md","excerpt":"Walkers enter through the east gate."},
        {"requested_item":"staff reminder","location":"staff.txt","excerpt":"Staff should greet walkers at the east gate."}]})
    assert writer["accepted_writer_products"] == final and writer["status"] == "DONE"
    runtime._reconcile()
    assert reviewer["input"]["inputs"] == [*final,basis]
    assert reviewer["exact_review_targets"] == final and reviewer["review_support_refs"] == [basis]
    assert runtime._context(reviewer).scenario["review_support_refs"] == [basis["artifact_id"]]
    for ref in (basis,*final):
        assert tool(runtime,reviewer,"files.read",artifact_ref=ref)["data"]["artifact_ref"] == ref


def test_inline_complete_result_and_claimed_missing_attachment_are_distinguished():
    task = TaskInput(run_id="ride", task_id="editor", scope_id="group:trails", assigned_agent="coder",
                     goal="Write a short bus stop notice in chat.")
    def check(text, location):
        check = {"candidate":{"result_type":"answer","summary":text,"artifact_refs":[],"evidence_event_ids":[]},
                 "files":[],"outcomes":[],"writer_stage":True,"allow_inline":True,"requester_decisions":[]}
        finding = {"verdict":"complete","reason":"Stop instructions supplied.","items":[
            {"requested_item":"bus stop notice","location":location,"excerpt":"Board at the east gate."}]}
        return check_delivery(task, AgentContext(), AgentServices(model=MockModelClient([finding])), check)
    accepted = check("Board at the east gate.", "inline")
    assert accepted.kind == "submit" and accepted.resume_state["writer_product_paths"] == ["inline"]
    assert check("The bus stop notice is written.", "inline").kind == "fail"
    assert check("The bus stop notice is written.", "old.pdf").kind == "fail"


def check_file_return(criterion, *, row_overrides=None, attach=True, body=True, extra_items=()):
    ref = {"artifact_id":"file-guide", "version":2, "sha256":"a"*64, "media_type":"text/plain"}
    task = TaskInput(run_id="transfer", task_id="gate", scope_id="group:walkers", assigned_agent="coordinator",
        goal="Write a route notice.", acceptance=["Deliver: route notice", criterion])
    row = {"producer_task":"author", "ref":ref["artifact_id"], "version":2, "sha256":ref["sha256"],
           "name":"guide.txt", "length":25, "opening_excerpt":"Take the east footbridge.", **(row_overrides or {})}
    packet = {"candidate":{"result_type":"answer", "summary":"Export completed.",
                           "artifact_refs":[ref] if attach else [], "evidence_event_ids":[]},
              "writer_stage":True, "writer_task_id":"author", "requester_decisions":[], "files":[row], "outcomes":[]}
    items = [{"requested_item":"route notice", "location":"guide.txt", "excerpt":row["opening_excerpt"]}] if body else []
    client = MockModelClient([{"verdict":"complete", "reason":"Checked.", "items":[*items, *extra_items]}])
    result = check_delivery(task, AgentContext(), AgentServices(model=client), packet)
    return result, client.calls


@pytest.mark.parametrize("instruction", [
    "Exports the file and returns its exact artifact reference",
    "Export guide.txt and submit its immutable reference.",
    "Exports the file and returns its exact artifact reference (artifact_id, version, sha256, media_type)",
    "Attach the .txt file, then return its exact artifact reference",
])
def test_file_handoff_uses_the_return_receipt_even_if_judge_tries_to_quote_it(instruction):
    item = {"requested_item":instruction, "location":"tool receipt", "excerpt":"export complete"}
    result, _ = check_file_return(instruction, extra_items=[item])
    assert result.kind == "submit" and result.resume_state["writer_product_paths"] == ["guide.txt"]


@pytest.mark.parametrize("changes", [
    {"attach":False}, {"row_overrides":{"version":1}}, {"row_overrides":{"sha256":"b"*64}},
    {"row_overrides":{"producer_task":"source"}}, {"row_overrides":{"name":"wrong.txt"}},
])
def test_file_handoff_requires_own_returned_file_same_name_version_and_digest(changes):
    result, calls = check_file_return("Export guide.txt and return its exact reference.", **changes)
    assert result.kind == "fail" and calls == 0 and "artifact_refs" in result.payload.message


def test_handoff_proof_cannot_replace_a_body_or_cover_a_mixed_content_criterion():
    process = "Return the exact artifact reference"
    invalid = {"requested_item":process, "location":"tool receipt", "excerpt":"export complete"}
    result, _ = check_file_return(process, body=False, extra_items=[invalid])
    assert result.kind == "fail" and "body" in result.payload.message
    mixed = "Export the file and explain the alternatives"
    result, _ = check_file_return(mixed, extra_items=[dict(invalid, requested_item=mixed)])
    assert result.kind == "fail" and mixed in result.payload.message
