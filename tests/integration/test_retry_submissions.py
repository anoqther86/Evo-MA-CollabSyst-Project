import pytest

from evo_ma.config import Settings
from evo_ma.contracts import TaskInput
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.scenarios import build_scenario
from test_team_gateway import call
from evo_ma.integration.revision_work import _submitted_refs, repair_receipt
from evo_ma.integration.revision_work import select_working_drafts


def test_only_original_group_and_owner_receive_submitted_draft_for_recheck(tmp_path):
    engine = TeamEngine(Settings(tmp_path))
    scene = build_scenario("warehouse")
    scope, goal = scene["scope_id"], "Prepare a stock count."
    def start(run, *, group=scene, original_goal=goal, ancestry=()):
        opts = {"source_mode": "local_only", "retry_candidate_runs": list(ancestry)}
        engine.create(run_id=run, goal=original_goal, scenario=group, messages=[], prior_artifacts=[],
                      mode="offline", options=opts)
        runtime = engine._for_run(run)
        runtime.state = engine.snapshot(run)
        return runtime
    original = start("first")
    state = original.state
    task = original._new_task("coder", "Create stock.txt", scope, state["root_task_id"], [], [])
    inp = TaskInput.model_validate(task["input"])
    original.tools.bind_task(inp)
    assert call(original.tools, inp, "files.write", {"path":"stock.txt", "content":"23 units"}).ok
    ref = call(original.tools, inp, "artifacts.export", {"paths":["stock.txt"]}).artifact_refs[0].model_dump()
    key = f"{ref['artifact_id']}:{ref['version']}"
    state["artifacts"][key] = {"artifact_io":"gateway", "filename":"stock.txt", "ref":ref,
        "scopes":[scope], "owner_agent":"coder", "source_task_id":inp.task_id}
    task.update(artifact_refs=[ref], status="BLOCKED")
    state["status"] = state["tasks"][state["root_task_id"]]["status"] = "FAILED"
    engine.store.save(state)
    retry = start("second", ancestry=["first"])
    root = retry.state["tasks"][retry.state["root_task_id"]]
    assert root["input"]["inputs"] == [] and retry.state["imported_artifacts"] == []
    def assign(role, intent):
        return retry._new_task(role, intent, scope, root["input"]["task_id"], [], [])
    author = assign("coder", "Recheck stock.txt")
    assert author["input"]["inputs"] == [ref]
    assert assign("reviewer","Read stock.txt")["input"]["inputs"] == []
    assert assign("coder","Create a map")["input"]["inputs"] == []
    with pytest.raises(ValueError, match="exported for this assignment"):
        retry._submit(author, {"artifact_refs":[ref]})
    with pytest.raises(ValueError, match="original assignment"):
        start("different", original_goal="Write a poem", ancestry=["first"])
    with pytest.raises(ValueError, match="original assignment"):
        start("outsider", group=build_scenario("elsewhere"), ancestry=["first"])


def test_legacy_repair_receipt_recovers_only_the_bundle_actually_submitted():
    refs = [{"artifact_id":name, "sha256":name*64, "version":1, "media_type":"text/plain"}
            for name in ("a","b")]
    note = "Delivery names do not match."
    def export(files):
        return {"type":"tool", "status":"success", "payload":{"ok":True, "artifact_refs":files,
                "data":{"tool_name":"artifacts.export"}}}
    prior = {"messages":[{"sender":"human", "scope_id":"group:lab", "message_id":"edit-7"}]}
    order = {"input":{"task_id":"task-2","scope_id":"group:lab"},
             "observations":[export(refs), {"type":"error","payload":{"code":"MISSING_DELIVERY","message":note}},
                             export([refs[1]])],
             "rejected_delivery_receipts":[repair_receipt("task-2", refs, note, "edit-7")]}
    assert _submitted_refs(prior, order) == refs
    for tamper in ({"scope_id":"group:other"}, {"task_id":"task-3"}):
        assert not _submitted_refs(prior, {**order, "input":{**order["input"], **tamper}})
    assert not _submitted_refs(prior, {**order, "rejected_delivery_receipts":[]})
    assert not _submitted_refs(prior, {**order, "observations":[export(refs[::-1]), *order["observations"][1:]]})


