import pytest

from evo_ma.integration.output_receipts import child_product_inventory, file_inventory, input_only_products, output_gap, writer_repair_context


def ref(name, digest, version=1):
    return {"artifact_id": name, "version": version, "media_type": "text/plain", "sha256": digest * 64}


def actor(goal, inputs=(), writes=(), *, task_id="writer"):
    observations = [{"type": "tool", "payload": {"ok": True, "data": {"tool_name": "files.write",
                    "path": name, "sha256": digest * 64}}} for name, digest in writes]
    return {"input": {"task_id": task_id, "scope_id": "group:botany", "assigned_agent": "coder",
                      "goal": goal, "acceptance": [], "inputs": list(inputs)},
            "observations": observations, "children": [], "status": "DONE"}


def receipt(name, digest):
    return {"name": name, "sha256": digest * 64, "producer_task": "writer"}


def test_writer_must_submit_each_requested_product_at_its_current_digest():
    task = actor("Using plots.tsv, write a label labels.txt and a watering schedule irrigation.csv.",
                 [ref("source", "a")], [("labels.txt", "b"), ("irrigation.csv", "c")])
    candidate = {"summary": "Created both requested products.", "artifact_refs": [ref("source", "a")]}
    for files, gap in [
            ([receipt("plots.tsv", "a")], "irrigation.csv, labels.txt"),
            ([receipt("labels.txt", "b"), receipt("plots.tsv", "a")], "irrigation.csv"),
            ([receipt("labels.txt", "b"), receipt("irrigation.csv", "d")], "predate"),
            ([receipt("labels.txt", "b"), receipt("irrigation.csv", "c")], None)]:
        found = output_gap(task, candidate, files, root=False)
        assert (gap in found) if gap else found is None


def test_only_commissioned_outputs_and_explicitly_forwarded_attachments_are_due():
    task = actor("Revise visitor-note.md and gate-card.txt so their times reflect revised ledger.tsv. "
                 "Return visitor-note.md and gate-card.txt.", [ref("ledger","a")],
                 [("visitor-note.md","b"),("gate-card.txt","c")])
    products = [{"filename":n,"owner":"coder","requested_item":n,"sources":["ledger.tsv"]}
                for n in ("visitor-note.md","gate-card.txt")]
    products.append({"filename":"ledger.tsv","owner":"coordinator","requested_item":"Schedule","sources":[]})
    inputs = {"ledger.tsv"}
    held = input_only_products(task,products,inputs)
    assert held == inputs
    def gap(files):
        return output_gap(task,{"summary":"Submitted the requested revisions."},files,root=False,
                          input_names=inputs,supporting_products=held)
    assert "gate-card.txt" in gap([receipt("visitor-note.md","b")])
    written = [receipt("visitor-note.md","b"),receipt("gate-card.txt","c")]
    assert gap(written) is None
    task["input"]["acceptance"].append("Also attach the original ledger.tsv unchanged.")
    held = input_only_products(task,products,inputs)
    assert not held and "ledger.tsv" in gap(written)


@pytest.mark.parametrize("instruction", [
    "Do NOT create or export a findings.md, and do NOT list findings.md as a deliverable.",
    "Do not create, export, or list findings.md as a deliverable.",
    "No separate findings.md file is created, exported, or listed as a deliverable.",
    "无需导出 findings.md。",
])
def test_review_in_chat_has_no_obligation_to_export_a_prohibited_file(instruction):
    task = actor("Review the report, return your findings in chat. " + instruction, [ref("draft", "a")])
    task["input"]["assigned_agent"] = "reviewer"
    assert output_gap(task, {"summary":"The draft matches the measurements."}, [receipt("draft.md","a")],
                      root=False, input_names={"draft.md"}) is None


@pytest.mark.parametrize("goal", [
    "Do not create skipped.md, deliver accepted.md.",
    "Do not export skipped.md; instead deliver accepted.md.",
    "Write accepted.md but do not create skipped.md.",
    "不要导出 skipped.md，而是提交 accepted.md。",
])
def test_a_prohibition_preserves_the_other_requested_file(goal):
    actual = [receipt("extra.md", "c")]
    gap = output_gap(actor(goal), {"summary":"Done."}, actual, root=False)
    assert "accepted.md" in gap and "skipped.md" not in gap


