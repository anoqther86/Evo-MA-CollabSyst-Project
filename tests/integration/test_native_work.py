from copy import deepcopy
from hashlib import sha256
import json

import pytest

from evo_ma.integration import native_work as work


PEOPLE = [
    {"actor_id":"chair", "instructions":"Approve this troupe's running order and delegate the acts."},
    {"actor_id":"dramaturg", "instructions":"Read source material and examine narrative consistency."},
    {"actor_id":"conductor", "instructions":"Set the pace, produce and inspect performing parts."},
    {"actor_id":"archivist", "instructions":"Record and check the provenance and levels."},
]
TOOLS = ["files.read","files.write","artifacts.export","code.run","code.test"]


def order(ident, who, capability, goal, outputs, depends=()):
    return {"id":ident, "actor_id":who, "capability":capability, "goal":goal,
            "acceptance":["Use the latest rehearsal record."], "outputs":outputs, "depends_on":list(depends),
            "tools":["files.read"] if capability=="review" else TOOLS[:3]}


def plan_data():
    return {"question":"", "deliverables":["notice.md"], "orders":[
        order("find","dramaturg","research","Find rehearsal facts.",["notes.md"]),
        order("edit","conductor","author","Prepare the audience notice.",["notice.md"],["find"]),
        order("check","dramaturg","review","Check the published notice.",[],["edit","find"]),
    ]}


def decision(answer, packets=None):
    def reply(messages, schema):
        assert [m["role"] for m in messages] == ["system","user"]
        if packets is not None:
            packets.append(json.loads(messages[-1]["content"]))
        return answer
    return reply


def file(name, body, owner):
    return {"name":name, "text":body, "owner":owner, "sha256":sha256(body.encode()).hexdigest()}


def review_item(row, verdict="pass", **patch):
    return {"name":row["name"],"sha256":row["sha256"],"reason":"Compared the annotated parts.",
            "correction":"","verdict":verdict,**patch}


def act(assignment, answer, **kw):
    actor = next(p for p in PEOPLE if p["actor_id"] == assignment["actor_id"])
    return work.perform(decision(answer), actor=actor, order=assignment, goal="Publish a rehearsal notice.", **kw)


def test_finish_from_fetched_receipts_or_bounded_correction_after_tool_window():
    assignment = order("source", "archivist", "produce", "Collect evidence.", ["evidence.md"])
    assignment["tools"].extend(["search.query","search.fetch"])
    observations = [{"tool":"search.fetch","result":{"ok":True,"body_fetched":True,
                     "url":"https://example.org/open","text":"The doors open at eight."}}] * work.ORDER_TOOL_LIMIT
    def overrun(messages, schema):
        packet = json.loads(messages[-1]["content"])
        assert packet["tool_turns"]["remaining"] == 0
        assert [item["title"] for item in schema["oneOf"]] == ["Submit"]
        return {"kind":"tool","tool":"search.query","arguments":{"query":"unnecessary further search"}}
    params = dict(actor=PEOPLE[3], order=assignment, goal="Compile the confirmed briefing.", observations=observations)
    from evo_ma.integration.native_team import lookup_handoff
    receipt = lookup_handoff({"observations":observations})
    result = work.perform(overrun, exhausted_handoff=receipt, **params)
    assert result["files"] == [{"name":"evidence.md","text":receipt}]
    assert "The doors open at eight." in receipt and "example.org/open" in receipt
    with pytest.raises(ValueError, match="tool window has closed"):
        work.perform(overrun, **params)


def test_reviewer_reserves_last_turn_for_required_check_and_cannot_pass_without_it():
    source = file("instrument.py","print(123)", "conductor")
    assignment = order("check","archivist","review","Run published instrument.",[])
    assignment["tools"].extend(["code.run","search.query"])
    assignment["required_checks"] = ["code.run"]
    params = dict(actor=PEOPLE[3], order=assignment, goal="Release the instrument.",
                  inputs=[source], review_targets=[source])
    obs = [{"tool":"search.query","result":{"ok":True}}] * (work.ORDER_TOOL_LIMIT-1)
    def reserved(messages, schema):
        packet = json.loads(messages[-1]["content"])
        assert packet["tool_turns"]["remaining"] == 1 and packet["required_checks_still_open"] == ["code.run"]
        branch = next(s for s in schema["oneOf"] if s["title"] == "Tool")
        assert branch["properties"]["tool"]["enum"] == ["code.run"]
        return {"kind":"tool","tool":"code.run","arguments":{"entry":source["name"]}}
    assert work.perform(reserved, observations=obs, **params)["tool"] == "code.run"
    failed = [*obs, {"tool":"code.run","result":{"ok":False}}]
    with pytest.raises(ValueError, match="Use code.run"):
        work.perform(decision({"kind":"review","verdict":"pass","items":[review_item(source)]}),
                     observations=failed, **params)
    fix = review_item(source,"revise",correction="Fix startup and repeat code.run on the same entry.")
    assert work.perform(decision({"kind":"review","verdict":"revise","items":[fix]}),
                        observations=failed, **params)["verdict"] == "revise"


