"""Exercise requester decisions, cross-run handoffs and independent version checks with the real controller."""
from copy import deepcopy
import json

import pytest

from evo_ma.agents.base import ScriptedAgent
from evo_ma.agents.coordinator import CoordinatorAgent
from evo_ma.cli import build_parser, dispatch
from evo_ma.config import Settings
from evo_ma.contracts import validate_reply
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.document_scope import mandatory_release_review, requests_full_review
from evo_ma.integration.requester_rework import interim_target, named_edit_target
from evo_ma.integration.review_ledger import _matching_read
from evo_ma.integration.scenarios import build_scenario
from evo_ma.integration.session import Sessions
from evo_ma.providers import MockModelClient
from test_coordinator_recovery import FAIL, SUBMIT, plan
from test_leader_contribution import product, tool


def bundle(names, body):
    if not names:
        return [deepcopy(SUBMIT)]
    steps = [tool("files.write",path=name,content=body(name)) for name in names]
    submit = deepcopy(SUBMIT)
    submit["payload"]["artifact_refs"] = "$LAST_EXPORT_ARTIFACTS"
    return [*steps,tool("artifacts.export",paths=list(names)),submit]


def returned_package(tmp_path, monkeypatch, *, always_reject=False, advisory=False, inline=False, siblings=False,
                     new_names=(), recover_first=False, primary_path="label.md", interim_products=None, max_revisions=2,
                     revision_steps=None, previous_guide=False):
    scene = build_scenario("catalogue")
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(scene, "offline", source_mode="local_only", require_delivery_approval=True,max_revisions=max_revisions)
    graph = plan("label", role="coder", goal="Write a public shelf label.")
    graph["payload"]["items"].append({"local_key":"guide","proposed_agent":"researcher",
        "goal":"Write a reference guide.","acceptance":["Deliver the guide."], "work_order":{"capability":"author","extra_tools":[]}})
    graph["payload"]["wait_for"].append({"local_key":"guide"})
    final = deepcopy(SUBMIT)
    final["payload"]["artifact_refs"] = "$OBSERVATION_ARTIFACTS"
    if interim_products is not None:
        graph["payload"]["customer_products"] = interim_products
        final = FAIL
    workers = {"coordinator":[SUBMIT] if inline else [graph,final],
               "coder":product(primary_path,"<article>Original shelf label.</article>" if primary_path.endswith(".html") else "Original shelf label."),
               "researcher":product("guide.md","Original catalogue guide.")}
    if previous_guide:
        from hashlib import sha256
        draft = "Outdated working copy."
        workers["researcher"][0]["payload"]["arguments"].update(mode="update",expected_hash=sha256(draft.encode()).hexdigest())
        workers["researcher"] = [*product("guide.md",draft)[:-1], tool("files.read",path="guide.md"), *workers["researcher"]]
    if siblings:
        graph["payload"]["items"].pop()
        graph["payload"]["wait_for"].pop()
        workers["coder"] = bundle(["label.md","guide.md"],lambda name:"Original text for "+name)
    original_lead, original_member = CoordinatorAgent.step, ScriptedAgent.step
    observations = []

    def new_product(task, ctx, services):
        name = {"coordinator":"answer.md", "coder":primary_path,"researcher":"guide.md"}[task.assigned_agent]
        body = "Updated " + name + ". " + " ".join(task.acceptance)
        return ScriptedAgent(task.assigned_agent, product(name,body)).step(task,ctx,services)

    def leader(actor, task, ctx, services):
        if ctx.phase == "work" and task.parent_task_id and inline:
            return new_product(task,ctx,services)
        if ctx.phase == "work" and (flow := ctx.scenario.get("revision_workflow")):
            assert flow["stage"] == "leader"
            result = deepcopy(SUBMIT)
            result["payload"]["artifact_refs"] = flow["candidate_refs"]
            return validate_reply({**result,"task_id":task.task_id,"resume_state":ctx.resume_state},task,ctx)
        return original_lead(actor,task,ctx,services)

    def member(actor, task, ctx, services):
        if ctx.phase == "work" and task.assigned_agent in {"coder","researcher"} and task.goal.startswith("Revise your part"):
            name = {"coder":primary_path,"researcher":"guide.md"}[task.assigned_agent]
            body = "Updated " + name + ". " + " ".join(task.acceptance)
            if name.endswith(".html"):
                body = "<article>" + body + "</article>"
            steps = bundle(new_names, lambda filename:"Revised "+filename) if siblings else product(name,body)
            if revision_steps:
                steps = revision_steps(name, steps)
            leaf = ScriptedAgent(task.assigned_agent,steps)
            return original_member(leaf,task,ctx,services)
        return original_member(actor,task,ctx,services)

    respond = MockModelClient.generate_json
    def assessment(model, messages, schema, budget):
        assert schema["title"] == "TeamDocumentDecisions"
        packet = json.loads(messages[1]["content"])
        votes = {}
        assert any(file["use"] == "previous version for comparison" for file in packet["files"])
        for file in packet["files"]:
            body = file["text"]
            vote, reason = "reference", "Compared this supplied file."
            if file["use"] == "target":
                vote, reason = "pass", "The new version meets the requested change."
                if always_reject or ("Updated label.md" in body and "Include shelf number" not in body):
                    vote, reason = "changes_requested", "Include shelf number from the supplied register."
                if advisory:
                    vote, reason = "pass_with_notes", "The requested heading is present. Numbering the headings is optional."
            votes[file["alias"]] = {"verdict":vote, "reason":reason, "excerpt":body[:24]}
        observations.append(votes)
        return respond(MockModelClient([votes]),messages,schema,budget)

    monkeypatch.setattr(CoordinatorAgent,"step",leader)
    monkeypatch.setattr(ScriptedAgent,"step",member)
    monkeypatch.setattr(MockModelClient,"generate_json",assessment)
    recovery = None
    if recover_first:
        initial = sessions.post("catalogue", "Prepare the public catalogue.", run_id="failed-start",
                                options={"scripts":{"coordinator":[FAIL]}})
        assert initial["status"] == "FAILED"
        recovery = initial["run_id"]
    first = sessions.post("catalogue","Prepare the public catalogue.",run_id="original",revision_of=recovery,options={
        "scripts":workers, "materials":{"register.txt":"Shelf number 14 belongs to the public collection."}})
    if interim_products is not None:
        assert first["status"] == "FAILED", first["tasks"]
        return sessions, first["current_result"], observations
    assert first["status"] == "DONE", first["tasks"]
    return sessions, first["delivery_review"], observations


