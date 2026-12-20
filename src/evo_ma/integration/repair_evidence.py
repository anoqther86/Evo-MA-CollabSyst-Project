"""Scope a previously observed runtime check to the inputs and environment that produced it."""
from copy import deepcopy

from .shared_acceptance import MANIFEST, confirmed_failure, required_for_run


def _readme(name, ref):
    return name.casefold().endswith((".md", ".rst")) and ref.get("media_type") in {"text/markdown", "text/plain"}


def _request_data(state, req, scope, role):
    task = state["tasks"].get(req.get("task_id"), {})
    result = req.get("result") or {}
    data = result.get("data") or {}
    inp = task.get("input", {})
    if (req.get("type") == "tool" and req.get("status") == "DONE" and req.get("scope_id") == scope
            and inp.get("assigned_agent") == role and inp.get("scope_id") == scope
            and req.get("payload", {}).get("tool_name") == "code.test"
            and data.get("tool_name") == "code.test" and data.get("sandbox_verification_id")
            and result.get("ok") and not result.get("truncated") and result.get("request_id") == req.get("request_id")
            and any(o.get("type") == "tool" and o.get("status") == "success" and o.get("evidence_event_ids")
                    and o.get("request_id") == req["request_id"] and o.get("payload") == result
                    for o in task.get("observations", []))):
        return data
    return {}


def _passed(data, mode):
    proof = data.get("shared_contention") or {}
    return (data.get("passed") is True and data.get("tests_run", 0) > 0 and data.get("exit_code") == 0
            and proof.get("status") == "passed" and proof.get("mode") == mode and proof.get("clients") == 2
            and proof.get("rounds") == 3 and bool(proof.get("file_hashes", {}).get(MANIFEST)))


def _same_contract(state, proof):
    root = state["tasks"][state["root_task_id"]]["input"]
    return (root["goal"] == proof["goal"] and set(root.get("acceptance", [])) == set(proof["acceptance"])
            and state.get("team_options", {}).get("code_acceptance") == proof["code_acceptance"])


def capture_shared_checks(prior, scope, retained, feedback, target, delivered):
    """Only a scoped document edit may carry an independent observed two-client test."""
    names = {r["name"]: r["ref"] for r in retained}
    target_ref = next((r for r in delivered if r not in names.values() and
                       prior["artifacts"][f"{r['artifact_id']}:{r['version']}"].get("filename") == target), None)
    if not target or not target_ref or not _readme(target, target_ref) or len(retained) != len(names):
        return []
    mode = required_for_run(prior)
    if not mode:
        return []
    old = prior.get("revision_workflow") or {}
    candidates = [deepcopy(p) for p in old.get("retained_shared_checks", [])
                  if p["scope"] == scope and p["mode"] == mode and _same_contract(prior, p)]
    failures = []
    for req in prior.get("requests", {}).values():
        if (req.get("scope_id") == scope and (req.get("result") or {}).get("ok")
                and (req.get("result") or {}).get("request_id") == req["request_id"]):
            data = req["result"].get("data") or {}
            if data.get("passed") is False:
                failures.append(data)
        data = _request_data(prior, req, scope, "reviewer")
        if not _passed(data, mode):
            continue
        files = data["shared_contention"]["file_hashes"]
        tested = data.get("artifact_refs", [])
        if (all(name in names and names[name] in tested and names[name]["sha256"] == digest for name,digest in files.items())
                and len(tested) == len(files) and all(r in names.values() for r in tested)):
            candidates.append({"scope":scope, "mode":mode, "runner":data["sandbox_verification_id"],
                               "source_run":prior["run_id"], "request_id":req["request_id"],
                               "files":{name:names[name] for name in files}})
    root = prior["tasks"][prior["root_task_id"]]["input"]
    accepted = []
    for proof in candidates:
        if (not all(names.get(k) == v for k,v in proof["files"].items()) or any(
                confirmed_failure(d, {r["sha256"] for r in proof["files"].values()}, mode) for d in failures)):
            continue
        proof.update(goal=root["goal"], acceptance=list(dict.fromkeys([*root.get("acceptance", []), feedback])),
                     code_acceptance=prior.get("team_options", {}).get("code_acceptance"))
        if proof not in accepted:
            accepted.append(proof)
    return accepted