def test_authority_assigns_capabilities_by_order_including_leader_and_shared_skills():
    data = plan_data()
    data["orders"][1]["actor_id"] = "chair"
    packets = []
    result = work.plan(decision(data,packets), actor=PEOPLE[0], roster=PEOPLE, goal="Publish the amended record.",
                       inputs=[file("timetable.md","Saturday","human")], tools=TOOLS, feedback="Use Saturday.")
    assert result["orders"][0]["actor_id"] == result["orders"][2]["actor_id"] == "dramaturg"
    assert result["orders"][1]["actor_id"] == "chair"
    assert result["deliverables"] == ["notice.md"]
    assert packets[0]["requester_updates"] == "Use Saturday."
    assert packets[0]["team"][3]["instructions"] == PEOPLE[3]["instructions"]
    assert work.validate_plan({"question":"May we use last week's timetable?"},PEOPLE,TOOLS)["orders"] == []


def test_unseen_classroom_activities_share_the_same_granted_tool_and_procedural_experience():
    jobs = [("negotiate","archivist","Mediate accessibility requests","agreement.md"),
            ("engrave","chair","Engrave haptic wayfinding graphics","tactile.svg")]
    orders = []
    for ident, member, activity, product in jobs:
        assignment = order(ident,member,"produce","Use the access charter.",[product])
        assignment["activity"] = activity
        assignment["tools"].append("search.query")
        orders.append(assignment)
    audit = order("inspect","conductor","review","Validate both agreed outputs.",[],["negotiate","engrave"])
    audit["activity"] = "Access conformance inspection"
    proposed = {"deliverables":["agreement.md","tactile.svg"],"orders":[*orders,audit]}
    material = file("charter.md", "This charter covers trail CX-81.", "human")

    def assert_authority(messages, actor):
        system, task = messages
        assert system["role"] == "system" and task["role"] == "user"
        assert system["content"].split("\n\n",1)[0] == actor["instructions"]
        assert material["text"] not in system["content"] and material["text"] in task["content"]

    def leader(messages, schema):
        assert_authority(messages,PEOPLE[0])
        typed_order = schema["$defs"]["Order"]
        assert typed_order["properties"]["capability"]["enum"] == ["produce","review"]
        assert "activity" in typed_order["required"]
        return proposed

    plan = work.plan(leader,actor=PEOPLE[0],roster=PEOPLE,goal="Settle access needs and make tactile signs.",
                     tools=[*TOOLS,"search.query"],inputs=[material])
    for assignment in plan["orders"][:2]:
        actor = next(p for p in PEOPLE if p["actor_id"] == assignment["actor_id"])
        def member(messages, schema):
            prompt = json.loads(messages[-1]["content"])
            assert_authority(messages,actor)
            assert prompt["leader_order"]["activity"] == assignment["activity"]
            assert {"evidence handoff","artifact production and revision","verification"} <= prompt["shared_practices"].keys()
            return {"kind":"tool","tool":"search.query","arguments":{"query":"accessible trail sign specifications"}}
        result = work.perform(member,actor=actor,order=assignment,goal="Prepare accessible trail signs.",inputs=[material])
        assert result["tool"] == "search.query"


@pytest.mark.parametrize("field,value,match",[
    ("actor_id","no-person","known classroom actor"),
    ("actor_id","conductor","independent authors"),
    ("depends_on",["later"],"preceding"),
    ("outputs",["approval.txt"],"read-only"),
    ("tools",["files.read","search.fetch"],"available catalog"),
    ("required_checks",["code.test"],"must be granted"),
])
def test_invalid_dispatches_rejected(field,value,match):
    data = plan_data()
    data["orders"][2][field] = value
    with pytest.raises(ValueError, match=match):
        work.validate_plan(data,PEOPLE,TOOLS)


def test_missing_order_and_unreviewed_product_have_distinct_repairs_and_keep_requested_files():
    data = plan_data()
    data["deliverables"].extend(["missing.svg", "inspection.md"])
    data["orders"].append(order("inspect", "archivist", "produce", "Write the commissioned inspection.",
                                ["inspection.md"], ["edit"]))
    with pytest.raises(work.InvalidWorkPlan) as caught:
        work.plan(decision(data), actor=PEOPLE[0], roster=PEOPLE, goal="Publish the notice and inspection.", tools=TOOLS)
    assert "missing.svg: no order produces this path" in str(caught.value)
    assert "inspection.md: produced by inspect (archivist) but lacks independent review" in str(caught.value)
    outline = caught.value.proposal
    assert outline["deliverables"] == data["deliverables"]
    assert outline["orders"][-1] == {k:data["orders"][-1][k] for k in
                                     ("id","actor_id","capability","depends_on","tools","outputs")}
    assert "Write the commissioned inspection" not in str(outline)
    data["orders"].append(order("design", "conductor", "produce", "Draw the sign.", ["missing.svg"]))
    data["orders"].append(order("verify", "chair", "review", "Check both commissioned files.", [], ["inspect","design"]))
    assert work.validate_plan(data, PEOPLE, TOOLS)["deliverables"] == data["deliverables"]