def revise(sessions, review, request):
    args = build_parser().parse_args(["team","review-delivery","--session","catalogue","--run-id",review["run_id"],
        "--delivery-id",review["delivery_id"],"--decision","revise","--feedback",request])
    result,code = dispatch(args,sessions.engine.settings)
    assert code == 0 and result["followup_run_id"]
    return sessions.status("catalogue")


def test_rejection_routes_requested_change_and_binds_the_next_signoff(tmp_path, monkeypatch):
    team, offered, _ = returned_package(tmp_path, monkeypatch)
    base = next(d["ref"] for d in offered["documents"] if d["name"] == "label.md")
    initial = team.review_delivery("catalogue", offered["run_id"], offered["delivery_id"], "reject")
    assert initial["status"] == "REJECTED" and "followup_run_id" not in initial
    assert team.review_delivery("catalogue", offered["run_id"], offered["delivery_id"], "reject") == initial
    selector = f"{base['artifact_id']}@{base['version']}"
    complaint = "The shelf label omits the access day. Include the access day from the register."
    receipt = team.review_delivery("catalogue", offered["run_id"], offered["delivery_id"], "reject",
                                   feedback=complaint, target_ref=selector)
    assert receipt["status"] == "CHANGES_REQUESTED" and receipt["requester_decision"] == "reject"
    state = team.engine.snapshot(receipt["followup_run_id"])
    flow = state["revision_workflow"]
    assert flow["feedback"] == complaint and flow["owners"] == {"coder":[base]}
    assert all(complaint in state["tasks"][key]["input"]["acceptance"] for key in flow["writer_ids"])
    assert flow["latest_decisions"] and all(row["read_event"] for row in flow["latest_decisions"])
    replacement = receipt["current_assignment"]["delivery_review"]
    assert replacement["status"] == "AWAITING_HUMAN" and replacement["delivery_id"] != offered["delivery_id"]
    assert team.review_delivery("catalogue", offered["run_id"], offered["delivery_id"], "reject",
                                feedback=complaint, target_ref=selector)["followup_run_id"] == state["run_id"]
    assert team.review_delivery("catalogue", state["run_id"], replacement["delivery_id"], "approve")["status"] == "APPROVED"


