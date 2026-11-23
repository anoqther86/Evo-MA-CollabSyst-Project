from hashlib import sha256

from evo_ma.contracts import AgentContext, AgentServices, TaskInput
from evo_ma.integration.customer_products import bind_plan, file_purposes, inventory_gap, needs_product_list, product_status
from evo_ma.integration.delivery_check import check_delivery
from evo_ma.integration.output_receipts import bind_review_materials
from evo_ma.integration.review_ledger import pending_file_reviews, reviewed_product_bodies
from evo_ma.providers import MockModelClient


def run_state():
    scope = "group:museum"
    root = {"input":{"task_id":"root", "assigned_agent":"coordinator", "scope_id":scope,
                     "goal":"Deliver a timetable and visitor guide.", "acceptance":[]}, "resume_state":{}}
    state = {"root_task_id":"root", "tasks":{"root":root}, "scenario":{"scope_id":scope}, "events":[], "artifacts":{}}
    products = [{"requested_item":label, "filename":name, "owner":owner, "sources":["facts.md"]}
                for label, name, owner in [("timetable","hours.md","coordinator"), ("visitor guide","guide.md","coder")]]
    bind_plan(state,root,{"kind":"plan","payload":{"customer_products":products},"resume_state":{}},1)
    def export(name, owner, content, inputs=()):
        key = name.split(".")[0]
        ref = {"artifact_id":key,"version":1,"sha256":sha256(content.encode()).hexdigest(),"media_type":"text/plain"}
        tid = "make-" + key
        state["tasks"][tid] = {"status":"DONE","artifact_refs":[ref],"accepted_writer_products":[ref],
                               "input":{"assigned_agent":owner,"scope_id":scope,"inputs":list(inputs)}}
        state["artifacts"][key+":1"] = {"ref":ref,"filename":name,"owner_agent":owner,"source_task_id":tid,
                                        "artifact_io":"gateway","scopes":[scope]}
        return ref
    return state, root, products, export


def test_two_customer_products_cannot_be_replaced_by_an_ancillary_file_or_wrong_author():
    state, root, _, export = run_state()
    guide = export("guide.md","coder","Follow the blue route.")
    source = export("facts.md","researcher","Doors open at 10 a.m.")
    wrong = export("hours.md","researcher","Background analysis.")
    assert product_status(state,root,[guide,source,wrong])[1] == ["timetable"]
    assert "hours.md, owner coordinator" in inventory_gap(state,root,[guide,source,wrong])
    approved = export("hours.md","coordinator","Doors open at 10 a.m.",[source])
    assert inventory_gap(state,root,[guide,approved]) is None


def test_group_commission_demands_a_manifest_while_returning_an_original_uses_its_existing_review():
    _, root, _, _ = run_state()
    root["input"]["goal"] = "Prepare a welcome package."
    order = {"goal":"Write the welcome placard.", "work_order":{"capability":"author"}}
    assert needs_product_list(root,{"kind":"plan","payload":{"items":[order]}})
    root["input"].update(goal="Check the placard and forward the unchanged original.",inputs=["original"])
    assert not needs_product_list(root,{"kind":"submit","payload":{"artifact_refs":["original"]}})


def test_one_product_unaffected_by_support_hold_but_actual_target_defect_blocks():
    state, root, products, export = run_state()
    # A confirmed scope change now calls for the visitor guide only.
    bind_plan(state,root,{"kind":"plan","payload":{"customer_products":products[1:]},"resume_state":{}},2)
    source = export("facts.md","researcher","Doors open at 10 a.m.")
    draft = export("scratch.md","coder","Working notes.")
    guide = export("guide.md","coder","First entry at eleven.",[source])
    candidate = {"artifact_refs":[guide,source,draft]}
    assert set(file_purposes(state,root,candidate["artifact_refs"]).values()) == {
        "customer_product","supporting_material","working_draft"}
    reader = {"input":{"assigned_agent":"reviewer","task_id":"read","task_kind":"work","scope_id":root["input"]["scope_id"],
                       "goal":"Check the current guide against the facts.","inputs":[guide,source]}, "status":"READY"}
    assert bind_review_materials(state,reader)
    assert reader["review_support_refs"] == [source] and reader["exact_review_targets"] == [guide]
    def review(ref, verdict, reason):
        row = {"ref":ref,"verdict":verdict,"reason":reason,"read_event":"receipt","owner":"coder"}
        state["events"].append({"scope_id":root["input"]["scope_id"],"type":"artifact_review_recorded",
                                "task_id":"independent","data":{"items":[row]}})
    review(guide,"pass","The guide qualifies its estimates.")
    review(source,"changes_requested","Fix the formatting of the private reference list.")
    assert not pending_file_reviews(state,root,candidate)
    review(guide,"changes_requested","Correct the first entry time in the arrivals section.")
    gaps = pending_file_reviews(state,root,candidate)
    assert [(g["name"],g["status"],g["detail"]) for g in gaps] == [
        ("guide.md","revise","Correct the first entry time in the arrivals section.")]
    review(guide,"unread","The later inspection timed out.")
    assert pending_file_reviews(state,root,candidate) == gaps
    review(guide,"pass","A completed review verified the first entry time against the source.")
    assert not pending_file_reviews(state,root,candidate)