def test_duplicate_product_names_both_orders_and_path():
    data = plan_data()
    data["orders"].append(order("revise", "chair", "produce", "Format the notice.", ["notice.md"]))
    with pytest.raises(work.InvalidWorkPlan, match=r"notice[.]md \(edit and revise\)"):
        work.plan(decision(data), actor=PEOPLE[0], roster=PEOPLE, goal="Publish the notice.", tools=TOOLS)


def test_provider_failure_is_not_a_plan_error_and_invalid_model_output_is_bounded():
    def fail(messages, schema):
        raise ValueError("Unavailable provider.")
    with pytest.raises(ValueError, match="Unavailable provider") as caught:
        work.plan(fail, actor=PEOPLE[0], roster=PEOPLE, goal="Make the poster.", tools=TOOLS)
    assert not isinstance(caught.value, work.InvalidWorkPlan)
    data = {"orders": "invalid", "deliverables":[f"{i}-"+("q"*500) for i in range(70)]}
    with pytest.raises(work.InvalidWorkPlan) as caught:
        work.plan(decision(data), actor=PEOPLE[0], roster=PEOPLE, goal="Make the poster.", tools=TOOLS)
    assert "orders: Input should be a valid list" in str(caught.value)
    assert caught.value.proposal["partial"]
    assert len(work.canonical_json(caught.value.proposal).encode()) <= 12_000


def test_independent_review_requires_the_actual_target_bytes_and_all_exact_votes():
    check = plan_data()["orders"][2]
    note = file("notice.md","Company rehearsal is on Saturday.","conductor")
    basis = file("notes.md","Saturday at 10.","dramaturg")
    row = {"kind":"review","verdict":"pass","items":[review_item(note)]}
    inputs = [basis,note]
    assert act(check,row,inputs=inputs,review_targets=[note])["verdict"] == "pass"
    with pytest.raises(ValueError, match="author's version"):
        act(check,row,inputs=inputs,review_targets=[basis])
    with pytest.raises(ValueError, match="pinned version"):
        act(check,row,inputs=[{**note,"text":"Thursday."}],review_targets=[note])
    with pytest.raises(ValueError, match="exact version"):
        act(check,{**row,"items":[review_item(basis)]},inputs=inputs,review_targets=[note])
    with pytest.raises(ValueError, match="targeted repair"):
        act(check,{**row,"verdict":"revise","items":[review_item(note,"revise")]},inputs=inputs,review_targets=[note])


def test_generic_worker_author_outputs_tools_and_scope_are_order_local():
    author = order("poster","dramaturg","author","Prepare the programme.",["front.html"])
    ok = {"kind":"submit","summary":"The programme.","files":[{"name":"front.html","text":"<h1>Cast</h1>"}]}
    assert act(author,ok)["files"] == ok["files"]
    with pytest.raises(ValueError,match="precisely"):
        act(author,{**ok,"files":[{"name":"elsewhere.txt","text":"I finished."}]})
    with pytest.raises(ValueError,match="nonempty body"):
        act(author,{**ok,"files":[{"name":"front.html","text":" "}]})
    with pytest.raises(ValueError,match="outside this order"):
        act(author,{"kind":"tool","tool":"code.run","arguments":{"entry":"x.py"}})
    with pytest.raises(ValueError,match="commissioned on this order"):
        act(author,{"kind":"tool","tool":"files.write","arguments":{"path":"inputs/other.md","text":"mine"}})
    with pytest.raises(ValueError,match="another classroom member"):
        work.perform(decision(ok),actor=PEOPLE[3],order=author,goal="Prepare the programme.")


def test_confirmed_arithmetic_failure_overrides_a_superficial_independent_pass():
    body = "Combined total of 70% (25% base + 35% reserve)."
    target = file("notice.md",body,"conductor")
    row = {"kind":"review","verdict":"pass","items":[review_item(target)]}
    corrected = act(plan_data()["orders"][2],row,inputs=[target],review_targets=[target])
    assert corrected["verdict"] == corrected["items"][0]["verdict"] == "revise"
    assert "60" in corrected["items"][0]["correction"]


def test_required_code_test_cannot_be_claimed_from_an_unrelated_or_failed_receipt():
    check = order("check","archivist","review","Exercise the actual application.",[],["edit"])
    check.update(tools=["files.read","code.test"],required_checks=["code.test"])
    target = file("main.py","print(4)","dramaturg")
    row = {"kind":"review","verdict":"pass","items":[review_item(target)]}
    kwargs = dict(inputs=[target],review_targets=[target])
    proof = {"tool":"code.test","result":{"ok":True,"verification_id":"independent","passed":True,
                                         "snapshot_hashes":{"main.py":target["sha256"]}}}
    assert act(check,row,observations=[proof],**kwargs)["verdict"] == "pass"
    for override in ({"passed":False},{"snapshot_hashes":{"main.py":"0"*64}},{"verification_id":""}):
        bad = deepcopy(proof)
        bad["result"].update(override)
        with pytest.raises(ValueError,match="before passing"):
            act(check,row,observations=[bad],**kwargs)