def test_no_public_file_rejection_reaches_leader_as_same_assignment(tmp_path):
    team = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    team.create(build_scenario("warehouse"), "offline", require_delivery_approval=True, task_count=2)
    first = team.post("warehouse", "Create an inventory sheet.", options={"scripts":{"coordinator":[FAIL]}})
    current = first["current_result"]
    assert not current["documents"]
    feedback = "The inventory sheet is missing. Provide the actual file with item counts."
    repair = team.review_delivery("warehouse", first["run_id"], current["delivery_id"], "reject", feedback=feedback)
    assert repair["status"] == "CHANGES_REQUESTED" and repair["route"] == "replan"
    child = repair["current_assignment"]
    assert child["task_number"] == 1 and child["run_id"] != first["run_id"]
    state = team.engine.snapshot(child["run_id"])
    root = state["tasks"][state["root_task_id"]]["input"]
    assert root["assigned_agent"] == "coordinator" and feedback in root["acceptance"]
    assert any(msg["sender"] == "human" and feedback in msg["content"] for msg in state["messages"])


@pytest.mark.parametrize("duplicate", [False, True], ids=["normal-submit","repeated-export"])
def test_single_amended_file_reaches_independent_reader_with_one_export(tmp_path, monkeypatch, duplicate):
    def steps(name, standard):
        return [*standard[:-1], standard[-2]] if duplicate else standard
    team, offered, _ = returned_package(tmp_path, monkeypatch, revision_steps=steps)
    base = next(d["ref"] for d in offered["documents"] if d["name"] == "label.md")
    receipt = team.review_delivery("catalogue", offered["run_id"], offered["delivery_id"], "reject",
                                   feedback="Include shelf number 14 from the register.",
                                   target_ref=f"{base['artifact_id']}@{base['version']}")
    state = team.engine.snapshot(receipt["followup_run_id"])
    flow = state["revision_workflow"]
    writer = state["tasks"][flow["writer_ids"][0]]
    assert writer["status"] == "DONE", writer.get("summary")
    target, = writer["artifact_refs"]
    assert target["sha256"] != base["sha256"]
    exports = [o for o in writer["observations"] if o["type"] == "tool"
               and o["payload"]["data"].get("tool_name") == "artifacts.export"]
    assert len(exports) == 1 and exports[0]["payload"]["data"]["artifact_refs"] == [target]
    assert any(r["ref"] == target and r["verdict"] == "pass" and r["read_event"] for r in flow["latest_decisions"])
    revised = receipt["current_assignment"]["delivery_review"]
    assert revised["status"] == "AWAITING_HUMAN"
    assert team.review_delivery("catalogue", state["run_id"], revised["delivery_id"], "approve")["status"] == "APPROVED"


def test_duplicate_export_of_unchanged_amendment_points_to_wrong_sibling_then_stops(tmp_path, monkeypatch):
    def wrong_file(name, standard):
        export = tool("artifacts.export", paths=[name])
        return [tool("files.write", path="guide.md", content="Change applied to the wrong document."),
                tool("files.write", path=name, content="Original shelf label."), export, export, export, export]
    team, offered, _ = returned_package(tmp_path, monkeypatch, revision_steps=wrong_file)
    base = next(d["ref"] for d in offered["documents"] if d["name"] == "label.md")
    receipt = team.review_delivery("catalogue", offered["run_id"], offered["delivery_id"], "reject",
                                   feedback="Improve the label.", target_ref=f"{base['artifact_id']}@{base['version']}")
    state = team.engine.snapshot(receipt["followup_run_id"])
    flow = state["revision_workflow"]
    writer = state["tasks"][flow["writer_ids"][0]]
    assert writer["status"] == "BLOCKED" and not writer["artifact_refs"]
    assert "guide.md" in writer["summary"] and "label.md" in writer["summary"] and "byte-identical" in writer["summary"]
    assert len([o for o in writer["observations"] if o["type"] == "tool"
                and o["payload"]["data"].get("tool_name") == "artifacts.export"]) == 1
    assert not flow["latest_decisions"] and not receipt["current_assignment"].get("delivery_review")