def test_two_bodies_in_one_file_require_two_distinct_grounded_sections():
    _, _, products, _ = run_state()
    for row in products:
        row.update(filename="welcome.md",owner="coder")
    task = TaskInput(run_id="museum",task_id="root",scope_id="group:museum",assigned_agent="coordinator",
                     task_kind="goal",goal="Provide the timetable and visitor guide in one file.")
    check = {"candidate":{"result_type":"answer","summary":"The current materials are ready.",
                         "artifact_refs":[],"evidence_event_ids":[]},"files":[{"name":"welcome.md",
             "opening_excerpt":"Doors open at ten. Follow the blue route after entry."}],
             "customer_products":products,"outcomes":[],"requester_decisions":[]}
    def decision(quotes):
        model = MockModelClient([{"verdict":"complete","reason":"All pieces included.","items":[
            {"requested_item":p["requested_item"],"location":p["filename"],"excerpt":quote}
            for p, quote in zip(products,quotes)]}])
        return check_delivery(task,AgentContext(),AgentServices(model=model),check)
    assert decision(["Doors open at ten."]).kind == "fail"
    assert decision(["Doors open at ten.","Doors open at ten."]).kind == "fail"
    assert decision(["Doors open at ten.","Imaginary tour details."]).kind == "fail"
    assert decision(["Doors open at ten.","Follow the blue route after entry."]).kind == "submit"


def test_current_independent_whole_body_read_is_a_receipt_for_its_own_customer_product():
    state, root, products, export = run_state()
    scope = root["input"]["scope_id"]
    body = "Use the north entrance and follow the marked route."
    guide = export("guide.md","coder",body)
    hours = export("hours.md","coordinator","The exhibition opens at noon.")
    observation = {"type":"tool", "status":"ok","request_id":"read", "evidence_event_ids":["read-evt"],
                   "payload":{"ok":True,"request_id":"read","data":{"tool_name":"files.read","artifact_ref":guide,
                              "sha256":guide["sha256"],"text":body}}}
    examiner = {"status":"DONE","observations":[observation],"input":{"assigned_agent":"reviewer","scope_id":scope,
                "inputs":[hours,guide]}}
    state["tasks"]["curator"] = examiner
    root["requirement_version"] = 1
    decision = {"ref":guide,"path":"guide.md","owner":"coder","verdict":"pass","read_event":"read-evt",
                "reason":"The visitor instructions cover the current route.","reservation":"East entrance is closed."}
    event = {"scope_id":scope,"task_id":"curator","type":"artifact_review_recorded","data":{"items":[decision],
             "requirement_version":1, "root_acceptance":[]}}
    state["events"].append(event)
    def receipts():
        return reviewed_product_bodies(state,root,[hours,guide])
    assert list(receipts()) == ["visitor guide"] and receipts()["visitor guide"]["reservation"] == decision["reservation"]
    from evo_ma.integration.requester_rework import _unchanged_clearances
    def unchanged():
        return _unchanged_clearances(state,root,[hours,guide],"hours.md","Edit hours.md: correct its date.")
    assert not unchanged()  # The old source is unbound.
    export("facts.md","researcher","Catalogue facts.")
    assert unchanged() == [guide]
    # A revised schedule can affect the guide through a third document.
    state["tasks"]["make-facts"]["input"]["inputs"] = [hours]
    assert not unchanged()
    state["tasks"]["make-facts"]["input"]["inputs"] = []
    for obj, key, invalid in [(decision,"verdict","changes_requested"),(decision,"read_event","wrong-event"),
                              (examiner,"status","FAILED"),(examiner["input"],"scope_id","dm:curator"),
                              (observation["payload"]["data"],"text","Other bytes."),(root,"requirement_version",2)]:
        original = obj[key]
        obj[key] = invalid
        assert not receipts()
        assert not unchanged()
        obj[key] = original
    decision["review_scope"] = "requested_edits"
    assert not receipts()
    del decision["review_scope"]
    state["events"].append({"type":"human_update_applied","scope_id":scope})
    assert not receipts()
    state["events"].append(event)
    root["customer_products"] = [*products, {**products[1], "requested_item":"Accessible tour guide"}]
    assert not receipts()  # One indivisible clearance cannot establish both sections.
    root["customer_products"] = products
    second = {**guide, "version":2}
    assert not reviewed_product_bodies(state, root, [hours,second])  # Even if the bytes happen to match.