def test_missing_product_replan_hands_verified_prior_materials_to_different_owner(tmp_path, monkeypatch):
    from test_requester_rework import returned_package
    products = [{"requested_item":"Shelf label","filename":"label.md","owner":"coder","sources":["guide.md"]},
                {"requested_item":"Visitor welcome","filename":"welcome.txt","owner":"coordinator","sources":["guide.md"]}]
    team, partial, _ = returned_package(tmp_path, monkeypatch, interim_products=products)
    instruction = "The visitor welcome is missing. Include the access day in the opening paragraph."
    receipt = team.review_delivery("catalogue",partial["run_id"],partial["delivery_id"],"reject",feedback=instruction)
    assert receipt["route"] == "replan"
    runtime = team.engine._for_run(receipt["followup_run_id"])
    runtime.state = state = team.engine.snapshot(receipt["followup_run_id"])
    root = state["tasks"][state["root_task_id"]]
    scope = root["input"]["scope_id"]
    files = {f["name"]: f["ref"] for f in state["missing_product_replan"]["files"]}
    assert set(files) == {"label.md","guide.md"} and files["guide.md"] in root["input"]["inputs"]
    assert instruction in root["input"]["acceptance"]
    assert [(p["owner"],p["filename"]) for p in root["customer_products"]] == [("coder","label.md"),("coordinator","welcome.txt")]
    consumer = runtime._new_task("coordinator", "Produce welcome.txt", scope, root["input"]["task_id"], [], [])
    assert consumer["input"]["inputs"] == [files["guide.md"]] and instruction in consumer["input"]["acceptance"]
    inp = TaskInput.model_validate(consumer["input"])
    runtime.tools.bind_task(inp)
    assert call(runtime.tools,inp,"files.read",{"artifact_ref":files["guide.md"]}).data["text"] == "Original catalogue guide."
    with pytest.raises(ValueError, match="exported for this assignment"):
        runtime._submit(consumer, {"artifact_refs":[files["guide.md"]]})
    unrelated = runtime._new_task("reviewer","Explain gallery hours",scope, root["input"]["task_id"], [], [])
    assert not unrelated["input"]["inputs"]


def test_prior_product_contract_yields_to_requester_scope_change_and_ambiguous_inputs_need_selection():
    from evo_ma.integration.replan_materials import bind_products, matched_inputs
    original = {"filename":"schedule.md","owner":"coder","sources":["guide.md"],"requested_item":"Public schedule"}
    def ref(digest):
        return {"artifact_id":digest,"version":1,"sha256":digest,"media_type":"text/plain"}
    packet = {"previous_products":[original], "feedback":"Remove schedule.md.", "prior_requirement_version":1,
              "files":[{"name":"guide.md","ref":ref("earlier")},{"name":"guide.md","ref":ref("later")}]}
    root = {}
    bind_products(root, packet, {"version":1,"changes":[]})
    assert "customer_products" not in root
    state = {"missing_product_replan":packet,"artifacts":{}}
    assert matched_inputs(state,"coder","Produce schedule.md",[],[]) == []


def test_large_prior_advice_remains_available_as_exact_readonly_input(tmp_path):
    from evo_ma.integration.replan_materials import attach_advice, matched_inputs
    engine = TeamEngine(Settings(tmp_path))
    scene = build_scenario("registry")
    scope = scene["scope_id"]
    engine.create(run_id="followup",goal="Complete the registry.",scenario=scene,messages=[],prior_artifacts=[],
                  mode="offline",options={})
    runtime = engine._for_run("followup")
    runtime.state = state = engine.snapshot("followup")
    root = state["tasks"][state["root_task_id"]]
    base = runtime._register_input(scope,"sources.txt","Registry sources","source")
    body = "Line of source-specific advice.\n" * 60 + "The final point still needs verification."
    finding = {"kind":"prior advisory findings","refs":[base],"source_run_id":"old","source_task_id":"expert",
               "assessor":"reviewer","reason":body}
    packet = {"previous_products":[],"files":[{"name":"sources.txt","ref":base}], "findings":[finding]}
    state["missing_product_replan"] = packet
    ref, = attach_advice(runtime,packet,scope)
    assert len(finding["reason"]) < 900 and finding["full_text"] == ref
    inputs = matched_inputs(state,"coder","Use sources.txt",[],[])
    assert inputs == [base,ref]
    assert matched_inputs(state,"coder","Prepare seating",[],[]) == []
    author = runtime._new_task("coder","Read the prior advice.",scope,root["input"]["task_id"],inputs,[])
    inp = TaskInput.model_validate(author["input"])
    runtime.tools.bind_task(inp)
    assert call(runtime.tools,inp,"files.read",{"artifact_ref":ref}).data["text"] == body
    with pytest.raises(ValueError,match="exported for this assignment"):
        runtime._submit(author,{"artifact_refs":[ref]})