def test_deferred_edits_bind_the_recipient_and_displayed_version_without_leaking_to_next_task(tmp_path, monkeypatch):
    team, packet, _ = returned_package(tmp_path,monkeypatch,max_revisions=0)
    feedback = "Add an access day from the register just below the title."
    def reject(doc):
        ref = doc["ref"]
        return team.review_delivery("catalogue",packet["run_id"],packet["delivery_id"],"reject",
                                    feedback=feedback,target_ref=f"{ref['artifact_id']}@{ref['version']}")
    docs = {d["name"]:d for d in packet["documents"]}
    first = reject(docs["label.md"])
    second = reject(docs["guide.md"])
    assert first["receipt_id"] != second["receipt_id"] and first == reject(docs["label.md"])
    assert first["targets"] == [{**docs["label.md"],"owner":"coder"}]
    assert second["intended_recipients"] == ["coordinator","researcher"]
    assert first["status"] == "LIMIT_REACHED" and "followup_run_id" not in first
    original = team.status("catalogue")
    posts = [m for m in original["messages"] if m.get("dispatch_status") == "deferred"]
    assert len(posts) == 2 and posts[0]["intended_recipients"] == ["coordinator","coder"]
    assert posts[0]["content"] == feedback and posts[0]["delivery_id"] == packet["delivery_id"]
    team.review_delivery("catalogue",packet["run_id"],packet["delivery_id"],"continue-unsigned")
    successor = team.post("catalogue","Now inventory the storage area.", options={"scripts":{"coordinator":[FAIL]}})
    later = team.engine.snapshot(successor["run_id"])
    assert not any(feedback in msg["content"] for msg in later["messages"])
    assert feedback not in later["tasks"][later["root_task_id"]]["input"]["acceptance"]
    assert len(team.export("catalogue")["runs"]) == 2


@pytest.mark.parametrize("missing", [False,True], ids=["single-product","missing-second-product"])
def test_two_edits_to_a_displayed_interim_product(tmp_path, monkeypatch, missing):
    products = [{"requested_item":"Public gallery display", "filename":"display.html", "owner":"coder", "sources":["guide.md"]}]
    if missing:
        products.append({"requested_item":"Visitor introduction", "filename":"visitor.md","owner":"researcher"})
    sessions, result, _ = returned_package(tmp_path,monkeypatch,primary_path="display.html",interim_products=products)
    artifact = lambda docs, name: next(d["ref"] for d in docs if d["name"] == name)
    target = artifact(result["documents"], "display.html")
    guide = artifact(result["documents"], "guide.md")
    receipt = sessions.review_delivery("catalogue", result["run_id"], result["delivery_id"], "acknowledge")
    assert receipt["status"] == "RECEIVED_INTERIM" and target in receipt["documents"]
    assert sessions.status("catalogue")["current_result"]["status"] == "INCOMPLETE"
    with pytest.raises(ValueError, match="complete delivery"):
        sessions.review_delivery("catalogue", result["run_id"], result["delivery_id"], "approve")
    with pytest.raises(ValueError, match="displayed"):
        sessions.review_delivery("catalogue", result["run_id"], result["delivery_id"], "revise",
                                 feedback="Edit the heading", target_ref="foreign@1")
    for instruction in ("Please make exactly three small changes in display.html. Fix its heading, date and hours.",
                        "Please make one additional change in display.html: change its closing sentence."):
        run = revise(sessions,result,instruction)
        snapshot = sessions.engine.snapshot(run["run_id"])
        flow = snapshot["revision_workflow"]
        assert flow["owners"] == {"coder":[target]}
        reviewer = snapshot["tasks"][flow["review_task_id"]]
        assert _matching_read(reviewer,target) and _matching_read(reviewer,guide)
        assert guide not in reviewer["exact_review_targets"]
        result = run.get("current_result") or run["delivery_review"]
        target = artifact(result["documents"],"display.html")
        assert flow["latest_decisions"][0]["ref"] == target and flow["latest_decisions"][0]["verdict"] == "pass"
        if missing:
            assert run["status"] == "BLOCKED" and artifact(result["documents"],"guide.md") == guide
            assert "Visitor introduction" in " ".join(result["unresolved"])
        else:
            assert run["status"] == "DONE" and [doc["name"] for doc in result["documents"]] == ["display.html"]
    if not missing:
        assert sessions.review_delivery("catalogue",run["run_id"],result["delivery_id"],"approve")["status"] == "APPROVED"