def test_leader_checks_request_completeness_without_retranscribing_passed_files():
    _, _, products, _ = run_state()
    task = TaskInput(run_id="museum",task_id="root",scope_id="group:museum",assigned_agent="coordinator",
                     task_kind="goal",goal="Provide the timetable and visitor guide.")
    check = {"candidate":{"result_type":"answer","summary":"The checked package is attached.",
                         "artifact_refs":[],"evidence_event_ids":[]},"files":[{"name":"hours.md",
             "opening_excerpt":"The exhibition opens at noon."}],"customer_products":products,"outcomes":[],
             "requester_decisions":[],"reviewed_product_bodies":{"visitor guide":{"filename":"guide.md"}}}
    def answer(data):
        return check_delivery(task, AgentContext(), AgentServices(model=MockModelClient([data])), check)
    assert answer({"verdict":"complete","reason":"The inspected products cover the request.","items":[{
        "requested_item":"timetable","location":"hours.md","excerpt":"opens at noon."}]}).kind == "submit"
    assert answer({"verdict":"complete","reason":"Incorrectly assumed complete.","items":[]}).kind == "fail"
    check["reviewed_product_bodies"]["timetable"] = {"filename":"hours.md"}
    assert answer({"verdict":"complete","reason":"Both products cover the confirmed request."}).kind == "submit"
    assert answer({"verdict":"incomplete","reason":"The additional requested Saturday session is missing."}).kind == "fail"


def test_only_the_complete_opened_current_file_package_can_use_its_existing_decision():
    from evo_ma.integration.review_ledger import complete_file_delivery
    state, root, products, export = run_state()
    refs = [export(p["filename"],p["owner"],p["requested_item"]) for p in products]
    receipts = {p["requested_item"]: {"filename":p["filename"],"ref":ref} for p,ref in zip(products,refs)}
    files = [{"name":p["filename"],"ref":ref["artifact_id"],"version":ref["version"],
              "sha256":ref["sha256"],"length":10} for p,ref in zip(products,refs)]
    def covers():
        return complete_file_delivery(state,root,products,receipts,files,refs)
    assert covers()
    assert not complete_file_delivery(state,root,products,receipts,files[:1],refs)
    assert not complete_file_delivery(state,root,products,receipts,files,refs[1:])
    root["input"]["acceptance"].append("Also explain the detour in your reply.")
    assert not covers()
    root["input"]["acceptance"].clear()
    state["artifacts"]["hours:2"] = {**state["artifacts"]["hours:1"],"ref":{**refs[0],"version":2}}
    assert covers()  # The author exported a new draft but submitted only v1.
    state["tasks"]["make-hours"]["artifact_refs"] = [state["artifacts"]["hours:2"]["ref"]]
    assert not covers()


def test_unrelated_submissions_need_author_resolution_and_a_new_submission_needs_its_own_review():
    from evo_ma.integration.customer_products import submission_choices
    state,root,_,export = run_state()
    scope = root["input"]["scope_id"]
    original = export("guide.md","coder","The original guide.")
    other = export("other.md","coder","Another possible guide.")
    state["artifacts"]["other:1"]["filename"] = "guide.md"
    assert submission_choices(state,scope,[original,other])[1] == {"guide.md":[original,other]}
    state["tasks"]["make-other"]["input"]["inputs"] = [original]
    assert submission_choices(state,scope,[original,other]) == ([other],{})
    assert submission_choices(state,scope,[original]) == ([],{"guide.md":[other]})
    assert not reviewed_product_bodies(state,root,[other])
    state["tasks"]["make-other"]["input"]["scope_id"] = "dm:coder"
    assert submission_choices(state,scope,[original]) == ([original],{})