def test_revisions_do_not_pass_with_input_bytes_unless_requester_authorizes_reuse():
    original = ref("original", "a")
    task = actor("Update handbook.txt using the new office hours.", [original])
    candidate = {"summary": "Updated handbook.txt.", "artifact_refs": [original]}
    files = [receipt("handbook.txt", "a")]
    assert "input bytes" in output_gap(task, candidate, files, root=False)
    assert output_gap(task, candidate, files, root=False, decisions=["Return the original as-is."]) is None
    assert output_gap(task, candidate, [receipt("handbook.txt", "b")], root=False) is None


@pytest.mark.parametrize("goal,summary,files,writes", [
    ("Return the original fieldnotes.txt unchanged.", "Forwarded the requested original.", [receipt("fieldnotes.txt", "a")], []),
    ("Explain the separator used in plots.tsv.", "It is tab separated.", [], []),
    ("Explain the ratio using plots.tsv.", "There are three visits per plot.", [receipt("plots.tsv", "a")], [("scratch.txt", "c")]),
    ("Write summary.md using plots.tsv.", "Delivered summary.md.", [receipt("summary.md", "b")], []),
])
def test_passthrough_inline_and_unnamed_internal_files(goal, summary, files, writes):
    assert output_gap(actor(goal, [ref("source", "a")], writes), {"summary": summary}, files, root=False) is None


def test_root_gets_individual_omissions_even_when_extra_source_file_is_attached():
    seed = actor("Produce seed.md from measurements.", writes=[("seed.md", "a")], task_id="seed")
    writer = actor("Using seed.md, write label.txt and water.csv.", [ref("seed", "a")],
                   [("label.txt", "b"), ("water.csv", "d"), ("water.csv", "e")])
    parent = actor("Prepare a plant label and weekly watering plan.", task_id="root")
    parent["children"] = ["seed", "writer"]
    state = {"tasks": {"seed": seed, "writer": writer, "root": parent}}
    omitted = child_product_inventory(state, parent, [receipt("label.txt", "b"), receipt("seed.md", "a")])
    assert [(r["name"], r["sha256"]) for r in omitted] == [("water.csv", "e" * 64)]
    assert not child_product_inventory(state, parent, [receipt("label.txt", "b"), receipt("water.csv", "e")])


def test_inventory_rejects_unbound_or_changed_file_reference():
    original = ref("roster", "a")
    state = {"artifacts": {"roster:1": {"ref": original, "scopes": ["group:botany"], "filename": "roster.txt"}}}
    assert file_inventory(state, "group:botany", [original], None)[0]["version"] == 1
    with pytest.raises(ValueError, match="No matching"):
        file_inventory(state, "group:botany", [ref("roster", "c")], None)
    with pytest.raises(ValueError, match="No matching"):
        file_inventory(state, "group:private", [original], None)


def test_requested_new_file_cannot_be_replaced_with_unnamed_inherited_reference():
    task = actor("Using the field notes, write a downloadable archive.", [ref("source", "a")])
    assert "no new product bytes" in output_gap(task, {"summary": "Done."}, [receipt("observations.txt", "a")], root=False)
    assert output_gap(task, {"summary": "Done."}, [receipt("plots.zip", "b")], root=False) is None


def test_named_source_in_authors_summary_does_not_become_an_extra_attachment():
    source = ref("source", "a")
    task = actor("Create a downloadable timetable from the inspection notes.", [source])
    candidate = {"summary": "Created ferry.tsv with source provenance in harbour.md."}
    assert output_gap(task, candidate, [receipt("ferry.tsv", "b")], root=False, input_names={"harbour.md"}) is None
    assert output_gap(task, candidate, [receipt("harbour.md", "a")], root=False,
                      input_names={"harbour.md"}) is not None


def test_explicit_reuse_and_changed_source_filename_remain_distinct():
    old = ref("source", "a")
    task = actor("Create label.txt. Also return the original harbour.md unchanged.", [old])
    files = [receipt("label.txt", "b")]
    assert "harbour.md" in output_gap(task, {"summary":"Created label.txt."}, files,
                                      root=False, input_names={"harbour.md"})
    task = actor("Write harbour.md using the corrected times.", [old])
    assert "input bytes" in output_gap(task, {"summary":"Created harbour.md."}, [receipt("harbour.md", "a")],
                                       root=False, input_names={"harbour.md"})