def test_recovered_product_is_read_by_owner_reexported_and_freshly_reviewed(tmp_path, monkeypatch):
    from test_authored_handoff import send
    from test_requester_rework import returned_package
    from evo_ma.integration.customer_products import product_status
    from evo_ma.integration.replan_materials import bind_review_orders, prior_reference_read
    from evo_ma.integration.review_ledger import review_rows
    products = [{"requested_item":"Shelf label","filename":"label.md","owner":"coder","sources":["guide.md"]},
                {"requested_item":"Visitor welcome","filename":"welcome.txt","owner":"coordinator","sources":["label.md"]}]
    team, packet, _ = returned_package(tmp_path,monkeypatch,interim_products=products)
    receipt = team.review_delivery("catalogue",packet["run_id"],packet["delivery_id"],"reject",
                                   feedback="Supply the missing welcome and make sure both products agree.")
    runtime = team.engine._for_run(receipt["followup_run_id"])
    runtime.state = state = team.engine.snapshot(receipt["followup_run_id"])
    runtime._active_tools = runtime.tools
    runtime._active_sandbox = runtime.sandbox
    def tool(runtime, member, name, **args):
        send(runtime,member,"tool",tool_name=name,arguments=args)
        request = state["requests"][member["pending_request_id"]]
        runtime._process_tool(request)
        assert request.get("result", {}).get("ok"), (request.get("result"),member["observations"][-1])
        return request["result"]
    root = state["tasks"][state["root_task_id"]]
    scope = root["input"]["scope_id"]
    # Keep only the material present at admission. The fixture has since run a second scripted failed attempt.
    state["tasks"] = {state["root_task_id"]:root}
    root["children"] = []
    old = next(f["ref"] for f in state["missing_product_replan"]["files"] if f["name"] == "label.md")
    vote = {"local_key":"check","proposed_agent":"reviewer","goal":"Review label.md independently.",
            "acceptance":[],"depends_on":[],"input_refs":[old]}
    plan = {"items":[vote],"wait_for":[{"local_key":"check"}],"updates":[]}
    bind_review_orders(state,root,plan)
    assert len(plan["items"]) == 2 and vote["depends_on"] == [{"local_key":plan["items"][1]["local_key"]}]
    bind_review_orders(state,root,plan)
    assert len(plan["items"]) == 2 and len(vote["depends_on"]) == 1
    runtime._plan(root,plan)
    reviewer, owner = [state["tasks"][i] for i in root["children"]]
    for member in [reviewer, owner]:
        send(runtime,member,"accept",reason="Within my work order.")
    assert owner["input"]["assigned_agent"] == "coder" and owner["work_order"]["capability"] == "author"
    assert "Shelf label" in product_status(state,root,[old])[1]
    def submit(t, refs):
        runtime._submit(t, {"result_type":"answer","summary":"The shelf label is consistent with the supplied guide.",
                            "artifact_refs":refs,"evidence_event_ids":[]})
    with pytest.raises(ValueError,match="must be imported"):
        submit(reviewer,[old])
    tool(runtime,owner,"artifacts.import",artifact_ref=old,destination=".")
    fresh, = tool(runtime,owner,"artifacts.export",paths=["label.md"])["artifact_refs"]
    assert fresh != old and fresh["sha256"] == old["sha256"]
    with pytest.raises(ValueError,match="Open the assigned"):
        submit(owner,[fresh])
    tool(runtime,owner,"files.read",artifact_ref=old)
    failure = {"kind":"prior review","verdict":"changes_requested","refs":[old],"reason":"The access day is incorrect."}
    state["missing_product_replan"]["findings"].append(failure)
    with pytest.raises(ValueError,match="returned for changes"):
        submit(owner,[fresh])
    state["missing_product_replan"]["findings"].remove(failure)
    source = next(f for f in state["missing_product_replan"]["files"] if f["ref"] == old)
    source["superseded"] = True
    with pytest.raises(ValueError,match="superseded"):
        submit(owner,[fresh])
    source["superseded"] = False
    source["owner_submitted"] = False
    with pytest.raises(ValueError,match="incomplete"):
        submit(owner,[fresh])
    source["owner_submitted"] = True
    submit(owner,[fresh])
    assert owner["status"] == "DONE" and product_status(state,root,[fresh])[0]["Shelf label"] == [fresh]
    later_check = {"local_key":"audit","proposed_agent":"reviewer","goal":"Review label.md.",
                   "input_refs":[old],"depends_on":[],"acceptance":[]}
    later_plan = {"items":[later_check], "updates":[], "wait_for":[{"local_key":"audit"}]}
    bind_review_orders(state,root,later_plan)
    assert len(later_plan["items"]) == 1 and fresh in later_check["input_refs"]
    old_read = tool(runtime,reviewer,"files.read",artifact_ref=old)
    assert prior_reference_read(state,reviewer,old)
    saved = state["requests"][old_read["request_id"]]["scope_id"]
    state["requests"][old_read["request_id"]]["scope_id"] = "group:other"
    assert not prior_reference_read(state,reviewer,old)
    state["requests"][old_read["request_id"]]["scope_id"] = saved
    reviewer["input"]["inputs"].append(fresh)
    tool(runtime,reviewer,"files.read",artifact_ref=fresh)
    reviewer["resume_state"]["file_verdicts"] = {
        "ref1":{"verdict":"reference","reason":"Earlier reading copy."},
        f"ref{reviewer['input']['inputs'].index(fresh)+1}":{"verdict":"pass","reason":"The current label matches the guide."}}
    runtime.mode = "real"  # Record the production ledger decision using the actual offline read receipts.
    submit(reviewer,[old,fresh])
    assert reviewer["artifact_refs"] == [fresh] and reviewer["status"] == "DONE"
    assert any(r["ref"] == fresh and r["verdict"] == "pass" and r["read_event"] for r in review_rows(
        state,reviewer,{"summary":"The current label matches the guide."}))
    assert any(ev["type"] == "artifact_review_recorded" and any(
        r["ref"] == fresh and r["verdict"] == "pass" for r in ev["data"]["items"]) for ev in state["events"])
    with pytest.raises(ValueError,match="must be imported"):
        submit(root,[old])