def test_same_filename_selects_only_one_pinned_visible_baseline():
    scope = "group:catalogue"
    state, documents = {"artifacts":{}}, []
    for artifact_id in ("original", "reexport"):
        ref = {"artifact_id":artifact_id, "version":1, "sha256":"same", "media_type":"text/plain"}
        state["artifacts"][artifact_id+":1"] = {"ref":ref,"owner_agent":"coder","scopes":[scope]}
        documents.append({"name":"readme.txt","ref":ref})
    feedback = "Revise readme.txt: update its date."
    assert interim_target(state, documents, scope, feedback) == documents[-1]["ref"]
    documents[-1]["ref"]["sha256"] = "different"
    with pytest.raises(ValueError, match="Several displayed versions"):
        interim_target(state, documents, scope, feedback)
    assert interim_target(state, documents, scope, feedback, "original@1") == documents[0]["ref"]
    with pytest.raises(ValueError, match="displayed"):
        interim_target(state, documents, scope, feedback, "original@2")


def test_pointed_amendment_gets_a_verdict_while_another_required_product_is_missing(tmp_path, monkeypatch):
    products = [{"requested_item":label,"filename":name,"owner":owner} for label,name,owner in
                [("Display","display.html","coder"),("Guide","guide.md","researcher"),
                 ("Visitor map","map.svg","coordinator")]]
    sessions, before, _ = returned_package(tmp_path, monkeypatch, primary_path="display.html", interim_products=products)
    run = revise(sessions,before,"Edit display.html: change the heading.")
    snapshot = sessions.engine.snapshot(run["run_id"])
    flow = snapshot["revision_workflow"]
    examiner = snapshot["tasks"][flow["review_task_id"]]
    guide = next(d["ref"] for d in before["documents"] if d["name"]=="guide.md")
    assert _matching_read(examiner,guide) and guide not in examiner["exact_review_targets"]
    assert [(r["path"],r["verdict"]) for r in flow["latest_decisions"]] == [("display.html","pass")]
    assert run["status"] == "BLOCKED"
    assert "Independent review passed for display.html" in run["current_result"]["summary"]
    assert "Visitor map" in run["current_result"]["summary"]


def test_unchanged_commissioned_sibling_is_reviewed_before_promoting_a_checkpoint(tmp_path, monkeypatch):
    products = [{"requested_item":"Display","filename":"display.html","owner":"coder"},
                {"requested_item":"Guide","filename":"guide.md","owner":"researcher"}]
    sessions, before, _ = returned_package(tmp_path, monkeypatch, primary_path="display.html", interim_products=products)
    original_guide = next(d["ref"] for d in before["documents"] if d["name"] == "guide.md")
    run = revise(sessions, before, "Edit display.html: change the heading.")
    assert run["status"] == "DONE", run["tasks"]
    snapshot = sessions.engine.snapshot(run["run_id"])
    flow = snapshot["revision_workflow"]
    assert list(flow["owners"]) == ["coder"]
    examiner = snapshot["tasks"][flow["review_task_id"]]
    assert original_guide in examiner["exact_review_targets"]
    assert _matching_read(examiner, original_guide)
    assert {r["path"] for r in flow["latest_decisions"] if r["verdict"] == "pass"} == {"display.html","guide.md"}
    assert original_guide in [doc["ref"] for doc in run["delivery_review"]["documents"]]