def test_discussing_a_source_in_a_requested_chat_explanation_is_valid():
    task = actor("Write an explanation of ledger.csv in chat.", [ref("source", "a")])
    assert output_gap(task, {"summary":"Its first column records the sensor location."}, [],
                      root=False, input_names={"ledger.csv"}) is None


def test_flexible_revision_bundle_tracks_each_baseline_and_preserves_explicit_destinations():
    from evo_ma.integration.output_receipts import current_authored_files

    goal = ("Revise the three prior drafts (guide.md, card.md, contacts.md). Retain the approved content. "
            "Export each revised product with a useful filename.")
    sources = {"guide.md", "card.md", "contacts.md"}
    task = actor(goal, [ref("guide", "a"), ref("card", "b"), ref("contacts", "c")],
                 [("manual.md", "d"), ("wallet.md", "e"), ("numbers.md", "c")])
    guide = dict(receipt("manual.md", "d"), revision_source_name="guide.md")
    card = dict(receipt("wallet.md", "e"), revision_source_name="card.md")
    copy = dict(receipt("numbers.md", "c"), revision_source_name="contacts.md", copied_prior_product=True)
    packet = [guide, card, copy]
    result = {"summary": "Revised the prior drafts and exported the three products."}
    assert output_gap(task, result, packet, root=False, input_names=sources) is None
    assert current_authored_files(task, packet, []) == packet
    assert "contacts.md" in output_gap(task, result, [guide, card], root=False, input_names=sources)
    assert "guide.md" in output_gap(task, result, [receipt("manual.md", "d"), card, copy],
                                    root=False, input_names=sources)
    task["input"]["acceptance"] = ["Export each product under the exact filenames guide.md, card.md, contacts.md."]
    missing = output_gap(task, result, packet, root=False, input_names=sources)
    assert "exact exported file" in missing and all(name in missing for name in sources)
    task["input"]["acceptance"] = ["Preserve the original filenames."]
    assert "guide.md" in output_gap(task, result, packet, root=False, input_names=sources)
    assert not current_authored_files(task, [copy], [])


def test_source_chain_requires_genuine_successful_write_and_matching_digest():
    from evo_ma.integration.output_receipts import _revision_origin

    source = ref("base", "a")
    job = actor("Revise the flood safety sign.", [source])
    scope = job["input"]["scope_id"]
    state = {"artifacts": {"base:1": {"ref": source, "filename": "baseline.md", "artifact_io": "revision_input",
                                      "scopes": [scope]}}, "tasks": {}, "requests": {}}
    def step(key, args, digest):
        result = {"ok": True, "data": {"tool_name": "files.write", "path": "sign.md", "sha256": digest * 64}}
        job["observations"].append({"type":"tool", "status":"success", "request_id":key,
                                    "evidence_event_ids":[key], "payload":result})
        state["requests"][key] = {"scope_id":scope, "task_id":"writer", "status":"DONE",
                                  "payload":{"arguments":{"path":"sign.md", **args}}, "result":result}
    step("r1", {"base_ref":source, "edit":{"old":"x","new":"y"}}, "b")
    step("r2", {"mode":"update","expected_hash":"b"*64,"edit":{"old":"z","new":"w"}}, "c")
    assert _revision_origin(state, scope, job, "sign.md", "c"*64) == {
        "revision_source_name":"baseline.md", "revision_base_ref":source}
    assert _revision_origin(state, scope, job, "sign.md", "d"*64) == {}
    assert _revision_origin(state, scope, job, "contacts.md", "a"*64)["copied_prior_product"]
    state["requests"]["r1"]["status"] = "FAILED"
    assert not _revision_origin(state, scope, job, "sign.md", "c"*64)


def test_author_repair_lists_only_its_own_current_bound_exports():
    task = actor("Return the lab cards.", writes=[("ready.txt", "a"), ("changed.txt", "b")])
    def saved(name, digest, author):
        return {"source_task_id":author, "artifact_io":"gateway", "scopes":["group:botany"],
                "filename":name, "ref":ref(name, digest)}
    state = {"artifacts":{"ready:1":saved("ready.txt","a","writer"),
                          "old:1":saved("changed.txt","c","writer"), "peer:1":saved("changed.txt","b","other")}}
    cards = writer_repair_context(state, task)["current_workspace_files"]
    assert [c["exported_ref"] for c in cards] == [ref("ready.txt","a"), None]


