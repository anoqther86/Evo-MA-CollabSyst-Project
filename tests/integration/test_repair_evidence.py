from copy import deepcopy
from types import SimpleNamespace

from evo_ma.integration.repair_evidence import capture_shared_checks
from evo_ma.integration.replan_materials import recovery_steps, retained_replan_documents
from evo_ma.integration.shared_acceptance import shared_delivery_gap


SCOPE = "group:inventory"
GOAL = "Develop a shared inventory service that prevents concurrent clients from overselling the final unit."
EDIT = "Add the contact address to the usage guide."


def version(name, mime, digest):
    return {"artifact_id":name, "version":1, "sha256":digest * 64, "media_type":mime}


def prior_run():
    files = {"stock.py":version("app", "text/x-python", "a"),
             "shared-check.json":version("declaration", "application/json", "b"),
             "usage.md":version("guide", "text/markdown", "c")}
    runtime = list(files.values())[:2]
    data = {"tool_name":"code.test", "passed":True, "tests_run":2, "exit_code":0, "sandbox_verification_id":"runner",
            "artifact_refs":runtime, "shared_contention":{"clients":2, "rounds":3, "mode":"exclusive", "status":"passed",
            "file_hashes":{name:r["sha256"] for name,r in files.items() if r in runtime}}}
    result = {"ok":True, "request_id":"check", "data":data}
    receipt = {"scope_id":SCOPE, "task_id":"reader", "request_id":"check", "status":"DONE", "type":"tool",
               "result":result, "payload":{"tool_name":"code.test", "arguments":{"artifact_refs":runtime}}}
    task = {"input":{"task_id":"root", "goal":GOAL, "scope_id":SCOPE, "acceptance":["Keep claims exclusive."]}}
    observations = [{"type":"tool", "status":"success", "payload":result, "request_id":"check", "evidence_event_ids":["evt"]}]
    prior = {"root_task_id":"root", "run_id":"first", "tasks":{"root":task, "reader":{
        "input":{"scope_id":SCOPE,"assigned_agent":"reviewer"}, "observations":observations}}, "requests":{"check":receipt},
        "artifacts":{r["artifact_id"]+":1":{"filename":n, "ref":r, "scopes":[SCOPE]} for n,r in files.items()}}
    return prior, files


def captured(prior, files):
    return capture_shared_checks(prior, SCOPE, [{"name":n,"ref":r} for n,r in files.items() if n != "usage.md"],
                                 EDIT, "usage.md", list(files.values()))


def test_document_only_amendment_reuses_independent_runtime_proof_for_exact_package():
    prior, files = prior_run()
    proof = captured(prior, files)
    assert proof and proof[0]["request_id"] == "check"
    state = deepcopy(prior)
    state.update(requests={}, revision_workflow={"retained_shared_checks":proof})
    task = state["tasks"]["root"]
    task["input"]["acceptance"].append(EDIT)
    engine = SimpleNamespace(state=state, tools=SimpleNamespace(code_runner=SimpleNamespace(verification_id="runner")))
    files["usage.md"] = version("new-guide", "text/markdown", "d")
    state["artifacts"]["new-guide:1"] = {"ref":files["usage.md"], "filename":"usage.md", "scopes":[SCOPE]}
    package = {"artifact_refs":list(files.values())}
    assert shared_delivery_gap(engine, task, package) is None
    engine.tools.code_runner.verification_id = "different"
    assert "environment" in shared_delivery_gap(engine, task, package)
    engine.tools.code_runner.verification_id = "runner"
    task["input"]["acceptance"].append("Also test cancellation.")
    assert "requirements" in shared_delivery_gap(engine, task, package)
    task["input"]["acceptance"].pop()
    changed = {**files["stock.py"], "artifact_id":"other", "version":2}
    state["artifacts"]["other:2"] = {"ref":changed, "filename":"stock.py", "scopes":[SCOPE]}
    assert "stock.py" in shared_delivery_gap(engine, task, {"artifact_refs":[changed,*package["artifact_refs"][1:]]})
    dep = version("dep", "text/plain", "e")
    state["artifacts"]["dep:1"] = {"ref":dep, "filename":"runtime.conf", "scopes":[SCOPE]}
    assert "runtime.conf" in shared_delivery_gap(engine, task, {"artifact_refs":[*package["artifact_refs"],dep]})
    current = deepcopy(prior["requests"]["check"])
    data = current["result"]["data"]
    data["passed"] = False
    data["shared_contention"].update(status="failed", reason="Second client crashed.")
    state["requests"]["check"] = current
    assert "Second client crashed" in shared_delivery_gap(engine, task, package)


def test_missing_independent_receipt_or_file_mapping_never_carries_a_pass():
    for problem in ("owner", "unobserved", "unbound-bytes", "foreign-scope"):
        state, files = prior_run()
        if problem == "owner":
            state["tasks"]["reader"]["input"]["assigned_agent"] = "coder"
        elif problem == "unobserved":
            state["tasks"]["reader"]["observations"].clear()
        elif problem == "unbound-bytes":
            state["requests"]["check"]["result"]["data"]["shared_contention"]["file_hashes"]["stock.py"] = "0" * 64
        else:
            state["requests"]["check"]["scope_id"] = "group:someone-else"
        assert not captured(state, files)


def test_replan_keeps_displayed_exact_sibling_and_names_missing_commission():
    ref = version("map", "text/markdown", "a")
    plan = [{"filename":"map.md","owner":"researcher"},{"filename":"catalog.md","owner":"coder"}]
    item = {"name":"map.md","owner":"researcher", "ref":ref,"owner_submitted":True,"displayed_verdict":"pass"}
    packet = {"previous_products":plan, "files":[item], "feedback":"The catalog is still missing.", "findings":[]}
    state = {"scenario":{"scope_id":SCOPE}, "tasks":{"root":{"customer_products":plan}}, "root_task_id":"root",
             "missing_product_replan":packet, "artifacts":{"map:1":{"filename":"map.md","owner_agent":"researcher",
             "artifact_io":"revision_input", "ref":ref, "scopes":[SCOPE]}}}
    assert retained_replan_documents(state,SCOPE) == [{"name":"map.md","ref":ref,"review_verdict":"pass"}]
    assert not retained_replan_documents(state,"group:private")
    assert recovery_steps(packet)[1]["baseline_refs"] == [] and "missing" in recovery_steps(packet)[1]["next_step"]
    item["superseded"] = True
    assert not retained_replan_documents(state,SCOPE)
    item["superseded"] = False
    del item["displayed_verdict"]
    assert not retained_replan_documents(state,SCOPE)