def test_scoped_checkpoint_edit_keeps_current_submitted_sibling_and_can_be_signed(tmp_path, monkeypatch):
    from evo_ma.integration.assignment_sequence import checkpoint
    products = [{"requested_item":"Display","filename":"display.html","owner":"coder"},
                {"requested_item":"Guide","filename":"guide.md","owner":"researcher"}]
    sessions, _, _ = returned_package(tmp_path,monkeypatch,primary_path="display.html",interim_products=products,
                                      previous_guide=True)
    snapshot = sessions.engine.snapshot("original")
    # A deadline snapshot exposes work-in-progress exports alongside the author's submitted package.
    scope = snapshot["scenario"]["scope_id"]
    snapshot["events"].append({**snapshot["events"][-1],"type":"requester_feedback_checkpoint","scope_id":scope})
    sessions.engine.store.save(snapshot)
    before = sessions.status("catalogue")["current_result"]
    versions = sorted([d["ref"] for d in before["documents"] if d["name"]=="guide.md"], key=lambda r:r["version"])
    old, submitted = versions
    assert interim_target(snapshot,before["documents"],scope,"Edit guide.md: add a shelf.") == submitted
    assert interim_target(snapshot,before["documents"],scope,"Edit guide.md: add a shelf.",
                          f"{old['artifact_id']}@{old['version']}") == old
    run = revise(sessions,before,"Edit display.html: change the heading.")
    assert run["status"] == "DONE", run["tasks"]
    packet = run["delivery_review"]
    assert [d["ref"] for d in packet["documents"] if d["name"]=="guide.md"] == [submitted]
    assert any(row["ref"] == submitted and row["verdict"] == "pass" and row["read_event"]
               for row in packet["file_reviews"])
    assert sessions.review_delivery("catalogue",run["run_id"],packet["delivery_id"],"approve")["status"] == "APPROVED"
    assert any(d["ref"] == old for d in checkpoint({"run_id":"original","goal":before["goal"]},snapshot,scope)["documents"])


def test_two_human_rounds_bind_the_actual_owners_evidence_and_versions(tmp_path,monkeypatch):
    sessions, original, observations = returned_package(tmp_path,monkeypatch)
    a = revise(sessions,original,"Use the catalogue heading.")
    assert a["status"] == "DONE", a["tasks"]
    first = sessions.engine.snapshot(a["run_id"])["revision_workflow"]
    assert first["stage"] == "delivered" and len(first["history"]) == 2
    assert set(first["owners"]) == {"coder","researcher"}
    assert len(first["source_refs"]) == 1
    assert all(r["read_event"] for row in first["history"] for r in row["decisions"])
    assert len(first["writer_ids"]) == 1  # Only the rejected writer was recommissioned.
    assert a["delivery_review"]["status"] == "AWAITING_HUMAN"
    assert a["delivery_review"]["file_reviews"] == first["latest_decisions"]
    # A new process reads the durable state. B starts from precisely the approved-for-inspection A package.
    sessions = Sessions(tmp_path,TeamEngine(Settings(tmp_path)))
    b = revise(sessions,a["delivery_review"],"Include the access day.")
    assert b["status"] == "DONE", b["tasks"]
    second = sessions.engine.snapshot(b["run_id"])["revision_workflow"]
    assert second["source_run_id"] == a["run_id"]
    assert first["candidate_refs"] == [ref for group in second["owners"].values() for ref in group]
    assert second["source_refs"] == first["source_refs"]
    assert b["delivery_review"]["status"] == "AWAITING_HUMAN"
    assert observations
    sessions.review_delivery("catalogue",b["run_id"],b["delivery_review"]["delivery_id"],"approve")
    assert sessions.status("catalogue")["delivery_review"]["status"] == "APPROVED"


def test_failed_second_edit_keeps_the_last_reviewed_file_and_its_outstanding_finding(tmp_path, monkeypatch):
    def stop_second_attempt(name, steps):
        if name == "label.md" and "Include shelf number from the supplied register." in str(steps[0]):
            return [deepcopy(FAIL)]
        return steps
    sessions, before, _ = returned_package(tmp_path, monkeypatch, revision_steps=stop_second_attempt)
    run = revise(sessions,before,"Edit label.md: use the new catalogue heading.")
    assert run["status"] == "BLOCKED"
    packet = run["current_result"]
    label = next(doc for doc in packet["documents"] if doc["name"] == "label.md")
    assert label["review_verdict"] == "changes_requested"
    assert any(row["ref"] == label["ref"] and row["read_event"] and "shelf number" in row["reason"]
               for row in packet["latest_decisions"])
    assert not packet["independent_approval"]