def test_renamed_successors_use_verified_ancestry_and_requested_output_paths():
    def file(key, digest=None):
        return {"artifact_id":key,"sha256":digest or key,"version":1,"media_type":"text/markdown"}
    original = {"slot":"coder","goal":"Prepare a two-part field kit","origin":"old-owner","files":{
        "atlas.md":file("old-atlas"), "instrument.md":file("old-instrument")},"basis":[]}
    def revision(tag,origin):
        return {"slot":"coder","goal":"Update both components","origin":tag,"files":{
            "atlas-review.md":file(tag+"-a"),"measurement-handout.md":file(tag+"-i","old-instrument")},
            "basis":[{"ref":file("alias"+name,ref["sha256"]),"filename":name,"origin":origin}
                     for name,ref in original["files"].items()]}
    first = revision("first","old-owner")
    latest = revision("latest","old-owner")
    other = revision("unrelated","other-assignment")
    def select(goal,sets,inputs=()):
        return select_working_drafts(sets, "coder", goal, [], list(inputs))
    sets = [other,latest,first,original]
    work, refs = select(original["goal"],sets)
    assert {r["ref"]["artifact_id"] for r in work}=={"latest-a","latest-i"}
    assert {r["path"] for r in work}==set(latest["files"])
    assert set(r["artifact_id"] for r in refs)=={"latest-a","latest-i","old-atlas","old-instrument"}
    # Neither a matching digest from an unrelated assignment nor an unopened input is a successor.
    for unbound in (other,{**latest,"basis":[]}):
        work,_ = select(original["goal"],[unbound,original])
        assert set(r["path"] for r in work)==set(original["files"])
    work,_ = select("Read atlas.md. Keep the original filenames.",sets)
    assert {r["path"]:r["ref"]["artifact_id"] for r in work}=={"atlas.md":"latest-a","instrument.md":"latest-i"}
    work,_ = select("Read atlas.md then export as new-index.md.",sets)
    assert {r["path"] for r in work}==set(latest["files"])
    assert select("Compare star-atlas.md to the catalogue.",sets)==([],[])
    assert select_working_drafts(sets,"reviewer",original["goal"],[],[])==([],[])
    # Even a work order naming only the exact old ref can continue the whole authorized package.
    work,_ = select("Continue from the assigned immutable files.",sets,[original["files"]["atlas.md"]])
    assert {r["ref"]["artifact_id"] for r in work}=={"latest-a","latest-i"}


def test_rewritten_bundle_with_ambiguous_renames_retains_real_names_and_all_unambiguous_inputs():
    def file(name):
        return {"artifact_id":name,"sha256":name,"version":1,"media_type":"text/plain"}
    old={"slot":"coder","goal":"Create a kit","origin":"v1","files":{"left.txt":file("l"),"right.txt":file("r")}}
    new={"slot":"coder","goal":"Revise the field kit","origin":"v2","files":{"map.txt":file("m"),"key.txt":file("k")},
         "basis":[{"ref":ref,"filename":name,"origin":"v1"} for name,ref in old["files"].items()]}
    work,refs=select_working_drafts([new,old],"coder",old["goal"],["Keep the original filenames."],[])
    assert {r["path"] for r in work}=={"map.txt","key.txt"} and len(refs)==4
    assert all(r["ref"] in new["files"].values() for r in work)