def retained_check(engine, scope, refs, mode):
    state = engine.state
    flow = state.get("revision_workflow") or {}
    runner = getattr(getattr(getattr(engine, "tools", None), "code_runner", None), "verification_id", None)
    proofs = flow.get("retained_shared_checks", [])
    if not proofs:
        return False, ""
    changed = set()
    for p in proofs:
        if p["scope"] != scope or p["mode"] != mode or not _same_contract(state, p):
            changed.add("work requirements or test mode")
            continue
        if runner != p["runner"]:
            changed.add("test environment or suite")
            continue
        actual = {}
        for ref in refs:
            record = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
            name = record.get("filename")
            if (not name or name in actual or record.get("ref") != ref or scope not in record.get("scopes", [])):
                break
            actual[name] = ref
        else:
            differences = {name for name,ref in p["files"].items() if actual.get(name) != ref}
            differences.update(name for name,ref in actual.items() if name not in p["files"] and not _readme(name,ref))
            if not differences:
                return True, ""
            changed.update(differences)
    return False, ", ".join(sorted(changed))


def already_tested_source(engine, task, arguments, mode):
    """Return the authenticated success when a recovery author asks to rerun identical source inputs."""
    from evo_ma.agents.requirements import STAMP_KEY, requirement_fingerprint
    from evo_ma.contracts import TaskInput

    if not task.get("revision_working_files") or not engine.state.get("missing_product_replan"):
        return None
    refs = arguments.get("artifact_refs") or [arguments.get("artifact_ref")]
    if not refs or not all(r in task["input"]["inputs"] for r in refs):
        return None
    fingerprint = requirement_fingerprint(TaskInput.model_validate(task["input"]), engine._context(task))
    for ob in reversed(task["observations"]):
        req = engine.state["requests"].get(ob.get("request_id"), {})
        if req.get("task_id") != task["input"]["task_id"] or req.get("payload", {}).get("arguments") != arguments:
            continue
        data = _request_data(engine.state, req, task["input"]["scope_id"], "coder")
        if (_passed(data, mode) and data.get(STAMP_KEY) == fingerprint
                and data["sandbox_verification_id"] == engine.tools.code_runner.verification_id):
            return req["request_id"]
    return None


def staged_commission(state, task, tested_refs):
    """Select only explicitly commissioned, already staged, unchanged outputs for a normal export."""
    from .output_receipts import latest_writes
    from .replan_materials import can_retain
    from .review_ledger import _matching_read
    from .revision_work import _mentions

    inp = task["input"]
    terms = [line.casefold() for line in inp["acceptance"] if line.casefold().startswith("deliver:")]
    packet = state["missing_product_replan"]
    paths = [p["filename"] for p in state["tasks"][state["root_task_id"]].get("customer_products", [])
             if p["owner"] == inp["assigned_agent"] and any(_mentions(p["filename"], t) for t in terms)]
    if not paths:
        return []
    working = {r["path"]:r["ref"] for r in task["revision_working_files"]}
    writes = latest_writes(task)
    for name in paths:
        ref = working.get(name)
        if (not ref or ref not in tested_refs or not _matching_read(task, ref)
                or writes.get(name, ref["sha256"]) != ref["sha256"] or not any(
                    r["name"] == name and r["ref"] == ref and can_retain(packet, r) for r in packet["files"])):
            return []
    for obs in reversed(task["observations"]):
        if obs.get("type") != "tool" or not obs.get("evidence_event_ids"):
            continue
        req = state["requests"].get(obs.get("request_id"), {})
        result = req.get("result") or {}
        if result != obs["payload"] or not result.get("ok") or req.get("task_id") != inp["task_id"]:
            continue
        data = result.get("data") or {}
        if data.get("tool_name") == "artifacts.export" and set(paths) <= set(data.get("file_sha256", {})):
            return []
        if data.get("tool_name") == "artifacts.import":
            staged = {r.get("path"):r for r in (data.get("staging_progress") or {}).get("assigned_files", [])}
            if all(staged.get(n, {}).get("artifact_ref") == working[n] and staged[n].get("state") == "ready"
                   and staged[n].get("workspace_sha256") == working[n]["sha256"] for n in paths):
                return paths
            return []
    return []