def test_recovery_before_two_customer_edits_preserves_both_rounds_after_restart(tmp_path, monkeypatch):
    sessions, original, _ = returned_package(tmp_path, monkeypatch, recover_first=True)
    a = revise(sessions, original, "Change the heading, include an access day, and add an audience note.")
    assert (a["recovery_round"], a["requester_revision_round"], a["revision_round"]) == (1, 1, 2)
    # Earlier sessions tracked the total round number and exact predecessors/decisions only.
    from evo_ma.runtime.store import atomic_json
    saved = sessions._load("catalogue")
    saved["workflow_policy"].pop("max_recoveries")
    for row in saved["runs"]:
        row.pop("continuation_kind", None)
    atomic_json(sessions._path("catalogue"), saved)
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    b = revise(sessions, a["delivery_review"], "Also add a contact line.")
    assert (b["status"], b["recovery_round"], b["requester_revision_round"], b["revision_round"]) == ("DONE", 1, 2, 3)
    assert b["task_number"] == 1 and b["assignment_id"] == "failed-start"
    clocks = [row["clock_plan"] for row in sessions._load("catalogue")["runs"]]
    assert len({c["task_start"] for c in clocks}) == len({c["task_work_limit_s"] for c in clocks}) == 1
    assert clocks[-1]["previous_work_s"] >= clocks[1]["previous_work_s"]
    stopped = sessions.review_delivery("catalogue", b["run_id"], b["delivery_review"]["delivery_id"], "revise",
                                       feedback="One additional human change.")
    assert stopped["status"] == "LIMIT_REACHED" and stopped["reason"] == "revision_limit"


def test_adverse_rereview_stops_with_actual_files_and_specific_corrections(tmp_path,monkeypatch):
    sessions, original, _ = returned_package(tmp_path,monkeypatch,always_reject=True)
    state = revise(sessions,original,"Change the heading.")
    assert state["status"] == "BLOCKED", state["tasks"]
    flow = sessions.engine.snapshot(state["run_id"])["revision_workflow"]
    assert flow["round"] == 2 and flow["stage"] == "blocked"
    assert len(flow["candidate_refs"]) == 2
    assert all(r["verdict"]=="changes_requested" and "shelf number" in r["reason"] for r in flow["latest_decisions"])
    assert "delivery_review" not in state


def test_requester_receives_scoped_reservations_and_approval_closes_the_same_versions(tmp_path,monkeypatch):
    sessions, original, _ = returned_package(tmp_path,monkeypatch,advisory=True)
    revised = revise(sessions,original,"Change the heading.")
    flow = revised["revision_workflow"]
    assert len(flow["history"]) == 1
    assert all(r["review_scope"] == "requested_edits" and "optional" in r["reservation"] for r in flow["latest_decisions"])
    assert any("requested edits" in m["content"] and "pass with reservations" in m["content"] for m in revised["messages"])
    offered = revised["delivery_review"]
    sessions.review_delivery("catalogue",revised["run_id"],offered["delivery_id"],"approve")
    accepted = sessions.status("catalogue")["delivery_review"]
    assert accepted["status"] == "APPROVED" and accepted["documents"] == offered["documents"]


def test_full_scope_is_retained_for_an_explicit_reaudit_or_mandatory_release_gate():
    assert not requests_full_review("Remove the second bullet and shorten the title.")
    assert requests_full_review("Change the date and recheck the entire report.")
    assert mandatory_release_review(["Every revision requires a full review."])
    assert mandatory_release_review(["Perform an independent review before publication."])
    assert not mandatory_release_review(["Make a readable table."])