def test_semantic_check_cannot_skip_commissioned_file_or_accept_explicit_missing_item():
    from evo_ma.contracts import AgentContext, AgentServices, TaskInput
    from evo_ma.integration.delivery_check import check_delivery
    from evo_ma.providers import MockModelClient

    task = TaskInput(run_id="garden", task_id="root", scope_id="group:garden", assigned_agent="coordinator",
                     task_kind="goal", goal="Return a label and an irrigation schedule for each plot.")
    check = {"candidate": {"result_type":"answer", "summary":"Only the label is available.",
                           "artifact_refs":[], "evidence_event_ids":[]},
             "outcomes":[], "files":[], "requester_decisions":[], "omitted_products":[{"name":"water.csv"}]}
    for items, error in [
            ([], "INVALID_REPLY"),
            ([{"name":"water.csv", "disposition":"required", "excerpt":""}], "DEPENDENCY_FAILED"),
            ([{"name":"water.csv", "disposition":"approved_reuse", "excerpt":"reuse approved"}], "INVALID_REPLY")]:
        model = MockModelClient([{"verdict":"complete", "reason":"Returned everything.", "items":items}])
        reply = check_delivery(task, AgentContext(), AgentServices(model=model), check)
        assert reply.kind == "fail" and reply.payload.error_code == error


def test_unnamed_accepted_deliverables_are_accounted_for_even_if_another_task_read_them():
    guide = ref("manual", "b")
    writer = actor("Draft a service guide.", writes=[("arrivals.md", "b")])
    writer.update(accepted_writer_products=[guide], artifact_refs=[guide])
    consultant = actor("Read the guide for background.", inputs=[guide], task_id="consult")
    root = actor("Return a guide and a sign.", task_id="root")
    root["children"] = ["writer", "consult"]
    state = {"tasks":{"writer":writer,"consult":consultant},
             "artifacts":{"manual:1":{"filename":"arrivals.md","scopes":["group:botany"],
                                      "source_task_id":"writer","ref":guide}}}
    assert [f["name"] for f in child_product_inventory(state,root,[])] == ["arrivals.md"]


def test_reviewer_support_is_bound_to_returned_scoped_product_and_published_sources():
    from evo_ma.integration.output_receipts import bind_review_materials
    product, brief, private, unfinished, older = [ref(name, digest) for name, digest in
        (("manual","a"),("support","b"),("secret","c"),("pending","d"),("old","e"))]
    writer = actor("Prepare the guide.", inputs=[brief,private,unfinished,older])
    writer.update(accepted_writer_products=[product], artifact_refs=[product])
    reviewer = actor("Independently check the guide.", inputs=[product],task_id="checker")
    reviewer["input"].update(assigned_agent="reviewer",task_kind="work")
    reviewer["status"] = "READY"
    source = actor("Study arrivals.", task_id="research")
    source["artifact_refs"] = [brief]
    def manifest(r, role, name, scope, producer):
        return {"ref":r,"owner_agent":role,"artifact_io":"requester" if role == "human" else "gateway",
                "filename":name,"scopes":[scope],"source_task_id":producer}
    shared = reviewer["input"]["scope_id"]
    state = {"scenario":{"scope_id":shared},"tasks":{"writer":writer,"research":source,"checker":reviewer},
             "artifacts":{f"{row['ref']['artifact_id']}:1":row for row in [
                 manifest(product,"coder","guide.md",shared,"writer"),
                 manifest(brief,"researcher","survey.md",shared,"research"),
                 manifest(private,"human","secret.md","private:unrelated",None),
                 manifest(unfinished,"researcher","working.md",shared,"research"),
                 manifest(older,"human","guide.md",shared,None)]}}
    assert bind_review_materials(state,reviewer)
    assert reviewer["input"]["inputs"] == [product,brief] and reviewer["review_support_refs"] == [brief]
    assert not bind_review_materials(state,reviewer)
    reviewer["exact_review_targets"] = [product, brief]
    assert bind_review_materials(state,reviewer)
    assert reviewer["review_support_refs"] == []
    assert reviewer["input"]["inputs"] == reviewer["exact_review_targets"] == [product,brief]