def test_scoped_two_rounds_edit_only_the_requested_file_and_keep_the_original_attachment(tmp_path,monkeypatch):
    sessions, original, _ = returned_package(tmp_path,monkeypatch,advisory=True,primary_path="display.html")
    pinned = next(d["ref"] for d in original["documents"] if d["name"] == "guide.md")
    previous_label = next(d["ref"] for d in original["documents"] if d["name"] == "display.html")
    first = "Please make exactly three small changes in display.html. (1) Fix its title. (2) Add the shelf. (3) Add the date."
    for phrase in (first, "Please make one additional change in display.html: add the opening sentence. Keep the preceding three changes."):
        revised = revise(sessions,original,phrase)
        assert revised["status"] == "DONE", revised["tasks"]
        state = sessions.engine.snapshot(revised["run_id"])
        flow = state["revision_workflow"]
        assert list(flow["owners"]) == ["coder"] and len(flow["writer_ids"]) == 1
        writer = state["tasks"][flow["writer_ids"][0]]
        if phrase != first:
            assert flow["preserved_amendments"] == {"display.html":[first]}
            assert any(first in item for item in writer["input"]["acceptance"])
        assert previous_label in writer["input"]["inputs"] and pinned in writer["input"]["inputs"]
        reviewer = state["tasks"][flow["review_task_id"]]
        assert pinned in reviewer["review_support_refs"] and pinned not in reviewer["exact_review_targets"]
        assert any(o["payload"].get("data",{}).get("artifact_ref") == pinned for o in reviewer["observations"])
        original = revised["delivery_review"]
        assert next(d["ref"] for d in original["documents"] if d["name"] == "guide.md") == pinned
        retained, = original["retained_documents"]
        assert retained["ref"] == pinned and retained["source_run_id"] == "original"
        current_label = next(d["ref"] for d in original["documents"] if d["name"] == "display.html")
        assert current_label != previous_label and [r["ref"] for r in original["file_reviews"]] == [current_label]
        read = _matching_read(reviewer,current_label)
        assert current_label["media_type"] == "text/html" and read["payload"]["data"]["text"].startswith("<article>")
        assert read["evidence_event_ids"][0] == original["file_reviews"][0]["read_event"]
        previous_label = current_label
    sessions.review_delivery("catalogue",revised["run_id"],original["delivery_id"],"approve")
    assert sessions.status("catalogue")["delivery_review"]["status"] == "APPROVED"


def test_author_cannot_replace_retained_sibling_with_an_unrequested_new_export(tmp_path,monkeypatch):
    sessions, original, _ = returned_package(tmp_path,monkeypatch,siblings=True,new_names=["label.md","guide.md"])
    pinned = next(d["ref"] for d in original["documents"] if d["name"] == "guide.md")
    result = revise(sessions,original,"Update only label.md: add its collection number under the title.")
    assert result["status"] == "BLOCKED"
    assert "Unexpected: guide.md" in result["revision_workflow"]["reason"]
    assert [d["ref"] for d in result["current_result"]["documents"] if d["name"] == "guide.md"] == [pinned]
    assert not result.get("delivery_review")


@pytest.mark.parametrize("feedback", [
    "Update the opening of the report using guide.md.",
    "Update label.md: shorten its title and also revise the accompanying research brief.",
    "Make changes in label.md and guide.md.",
    "Update label.md: rewrite the entire package.",
])
def test_ambiguous_and_package_wide_edits_retain_existing_full_handoff(feedback):
    assert named_edit_target(feedback, ["label.md","guide.md"]) is None


def test_returned_inline_answer_requires_an_independent_file_read(tmp_path,monkeypatch):
    sessions, original, _ = returned_package(tmp_path,monkeypatch,inline=True)
    assert original["documents"] == []
    result = revise(sessions,original,"Include the access day.")
    assert result["status"] == "DONE", result["tasks"]
    flow = sessions.engine.snapshot(result["run_id"])["revision_workflow"]
    assert list(flow["owners"]) == ["coordinator"] and flow["latest_decisions"][0]["read_event"]


@pytest.mark.parametrize(("feedback","names","passed"),[
    ("Remove the glossary section from guide.md.", ["label.md"], False),
    ("Do not remove file guide.md.", ["label.md"], False),
    ("Keep the heading; remove file guide.md.", ["label.md"], True),
    ("Rename guide.md to leaflet.md.", ["label.md","leaflet.md"], True),
    ("Rename guide.md to leaflet.md.", ["label.md","other.md"], False),
    ("请删除 guide.md；请删除 label.md。", [], True),
])
def test_every_previous_file_is_accounted_for_before_release(tmp_path,monkeypatch,feedback,names,passed):
    sessions, original, calls = returned_package(tmp_path,monkeypatch,siblings=True,new_names=names)
    assert len(original["documents"]) == 2
    result = revise(sessions,original,feedback)
    flow = sessions.engine.snapshot(result["run_id"])["revision_workflow"]
    assert result["status"] == ("DONE" if passed else "BLOCKED"),result["tasks"]
    if passed:
        assert len(flow["coverage"]["coder"]) == 2
        assert {r["name"] for r in result["delivery_review"]["documents"]} == set(names)
        assert calls and flow["latest_decisions"][0]["read_event"]
    else:
        assert "guide.md" in flow["reason"]
        assert not calls and result["current_result"]["documents"]
